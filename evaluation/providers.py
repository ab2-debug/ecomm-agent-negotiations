"""One identical call to each provider: same prompt, JSON schema and effort.

No provider-specific tricks, and no automatic switch to another model, so every
answer belongs to the model being scored.
"""

import json
import os
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

from pydantic import BaseModel, ValidationError

EFFORT = "medium"  # the one reasoning level all the models below support
MAX_OUTPUT_TOKENS = 16000
TIMEOUT = 120
RETRIES = 4  # same for all three


@dataclass(frozen=True)
class Model:
    id: str
    provider: str
    tier: str
    input_price: float  # USD per 1M tokens
    output_price: float  # USD per 1M tokens, reasoning included


# IDs and list prices checked 2026-12-11. Review both before a new study.
MODELS = {m.id: m for m in (
    Model("claude-sonnet-5-5", "claude", "everyday", 2.00, 10.00),
    Model("gpt-6.2-sol", "openai", "everyday", 2.00, 10.00),
    Model("gemini-4-hydrogen", "gemini", "everyday", 1.50, 7.50),
    Model("claude-fable-5-2", "claude", "flagship", 8.00, 40.00),
    Model("gpt-6.3-astra", "openai", "flagship", 8.00, 40.00),
    Model("gemini-4-carbon", "gemini", "flagship", 4.00, 20.00),
    Model("claude-opus-5-5", "claude", "other", 4.00, 20.00),
)}

KEY_NAMES = {"claude": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
             "gemini": "GEMINI_API_KEY"}


class SetupError(Exception):
    """Key, billing, model name or request is wrong. Stop instead of scoring it."""


@dataclass
class Answer:
    move: BaseModel | None
    raw: str
    problem: str | None  # why there is no usable move
    seconds: float
    input_tokens: int
    output_tokens: int
    cost: float


_client_lock = threading.Lock()


def client(provider):
    """One shared connection per provider, even when workers start together."""
    with _client_lock:
        return _make_client(provider)


@lru_cache
def _make_client(provider):
    if provider == "claude":
        import anthropic
        return anthropic.Anthropic(timeout=TIMEOUT, max_retries=RETRIES)
    if provider == "openai":
        import openai
        return openai.OpenAI(timeout=TIMEOUT, max_retries=RETRIES)
    from google import genai
    # Its own retries obey "retry in 8 hours" and would hang: see call_gemini.
    return genai.Client(api_key=os.environ["GEMINI_API_KEY"],
                        http_options={"retry_options": {"attempts": 1}})


def call_claude(model, system, prompt, schema):
    r = client("claude").messages.create(
        model=model, max_tokens=MAX_OUTPUT_TOKENS, system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": EFFORT,
                       "format": {"type": "json_schema", "schema": schema}},
    )
    text = "".join(b.text for b in r.content if b.type == "text")
    ok = r.stop_reason == "end_turn"
    return text, None if ok else r.stop_reason, r.usage.input_tokens, r.usage.output_tokens


def call_openai(model, system, prompt, schema):
    r = client("openai").responses.create(
        model=model, max_output_tokens=MAX_OUTPUT_TOKENS, instructions=system,
        input=prompt, reasoning={"effort": EFFORT}, store=False,
        text={"format": {"type": "json_schema", "name": "move",
                         "schema": schema, "strict": True}},
    )
    ok = r.status == "completed" and r.output_text
    return (r.output_text, None if ok else f"{r.status} or refused",
            r.usage.input_tokens, r.usage.output_tokens)


def call_gemini(model, system, prompt, schema):
    for wait in [2 ** n for n in range(1, RETRIES + 1)] + [None]:
        try:
            return call_gemini_once(model, system, prompt, schema)
        except Exception as error:
            busy = status_of(error) in (408, 429, 500, 502, 503, 504)
            if wait is None or not busy or is_setup_problem(error):
                raise
            time.sleep(wait)


def call_gemini_once(model, system, prompt, schema):
    r = client("gemini").interactions.create(
        model=model, system_instruction=system, input=prompt, store=False,
        generation_config={"thinking_level": EFFORT,
                           "max_output_tokens": MAX_OUTPUT_TOKENS},
        response_format={"type": "text", "mime_type": "application/json",
                         "schema": schema},
        timeout=TIMEOUT,
    )
    text, u = r.output_text or "", r.usage
    ok = r.status == "completed" and text
    return (text, None if ok else f"{r.status} or blocked", u.total_input_tokens or 0,
            (u.total_output_tokens or 0) + (u.total_thought_tokens or 0))


CALLS = {"claude": call_claude, "openai": call_openai, "gemini": call_gemini}


def status_of(error):
    return getattr(error, "status_code", None) or getattr(error, "code", None)


def is_setup_problem(error):
    text = str(error).lower()
    return (status_of(error) in (400, 401, 403, 404) or "insufficient_quota" in text or "no credits" in text
            or "per day" in text
            or "could not resolve authentication" in text)


def ask(model_id, system, state, schema_class):
    """Ask one model for one move. Never raises for a bad answer."""
    model = MODELS[model_id]
    schema = {**schema_class.model_json_schema(), "additionalProperties": False}
    prompt = json.dumps(state, indent=2)
    start = time.perf_counter()
    try:
        raw, problem, tokens_in, tokens_out = CALLS[model.provider](
            model_id, system, prompt, schema)
    except Exception as error:  # three SDKs, three exception families
        if is_setup_problem(error):
            raise SetupError(f"{model_id}: {error}") from error
        return Answer(None, "", f"call failed: {type(error).__name__}: {error}"[:500],
                      time.perf_counter() - start, 0, 0, 0.0)
    seconds = time.perf_counter() - start

    move = None
    if problem is None:
        try:
            move = schema_class.model_validate_json(raw)
        except ValidationError as error:
            problem = f"invalid answer: {error}"[:500]
    cost = (tokens_in * model.input_price + tokens_out * model.output_price) / 1e6
    return Answer(move, raw, problem, seconds, tokens_in, tokens_out, cost)
