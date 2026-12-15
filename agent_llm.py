"""Shared LLM plumbing for the buyer and seller agents."""

import json
import re

import anthropic
from pydantic import ValidationError

DEFAULT_MODEL = "claude-opus-5-5"
MAX_ATTEMPTS = 3


class LLMUnavailable(Exception):
    """The model gave no usable answer; the caller should fall back."""


class LLMConfigError(Exception):
    """Credentials, model name or request are wrong; falling back would hide it."""


def ask(model, system, state, schema):
    """One structured decision. `state` is data; `system` holds the instructions."""
    # Server-side fallback: a declined request is re-run on another model.
    extra = {} if "haiku" in model else {
        "betas": ["server-side-fallback-2026-07-01"],
        "fallbacks": "default",
    }
    try:
        response = anthropic.Anthropic(timeout=90).beta.messages.parse(
            model=model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": json.dumps(state, indent=2)}],
            output_config={"effort": "medium"},
            output_format=schema,
            **extra,
        )
    except (
        anthropic.AuthenticationError,
        anthropic.PermissionDeniedError,
        anthropic.NotFoundError,
        anthropic.BadRequestError,
    ) as error:
        raise LLMConfigError(f"Claude API rejected the request: {error}") from error
    except (anthropic.APIError, ValidationError) as error:
        raise LLMUnavailable(str(error)) from error
    except TypeError as error:
        if "authentication" not in str(error):
            raise
        raise LLMConfigError(
            "No Claude credentials found. Run `ant auth login`, or add "
            "ANTHROPIC_API_KEY to .env."
        ) from error

    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise LLMUnavailable(f"Model stopped with: {response.stop_reason}")
    return response.parsed_output


def decide(model, system, state, schema, check):
    """Ask for a move until `check` allows it. Returns (move, rejected_moves)."""
    rejected = []
    for _ in range(MAX_ATTEMPTS):
        attempt = {**state, "rejected_attempts": rejected} if rejected else state
        move = ask(model, system, attempt, schema)
        problem = check(move)
        if problem is None:
            return move, rejected
        rejected.append({"move": move.model_dump(), "problem": problem})
    raise LLMUnavailable(f"No permitted move after {MAX_ATTEMPTS} attempts: "
                         f"{rejected[-1]['problem']}")


def safe_message(message, allowed_prices, fallback):
    """Replace a message that mentions any price not already on the table.

    Stops an agent disclosing its own budget or target to the other side.
    """
    numbers = {
        int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", message)
    }
    if any(n >= 100 and n not in allowed_prices for n in numbers):
        return fallback
    return message.strip()[:500] or fallback
