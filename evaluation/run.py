"""Run the comparison. Simulated only: never touches Shopify.

  python -m evaluation.run --dry-run              count the work, spend nothing
  python -m evaluation.run --models claude-sonnet-5-5 --repeats 1
  python -m evaluation.run                        all three everyday models

Parts: decisions (fixed scenarios), scripted (full negotiations against the same
scripted opponents), headtohead (the models against each other).
"""

import argparse
import itertools
import json
import os
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

from evaluation import engine, prompts, report
from evaluation.providers import EFFORT, KEY_NAMES, MODELS, SetupError
from evaluation.scenarios import MARKETS, SCENARIOS

ROOT = Path(__file__).parent.parent
PARTS = ("decisions", "scripted", "headtohead")


def load_keys():
    values = dotenv_values(ROOT / ".env")
    for name in KEY_NAMES.values():
        if values.get(name):
            os.environ.setdefault(name, values[name])


def build_jobs(models, parts, repeats):
    jobs = []
    for n in range(repeats):
        if "decisions" in parts:
            jobs += [{"part": "decisions", "model": m, "scenario": s.id, "repeat": n}
                     for m in models for s in SCENARIOS]
        if "scripted" in parts:
            for m, market, script in itertools.product(models, MARKETS, engine.SCRIPTS):
                jobs.append({"part": "scripted", "buyer": m, "seller": script,
                             "market": market, "repeat": n})
                jobs.append({"part": "scripted", "buyer": script, "seller": m,
                             "market": market, "repeat": n})
        if "headtohead" in parts:
            jobs += [{"part": "headtohead", "buyer": b, "seller": s,
                      "market": market, "repeat": n}
                     for b, s in itertools.permutations(models, 2)
                     for market in ("demo", "wide")]
    random.Random(7).shuffle(jobs)  # spread time-of-day effects over all models
    return jobs


def do(job):
    if job["part"] == "decisions":
        s = next(s for s in SCENARIOS if s.id == job["scenario"])
        state, problem_of, _ = engine.scenario_state(s)
        _, attempts = engine.attempt(job["model"], s.role, state, problem_of)
        return {**job, "attempts": attempts}
    return {**job, **engine.negotiate(job["buyer"], job["seller"], MARKETS[job["market"]])}


def check_access(models):
    """One real decision per model, so every key problem shows up before the run."""
    problems = []
    for m in models:
        try:
            first = do({"part": "decisions", "model": m, "scenario": SCENARIOS[0].id,
                        "repeat": 0})["attempts"][0]
            if first["no_answer"]:
                problems.append(f"{m}: {first['no_answer']}")
        except SetupError as error:
            problems.append(str(error))
    return problems


def all_attempts(record):
    return record.get("attempts") or [
        a for t in record.get("turns", []) for a in t["attempts"]]


def run(jobs, out, max_cost, workers):
    """Run jobs in parallel, saving each as it finishes. Returns (spent, stop reason)."""
    lock, state = threading.Lock(), {"spent": 0.0, "stop": None, "done": 0}

    def work(job):
        if state["stop"]:
            return
        try:
            record = do(job)
        except SetupError as error:
            state["stop"] = f"setup problem. {error}"
            return
        with lock:
            state["spent"] += sum(a["cost"] for a in all_attempts(record))
            state["done"] += 1
            with out.open("a") as file:
                file.write(json.dumps(record) + "\n")
            if state["done"] % 25 == 0:
                print(f"  {state['done']}/{len(jobs)} done, ${state['spent']:.2f} spent",
                      flush=True)
            if state["spent"] >= max_cost and not state["stop"]:
                state["stop"] = f"reached the ${max_cost:.2f} spending cap"

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(work, jobs))
    return state["spent"], state["stop"]


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", nargs="+", default=["everyday"],
                        help="model IDs, or a tier: everyday, flagship")
    parser.add_argument("--parts", nargs="+", choices=PARTS, default=list(PARTS))
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--max-cost", type=float, default=2.0,
                        help="stop starting new work at this many US dollars")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    models = [m for name in args.models for m in
              ([i for i, spec in MODELS.items() if spec.tier == name] or [name])]
    if unknown := [m for m in models if m not in MODELS]:
        sys.exit(f"Unknown model {unknown}. Choose from: {', '.join(MODELS)}")
    jobs = build_jobs(models, args.parts, args.repeats)
    for part in PARTS:
        print(f"{part}: {sum(j['part'] == part for j in jobs)} runs")
    if args.dry_run:
        return

    load_keys()
    for m in models:  # Claude can also use an `ant auth login` sign-in
        key = KEY_NAMES[MODELS[m].provider]
        if MODELS[m].provider != "claude" and not os.environ.get(key):
            sys.exit(f"{m} needs {key} in .env")

    if problems := check_access(models):
        sys.exit("Not started. Fix these first:\n- " + "\n- ".join(problems))

    folder = ROOT / "eval_results" / f"{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True)
    (folder / "setup.json").write_text(json.dumps({
        "models": models, "parts": args.parts, "repeats": args.repeats,
        "effort": EFFORT, "prompt_version": prompts.VERSION,
        "planned_runs": len(jobs)}, indent=2))
    spent, stopped = run(jobs, folder / "results.jsonl", args.max_cost, args.workers)
    print(f"\nSpent about ${spent:.2f}.")
    if stopped:
        print(f"STOPPED EARLY: {stopped}")
    if (folder / "results.jsonl").exists():
        print(report.write(folder))


if __name__ == "__main__":
    main()
