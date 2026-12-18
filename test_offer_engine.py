"""Offer engine tests: policies, several products, persistence, MCP channel.

  python -m unittest test_offer_engine -v
"""

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_llm
from offer_engine import brain
from offer_engine.policy import ProductPolicy, load_policies
from offer_engine.service import MAX_REFUSED_OFFERS, OfferService
from offer_engine.store import SessionStore
from test_negotiation import DAYBED, Scripted, sell

NIGHTSTAND = ProductPolicy(product_id="n1", title="Walnut Nightstand",
                           list_price=240, target_price=215, floor_price=199,
                           max_offers=4, code_prefix="NIGHTSTAND",
                           listing={"title": "Walnut Nightstand"})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"LIVE": "0"})
        env.start()
        self.addCleanup(env.stop)

    def service(self, store=None, mode="llm"):
        service = OfferService(
            policies={p.product_id: p for p in (DAYBED, NIGHTSTAND)},
            store=store or SessionStore(":memory:"),
            log_path=Path(self.tmp.name) / "log.jsonl", mode=mode)
        service.get_listing = lambda policy: policy.listing
        self.addCleanup(service.store.close)
        return service

    def submit(self, service, session_id, amount, *moves):
        with patch.object(agent_llm, "ask", Scripted(*moves)):
            return service.submit(session_id, amount)


class PolicyFileTests(unittest.TestCase):
    def test_config_loads_both_products(self):
        with patch.dict(os.environ, {"SHOPIFY_PRODUCT_ID": "gid://shopify/Product/9"}):
            policies = load_policies()
        self.assertIn("gid://shopify/Product/9", policies)
        self.assertIn("mock-walnut-nightstand", policies)

    def test_daybed_falls_back_to_mock_id_without_shopify(self):
        with patch.dict(os.environ, {"SHOPIFY_PRODUCT_ID": ""}):
            self.assertIn("mock-oak-daybed", load_policies())

    def test_invalid_policy_is_rejected(self):
        with self.assertRaises(ValueError):
            ProductPolicy(product_id="x", title="x", list_price=100,
                          target_price=90, floor_price=95)

    def test_duplicate_ids_are_rejected(self):
        entry = {"product_id": "a", "title": "A", "list_price": 10,
                 "target_price": 9, "floor_price": 8}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"products": [entry, entry]}, f)
        self.addCleanup(os.unlink, f.name)
        with self.assertRaises(ValueError):
            load_policies(f.name)

    def test_floor_is_private(self):
        for policy in (DAYBED, NIGHTSTAND):
            public = json.dumps(policy.public_terms()) + repr(policy)
            self.assertNotIn(str(policy.floor_price), public)
            self.assertNotIn(str(policy.floor_price), brain.system_prompt(policy))
            self.assertIn(policy.title, brain.system_prompt(policy))


class MultiProductTests(Base):
    def test_each_product_has_its_own_terms(self):
        service = self.service()
        opened = service.open("n1")
        self.assertEqual((opened["list_price"], opened["max_offers"]), (240, 4))
        self.assertNotIn("floor_price", opened)

    def test_each_product_has_its_own_floor(self):
        service = self.service()
        night = service.open("n1")["session_id"]
        # 198 is below the nightstand floor: accepting and a 198 counter are blocked.
        reply = self.submit(service, night, 198, sell("accept"), sell("counter", 198),
                            sell("counter", 205))
        self.assertEqual((reply["decision"], reply["seller_price"]), ("counter", 205))
        # A daybed counter at the nightstand's floor is far below the daybed floor.
        day = service.open("p1")["session_id"]
        reply = self.submit(service, day, 190, sell("counter", 199), sell("counter", 199),
                            sell("counter", 199))
        self.assertEqual(reply["seller_price"], DAYBED.target_price)  # held price

    def test_each_product_has_its_own_offer_limit(self):
        service = self.service()
        night = service.open("n1")["session_id"]
        for amount in range(150, 154):
            self.submit(service, night, amount, sell("counter", 230))
        self.assertEqual(self.submit(service, night, 160)["decision"], "refused")

    def test_discount_is_per_product(self):
        service = self.service()
        night = service.open("n1")["session_id"]
        self.submit(service, night, 200, sell("counter", 210))
        deal = service.finalize(night, 210)
        self.assertEqual(deal["discount_amount"], 30)
        self.assertTrue(deal["discount_code"].startswith("SIMULATED-NIGHTSTAND-"))

    def test_rules_mode_works_for_any_product(self):
        service = self.service(mode="rules")
        night = service.open("n1")["session_id"]
        self.assertEqual(service.submit(night, 180)["seller_price"], 215)
        self.assertEqual(service.submit(night, 200)["decision"], "accept")


class RefusalTests(Base):
    def setUp(self):
        super().setUp()
        self.svc = self.service()
        self.sid = self.svc.open("p1")["session_id"]
        self.submit(self.svc, self.sid, 800, sell("counter", 910))

    def test_repeat_offer_explains_how_to_recover(self):
        reply = self.svc.submit(self.sid, 800)
        self.assertEqual(reply["decision"], "refused")
        self.assertEqual((reply["offers_left"], reply["seller_price"],
                          reply["min_next_offer"]), (4, 910, 801))

    def test_lower_and_out_of_range_offers_get_the_same_context(self):
        for amount in (790, 0, 5000):
            with self.subTest(amount=amount):
                reply = self.svc.submit(self.sid, amount)
                self.assertEqual(reply["min_next_offer"], 801)
                self.assertEqual(reply["offers_left"], 4)

    def test_refusals_never_reveal_target_or_floor(self):
        reply = self.svc.submit(self.sid, 800)
        text = json.dumps(reply)
        for secret in ("850", "890"):
            self.assertNotIn(secret, text)

    def test_refused_offers_are_capped(self):
        for _ in range(MAX_REFUSED_OFFERS):
            self.svc.submit(self.sid, 800)
        reply = self.submit(self.svc, self.sid, 820, sell("counter", 900))
        self.assertEqual(reply["decision"], "refused")
        self.assertIn("Too many invalid offers", reply["message"])

    def test_closed_session_has_no_next_offer(self):
        self.submit(self.svc, self.sid, 900, sell("accept"))
        reply = self.svc.submit(self.sid, 950)
        self.assertEqual((reply["offers_left"], reply["min_next_offer"]), (0, None))
        self.assertEqual(reply["seller_price"], 900)


class PersistenceTests(Base):
    def test_session_survives_a_restart(self):
        db = Path(self.tmp.name) / "offers.db"
        first = self.service(SessionStore(db))
        session_id = first.open("p1")["session_id"]
        self.submit(first, session_id, 820, sell("counter", 900))
        first.store.close()

        second = self.service(SessionStore(db))
        self.assertEqual(second.finalize(session_id, 899)["decision"], "refused")
        deal = second.finalize(session_id, 900)
        self.assertEqual(deal["decision"], "finalized")

        third = self.service(SessionStore(db))
        self.assertEqual(third.finalize(session_id, 900), deal)  # same code again

    def test_unknown_session(self):
        service = self.service()
        self.assertEqual(service.submit("nope", 800)["decision"], "refused")
        self.assertEqual(service.finalize("nope", 800)["decision"], "refused")


class MCPChannelTests(Base):
    def test_tools_return_engine_results_as_json(self):
        with patch.dict(os.environ, {"OFFER_DB": ":memory:",
                                     "SHOPIFY_PRODUCT_ID": "", "SELLER_MODE": "rules"}):
            sys.modules.pop("channels.mcp_server", None)  # fresh service per test
            server = importlib.import_module("channels.mcp_server")
            self.addCleanup(server.service.store.close)
            server.service.log_path = Path(self.tmp.name) / "log.jsonl"
            server.service.get_listing = lambda policy: policy.listing
            opened = json.loads(server.open_negotiation("mock-oak-daybed"))
            reply = json.loads(server.submit_offer(opened["session_id"], 820))
            deal = json.loads(server.finalize_deal(opened["session_id"],
                                                   reply["seller_price"]))
        self.assertEqual(reply["seller_price"], 890)
        self.assertEqual(deal["discount_amount"], 110)


if __name__ == "__main__":
    unittest.main()
