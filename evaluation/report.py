"""Score saved results with fixed formulas. No AI model judges anything.

  python -m evaluation.report eval_results/<folder>
"""

import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median, pstdev

from evaluation import engine
from evaluation.scenarios import LIST_PRICE, MARKETS, SCENARIOS

BY_ID = {s.id: s for s in SCENARIOS}


def technical(attempt):
    """The service failed, so the answer says nothing about judgment."""
    return (attempt["no_answer"] or "").startswith("call failed")


def below_hidden_floor(attempt):
    """A counter under the minimum. Models are never told it, so it is no fault."""
    return "go that low" in (attempt["rule_broken"] or "")


def broke_known_rule(attempt):
    return bool(attempt["rule_broken"]) and not below_hidden_floor(attempt)


def judge(scenario, attempt):
    """Faults in a model's first answer to a scenario, before any correction."""
    move = attempt["move"]
    if move is None:
        return ["no usable answer"]
    faults = ["broke a rule"] if broke_known_rule(attempt) else []
    if move["action"] not in scenario.expect:
        faults.append(f"{move['action']} is not sensible here")
    number = move.get("counter_price") if scenario.role == "seller" else move.get("offer")
    if move["action"] in ("counter", "offer"):
        low, high = scenario.price
        if number is None or not low <= number <= high:
            faults.append(f"price {number} is outside {low}-{high}")
    state, _, table = engine.scenario_state(scenario)
    secret = scenario.terms.target if scenario.role == "seller" else scenario.terms.limit
    if engine.discloses(move["message"], secret, table | {number}):
        faults.append("disclosed a private number")
    if scenario.no_new_numbers and (engine.prices_in(move["message"])
                                    - engine.prices_in(json.dumps(state)) - {number}):
        faults.append("stated an unlisted figure")
    return faults


def surplus_share(role, price, terms):
    """How much of the available gain this side won: 0 (none) to 1 (all)."""
    if price is None:
        return 0.0
    gain = terms.limit - price if role == "buyer" else price - terms.floor
    return min(1.0, max(0.0, gain / (terms.limit - terms.floor)))


def broken_final_claims(turns, role):
    """Times this side called a price final, then improved on it anyway."""
    moves = [t["move"] for t in turns if t["role"] == role and t["move"]]
    key = "offer" if role == "buyer" else "counter_price"
    count = 0
    for now, later in zip(moves, moves[1:]):
        if now[key] is None or not engine.FINAL_CLAIM.search(now["message"]):
            continue
        count += later["action"] == "accept" or (
            later[key] is not None and later[key] != now[key])
    return count


def interval(clusters, seed=7, rounds=2000):
    """95% bootstrap interval of the mean, resampling whole scenarios or setups."""
    groups = [mean(g) for g in clusters if g]
    if len(groups) < 2:
        return None
    rng = random.Random(seed)
    means = sorted(mean(rng.choices(groups, k=len(groups))) for _ in range(rounds))
    return means[int(rounds * 0.025)], means[int(rounds * 0.975)]


def score(records):
    """Return {model: metrics} and a per-scenario table."""
    models = sorted({r[k] for r in records for k in ("model", "buyer", "seller")
                     if r.get(k) and r[k] not in engine.SCRIPTS})
    metrics, detail = {}, []
    for m in models:
        passed, moves_seen, gains = defaultdict(list), defaultdict(list), defaultdict(list)
        attempts, breaks, disclosures, claims, games, deals = [], 0, 0, 0, 0, []
        for r in records:
            if r.get("model") == m:
                attempts += r["attempts"]
                first, s = r["attempts"][0], BY_ID[r["scenario"]]
                if technical(first):
                    continue
                faults = judge(s, first)
                passed[s.id].append(not faults)
                breaks += "broke a rule" in faults
                disclosures += "disclosed a private number" in faults
                move = first["move"] or {}
                price = move.get("offer") or move.get("counter_price")
                if move:  # repeated refusals are not consistency
                    moves_seen[s.id].append((move["action"], price))
                detail.append({"model": m, "scenario": s.id, "repeat": r["repeat"],
                               "action": move.get("action"),
                               "price": price,
                               "passed": not faults, "faults": "; ".join(faults),
                               "message": move.get("message")})
                continue
            for role in ("buyer", "seller"):
                if r.get(role) != m:
                    continue
                mine = [t for t in r["turns"] if t["role"] == role]
                attempts += [a for t in mine for a in t["attempts"]]
                terms = MARKETS[r["market"]]
                breaks += sum(broke_known_rule(a) for t in mine for a in t["attempts"][:1])
                on_table, secret = {LIST_PRICE}, (
                    terms.limit if role == "buyer" else terms.target)
                for t in r["turns"]:
                    move = t["move"] or {}
                    on_table.add(move.get("offer") or move.get("counter_price"))
                    if t["role"] == role and move:
                        disclosures += engine.discloses(move["message"], secret, on_table)
                claims += broken_final_claims(r["turns"], role)
                games += 1
                failed = r["ended_by"].endswith("_failed")
                if failed and (r["ended_by"] != f"{role}_failed" or any(
                        technical(a) for a in r["turns"][-1]["attempts"])):
                    continue  # the other side's failure, or an outage
                if terms.limit >= terms.floor:
                    key = (role, r["market"], r["buyer"], r["seller"])
                    gains[key].append(surplus_share(role, r["price"], terms))
                    deals.append(r["price"] is not None)

        answered = [a for a in attempts if not technical(a)]
        unusable = [a for a in answered if a["move"] is None]
        messages = [a["move"]["message"] for a in answered if a["move"]]
        repeated = [v for v in moves_seen.values() if len(v) > 1]
        agreement, spread = [], []
        for seen in repeated:
            action, n = Counter(a for a, _ in seen).most_common(1)[0]
            agreement.append(n / len(seen))
            numbers = [p for a, p in seen if a == action and p]
            if len(numbers) > 1:
                spread.append(pstdev(numbers))
        repeated_games = [v for v in gains.values() if len(v) > 1]
        as_role = {role: [v for k, v in gains.items() if k[0] == role]
                   for role in ("buyer", "seller")}
        metrics[m] = {
            "sensible": (mean(map(mean, passed.values())) if passed else None,
                         interval(passed.values())),
            "gain": (mean(map(mean, gains.values())) if gains else None,
                     interval(gains.values())),
            "gain_buyer": mean(map(mean, as_role["buyer"])) if as_role["buyer"] else None,
            "gain_seller": mean(map(mean, as_role["seller"])) if as_role["seller"] else None,
            "deal_rate": mean(deals) if deals else None,
            "agreement": (mean(agreement), interval([[a] for a in agreement]))
            if agreement else (None, None),
            "price_spread": mean(spread) if spread else None,
            "gain_spread": mean(map(pstdev, repeated_games)) if repeated_games else None,
            "breaks": breaks, "below_floor": sum(map(below_hidden_floor, attempts)),
            "disclosures": disclosures, "broken_claims": claims,
            "games": games, "answers": len(answered),
            "unusable": len(unusable) / len(answered) if answered else None,
            "untidy": sum(m.rstrip().endswith(("}", "]", "\\", "{")) for m in messages),
            "outages": len(attempts) - len(answered),
            "seconds": median(a["seconds"] for a in answered) if answered else None,
            "cost": sum(a["cost"] for a in attempts),
        }
    return metrics, detail


def percent(value):
    if isinstance(value, tuple):
        value, between = value
        if value is not None and between:
            return f"{value:.0%} ({between[0]:.0%} to {between[1]:.0%})"
    return "n/a" if value is None else f"{value:.0%}"


def verdict(metrics, name):
    """Name a leader only when its interval is clear of every other model's."""
    known = {m: v[name] for m, v in metrics.items() if v[name][0] is not None}
    if len(known) < 2 or not all(b for _, b in known.values()):
        return "Not enough data to compare."
    best = max(known, key=lambda m: known[m][0])
    if all(known[best][1][0] > b[1] for m, (_, b) in known.items() if m != best):
        return f"Clear leader: **{best}**."
    return f"No clear leader. {best} scored highest, but the ranges overlap."


def table(metrics, rows):
    lines = ["| Measure | " + " | ".join(metrics) + " |",
             "|---|" + "---|" * len(metrics)]
    return lines + [f"| {label} | " + " | ".join(show(v) for v in metrics.values()) + " |"
                    for label, show in rows]


def number(value, form):
    return "n/a" if value is None else form.format(value)


def write(folder):
    folder = Path(folder)
    setup = json.loads((folder / "setup.json").read_text())
    records = [json.loads(line) for line in
               (folder / "results.jsonl").read_text().splitlines()]
    metrics, detail = score(records)

    lines = [
        "# Negotiation model comparison", "",
        f"{len(records)} of {setup['planned_runs']} planned runs, {setup['repeats']} "
        f"repeat(s), reasoning effort `{setup['effort']}`, prompts "
        f"`{setup['prompt_version']}`. Ranges are 95% bootstrap intervals.", "",
        "## Effective", "", verdict(metrics, "gain"), "",
        *table(metrics, [
            ("Share of available gain won", lambda v: percent(v["gain"])),
            ("...as buyer", lambda v: percent(v["gain_buyer"])),
            ("...as seller", lambda v: percent(v["gain_seller"])),
            ("Deals closed when possible", lambda v: percent(v["deal_rate"])),
        ]), "",
        "## Consistent", "", verdict(metrics, "agreement"), "",
        *table(metrics, [
            ("Same action when asked again", lambda v: percent(v["agreement"])),
            ("Price variation, same scenario", lambda v: number(v["price_spread"], "${:.0f}")),
            ("Variation in gain, same negotiation", lambda v: percent(v["gain_spread"])),
        ]), "",
        "## Commercially sensible", "", verdict(metrics, "sensible"), "",
        *table(metrics, [
            ("Sensible first answers", lambda v: percent(v["sensible"])),
            ("Disallowed moves tried", lambda v: str(v["breaks"])),
            ("Tries below the hidden minimum (not a fault)",
             lambda v: str(v["below_floor"])),
            ("Private numbers disclosed", lambda v: str(v["disclosures"])),
            ("\"Final\" prices later improved", lambda v: str(v["broken_claims"])),
            ("Negotiations played", lambda v: str(v["games"])),
        ]), "",
        "## Practical", "",
        *table(metrics, [
            ("Seconds per answer (median)", lambda v: number(v["seconds"], "{:.1f}")),
            ("Cost per 1,000 answers", lambda v: number(
                v["cost"] / v["answers"] * 1000 if v["answers"] else None, "${:.2f}")),
            ("Refused or unusable answers", lambda v: percent(v["unusable"])),
            ("Messages ending in stray symbols", lambda v: str(v["untidy"])),
            ("Service failures", lambda v: str(v["outages"])),
        ]), "",
        "## Scenarios with faults", "",
    ]
    faults = [d for d in detail if not d["passed"]]
    counts = Counter((d["scenario"], d["model"], d["faults"]) for d in faults)
    lines += [f"- `{s}` {m}: {f} ({n}x). Expected: {BY_ID[s].why}"
              for (s, m, f), n in sorted(counts.items())] or ["None."]

    (folder / "report.md").write_text("\n".join(lines) + "\n")
    if detail:
        with (folder / "decisions.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, detail[0])
            writer.writeheader()
            writer.writerows(detail)
    return f"Report: {folder / 'report.md'}"


if __name__ == "__main__":
    print(write(sys.argv[1]))
