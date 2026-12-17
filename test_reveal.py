"""Reveal rule tests. python -m unittest test_reveal -v"""

import json
import unittest
from dataclasses import replace

from offer_engine.policy import ProductPolicy, load_policies
import tempfile
from pathlib import Path

from offer_engine.reveal import (BOX, HOLDOUT, LINK, TREATMENT, in_holdout,
                                 recoverable, reveal_for_visitor, reveal_offer)
from offer_engine.service import OfferService
from offer_engine.store import SessionStore
from web.signals import Signal

DAYBED = ProductPolicy(product_id="p1", title="Daybed", list_price=1000,
                       target_price=890, floor_price=850)


class RevealTests(unittest.TestCase):
    def test_box_only_inside_the_band(self):
        cases = {None: LINK, 700: LINK, 799: LINK, 800: BOX, 900: BOX,
                 999: BOX, 1000: LINK, 1200: LINK}
        for budget, expected in cases.items():
            with self.subTest(budget=budget):
                signal = None if budget is None else Signal(budget, "filter")
                self.assertEqual(reveal_offer(DAYBED, signal), expected)

    def test_weak_signal_shows_link(self):
        self.assertEqual(reveal_offer(DAYBED, Signal(None, "sort")), LINK)

    def test_decision_never_depends_on_floor_or_target(self):
        variants = [replace(DAYBED, floor_price=f, target_price=t)
                    for f, t in ((850, 890), (500, 990), (999, 999), (100, 100))]
        for budget in range(500, 1201, 7):
            signal = Signal(budget, "filter")
            decisions = {reveal_offer(v, signal) for v in variants}
            self.assertEqual(len(decisions), 1, f"budget {budget} leaks floor/target")

    def test_band_is_validated_and_public(self):
        for band in (0, 1, -0.1, 1.5):
            with self.subTest(band=band), self.assertRaises(ValueError):
                replace(DAYBED, reveal_band=band)
        self.assertEqual(DAYBED.public_terms()["reveal_band"], 0.2)

    def test_config_sets_a_band_per_product(self):
        for policy in load_policies().values():
            self.assertEqual(policy.reveal_band, 0.2)


class RecoverTests(unittest.TestCase):
    POLICIES = {p.product_id: p for p in (
        DAYBED,
        replace(DAYBED, product_id="n1", title="Nightstand", list_price=240,
                target_price=215, floor_price=199),
        replace(DAYBED, product_id="s1", title="Sofa", list_price=2000,
                target_price=1800, floor_price=1700),
    )}

    def test_only_in_band_products_come_back(self):
        found = recoverable(self.POLICIES, Signal(900, "filter"))
        self.assertEqual([p.product_id for p in found], ["p1"])

    def test_products_already_shown_are_skipped(self):
        self.assertEqual(recoverable(self.POLICIES, Signal(900, "filter"), {"p1"}), [])

    def test_no_signal_recovers_nothing(self):
        self.assertEqual(recoverable(self.POLICIES, None), [])
        self.assertEqual(recoverable(self.POLICIES, Signal(None, "sort")), [])

    def test_sorted_by_list_price(self):
        policies = dict(self.POLICIES)
        policies["p2"] = replace(DAYBED, product_id="p2", list_price=950,
                                 target_price=900, floor_price=880)
        found = recoverable(policies, Signal(900, "filter"))
        self.assertEqual([p.product_id for p in found], ["p2", "p1"])


class HoldoutTests(unittest.TestCase):
    def test_assignment_is_stable(self):
        for visitor in ("a", "b", "visitor-123"):
            self.assertEqual({in_holdout(visitor) for _ in range(5)}, {in_holdout(visitor)})

    def test_about_twenty_percent(self):
        share = sum(in_holdout(f"v{i}") for i in range(20000)) / 20000
        self.assertAlmostEqual(share, 0.20, delta=0.015)

    def test_edges_and_validation(self):
        self.assertFalse(any(in_holdout(f"v{i}", 0) for i in range(500)))
        self.assertTrue(all(in_holdout(f"v{i}", 100) for i in range(500)))
        for pct in (-1, 101):
            with self.assertRaises(ValueError):
                in_holdout("v", pct)

    def test_holdout_gets_the_link_even_when_box_would_show(self):
        signal = Signal(900, "filter")
        holdout = next(f"v{i}" for i in range(1000) if in_holdout(f"v{i}"))
        treated = next(f"v{i}" for i in range(1000) if not in_holdout(f"v{i}"))
        self.assertEqual(reveal_for_visitor(DAYBED, signal, holdout),
                         {"product_id": "p1", "decision": LINK, "would_be": BOX,
                          "group": HOLDOUT, "signal_source": "filter", "budget": 900})
        self.assertEqual(reveal_for_visitor(DAYBED, signal, treated)["decision"], BOX)
        self.assertEqual(reveal_for_visitor(DAYBED, signal, treated)["group"], TREATMENT)

    def test_reveal_is_logged_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "log.jsonl"
            service = OfferService(policies={"p1": DAYBED}, store=SessionStore(":memory:"),
                                   log_path=log)
            self.addCleanup(service.store.close)
            service.log_reveal("v1", reveal_for_visitor(DAYBED, Signal(900, "search"), "v1"))
            entry = json.loads(log.read_text())
        self.assertEqual((entry["event"], entry["visitor_id"], entry["budget"]),
                         ("reveal", "v1", 900))
        self.assertNotIn("850", json.dumps(entry))
        self.assertNotIn("890", json.dumps(entry))


if __name__ == "__main__":
    unittest.main()
