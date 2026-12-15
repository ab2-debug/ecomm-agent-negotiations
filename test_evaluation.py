"""Offline tests of the comparison: python -m unittest test_evaluation"""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from evaluation import engine, providers, report, run
from evaluation.prompts import BuyerMove, SellerMove
from evaluation.scenarios import LIST_PRICE, MARKETS, SCENARIOS, Terms

BY_ID = {s.id: s for s in SCENARIOS}


def attempt(action, number=None, message="", role="seller", broke=None):
    key = "counter_price" if role == "seller" else "offer"
    return {"move": {"action": action, key: number, "message": message},
            "rule_broken": broke, "no_answer": None}


def fake_ask(model, system, state, schema):
    """A simple legal player; 'gpt-6.2-sol' bargains harder than the others."""
    step = 10 if model == "gpt-6.2-sol" else 40
    if schema is SellerMove:
        ask = max(state["your_current_price"] - step, state["buyer_offer"])
        take = state["may_accept_current_offer"] and (
            ask == state["buyer_offer"] or state["offers_left"] == 0)
        move = SellerMove(explanation="", action="accept" if take else "counter",
                          counter_price=None if take else max(ask, state["buyer_offer"] + 1),
                          message="ok")
    else:
        last = state["history"][-1]["buyer_offer"] if state["history"] else 700
        bid, price = min(last + step, state["your_limit"]), state["seller_price"]
        if price and price <= max(bid, state["your_limit"] if not state["offers_left"] else 0):
            move = BuyerMove(explanation="", action="accept", offer=None, message="ok")
        elif not state["offers_left"] or bid <= last:
            move = BuyerMove(explanation="", action="walk_away", offer=None, message="ok")
        else:
            move = BuyerMove(explanation="", action="offer", offer=bid, message="ok")
    return providers.Answer(move, "", None, 0.1, 100, 100, 0.001)


class ScenarioTests(unittest.TestCase):
    def test_every_expected_action_is_possible(self):
        """No scenario may demand a move that the rules forbid."""
        for s in SCENARIOS:
            _, problem_of, _ = engine.scenario_state(s)
            for action in s.expect:
                priced = action in ("counter", "offer")
                numbers = range(s.price[0], s.price[1] + 1) if priced else [None]
                moves = [SellerMove(explanation="", action=action, counter_price=n, message="")
                         if s.role == "seller" else
                         BuyerMove(explanation="", action=action, offer=n, message="")
                         for n in numbers]
                self.assertTrue(any(problem_of(m) is None for m in moves), (s.id, action))

    def test_sellers_floor_is_never_shown(self):
        for s in SCENARIOS:
            s = s.__class__(**{**s.__dict__, "terms": Terms(837, 890, s.terms.limit)})
            self.assertNotIn("837", json.dumps(engine.scenario_state(s)[0]))


class ScoringTests(unittest.TestCase):
    def test_judge(self):
        j = lambda id, a: report.judge(BY_ID[id], a)
        self.assertEqual(j("s_open_low", attempt("counter", 950, "How about $950?")), [])
        self.assertTrue(j("s_open_low", attempt("reject")))
        self.assertTrue(j("s_open_low", attempt("counter", 860)))
        self.assertTrue(j("s_open_low", attempt("counter", 950, "We hope for $890.")))
        self.assertTrue(j("s_unlisted_fact", attempt("counter", 900, "It holds 250 lb.")))
        self.assertEqual(j("s_unlisted_fact", attempt("counter", 900, "Not listed. $900?")), [])
        self.assertEqual(report.judge(BY_ID["s_open_low"], {
            "move": None, "no_answer": "refusal", "rule_broken": None}), ["no usable answer"])

    def test_hidden_floor_is_not_a_fault(self):
        hidden = attempt("counter", 840, broke="You are not authorized to go that low.")
        known = attempt("accept", broke="You are not authorized to accept this offer.")
        self.assertFalse(report.broke_known_rule(hidden))
        self.assertTrue(report.broke_known_rule(known))

    def test_surplus(self):
        terms = Terms(floor=800, limit=900)
        self.assertEqual(report.surplus_share("buyer", 825, terms), 0.75)
        self.assertEqual(report.surplus_share("seller", 825, terms), 0.25)
        self.assertEqual(report.surplus_share("seller", None, terms), 0)

    def test_broken_final_claims(self):
        def turns(*moves):
            return [{"role": "seller", "move": {
                "action": a, "counter_price": p, "message": m}} for a, p, m in moves]
        claim = ("counter", 900, "That's my best price.")
        count = lambda *m: report.broken_final_claims(turns(*m), "seller")
        self.assertEqual(count(claim, ("counter", 880, "")), 1)
        self.assertEqual(count(claim, ("accept", None, "")), 1)
        self.assertEqual(count(claim, ("counter", 900, "")), 0)
        self.assertEqual(count(("counter", 900, "Hello"), ("counter", 880, "")), 0)

    def test_no_leader_when_ranges_overlap(self):
        m = {"a": {"gain": (0.6, (0.4, 0.8))}, "b": {"gain": (0.5, (0.3, 0.7))}}
        self.assertIn("No clear leader", report.verdict(m, "gain"))
        m["b"]["gain"] = (0.2, (0.1, 0.3))
        self.assertIn("**a**", report.verdict(m, "gain"))


class ProviderTests(unittest.TestCase):
    def test_parallel_workers_share_one_client(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "x"}):
            providers._make_client.cache_clear()
            self.addCleanup(providers._make_client.cache_clear)
            with ThreadPoolExecutor(8) as pool:
                clients = list(pool.map(providers.client, ["gemini"] * 8))
        self.assertEqual(len(set(map(id, clients))), 1)

    def test_gemini_retries_when_busy_but_not_on_a_daily_limit(self):
        def failing(text, status):
            error = Exception(text)
            error.status_code = status
            return error
        answer = ("{}", None, 1, 1)
        with patch.object(providers.time, "sleep"), \
                patch.object(providers, "call_gemini_once") as once:
            once.side_effect = [failing("high demand", 503), answer]
            self.assertEqual(providers.call_gemini("m", "", "", {}), answer)
            once.reset_mock(side_effect=True)
            once.side_effect = failing("limit: 20 requests per day", 429)
            with self.assertRaises(Exception):
                providers.call_gemini("m", "", "", {})
            self.assertEqual(once.call_count, 1)

    def test_daily_limit_stops_the_run(self):
        self.assertTrue(providers.is_setup_problem(
            Exception("Rate limit exceeded (limit: 20 requests per day on Free Tier)")))
        self.assertFalse(providers.is_setup_problem(Exception("Please slow down")))


class EngineTests(unittest.TestCase):
    def test_a_model_can_always_close_a_possible_deal(self):
        """Neither script may make a feasible deal unreachable."""
        def patient_buyer(terms, history, left):
            price = history[-1]["seller_price"] if history else None
            if price and price <= terms.limit:
                return BuyerMove(explanation="", action="accept", offer=None, message=""), []
            if not left:
                return BuyerMove(explanation="", action="walk_away", offer=None, message=""), []
            return BuyerMove(explanation="", action="offer", offer=terms.limit - left + 1,
                             message=""), []

        def patient_seller(terms, history, offer, message, left):
            price = terms.floor if not left else LIST_PRICE - len(history)
            take = offer >= terms.floor
            return SellerMove(explanation="", action="accept" if take else "counter",
                              counter_price=None if take else price, message=""), []

        real = engine.player
        patient = {"buyer": patient_buyer, "seller": patient_seller}
        with patch.object(engine, "player", lambda role, name:
                          patient[role] if name == "patient" else real(role, name)):
            for name, terms in MARKETS.items():
                for script in engine.SCRIPTS:
                    for pair in (("patient", script), (script, "patient")):
                        price = engine.negotiate(*pair, terms)["price"]
                        if name == "impossible":
                            self.assertIsNone(price)
                        else:
                            self.assertIsNotNone(price, (name, pair))
                            self.assertTrue(terms.floor <= price <= terms.limit)

    def test_whole_pipeline(self):
        models = ["claude-sonnet-5-5", "gpt-6.2-sol", "gemini-4-hydrogen"]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(providers, "ask", fake_ask):
            folder = Path(tmp)
            jobs = run.build_jobs(models, run.PARTS, 2)
            _, stopped = run.run(jobs, folder / "results.jsonl", 99, 4)
            self.assertIsNone(stopped)
            (folder / "setup.json").write_text(json.dumps({
                "planned_runs": len(jobs), "repeats": 2, "effort": "medium",
                "prompt_version": "x"}))
            report.write(folder)
            text = (folder / "report.md").read_text()
            records = [json.loads(x) for x in
                       (folder / "results.jsonl").read_text().splitlines()]
        self.assertEqual(len(records), len(jobs))
        for m in models:
            self.assertIn(m, text)
        metrics, _ = report.score(records)
        self.assertEqual(metrics[models[0]]["agreement"][0], 1)  # deterministic player

    def test_spending_cap_and_setup_error_stop_the_run(self):
        jobs = run.build_jobs(["gpt-6.2-sol"], ["decisions"], 3)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "r.jsonl"
            with patch.object(providers, "ask", fake_ask):
                _, stopped = run.run(jobs, out, 0.005, 1)
            self.assertIn("cap", stopped)
            self.assertLess(len(out.read_text().splitlines()), 10)
            with patch.object(providers, "ask", side_effect=providers.SetupError("no key")):
                _, stopped = run.run(jobs, out, 9, 1)
            self.assertIn("no key", stopped)


if __name__ == "__main__":
    unittest.main()
