"""OfferService: the one entry point every channel (MCP, web form, ...) calls.

Returns plain dicts. Errors meant for the buyer come back as
{"decision": "refused", "message": ...}; details stay in the private log.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from agent_llm import LLMConfigError
from offer_engine import brain, catalog, discounts
from offer_engine import policy as rules
from offer_engine.session import Session
from offer_engine.store import SessionStore

DEFAULT_LOG = Path(__file__).parent.parent / "runs" / "seller_private.jsonl"
MAX_REFUSED_OFFERS = 10  # per session; refused offers don't count against max_offers


def refused(message):
    return {"decision": "refused", "message": message}


def refused_with_context(policy, session, message):
    """A refusal that tells the buyer how to recover. Everything here is
    already known to the buyer: no target, no floor."""
    can_offer = session.status == "open" and session.offers_left(policy) > 0
    return {
        **refused(message),
        "offers_left": session.offers_left(policy) if session.status == "open" else 0,
        "seller_price": session.standing_price,
        "min_next_offer": (session.last_offer or 0) + 1 if can_offer else None,
    }


class OfferService:
    def __init__(self, policies=None, store=None, log_path=None, mode=None):
        self.policies = policies if policies is not None else rules.load_policies()
        self.store = store or SessionStore()
        self.log_path = Path(log_path or DEFAULT_LOG)
        self.mode = mode  # None: read SELLER_MODE at call time
        # Indirection points so tests (and channels) can swap them.
        self.get_listing = catalog.get_listing
        self.create_discount = discounts.create_discount

    def _mode(self):
        return self.mode or os.getenv("SELLER_MODE", "llm")

    def log_private(self, session, event):
        """Seller-side audit trail. Never sent to the buyer."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a") as file:
            file.write(json.dumps({
                "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "session_id": session.id, "product_id": session.product_id,
                **event}) + "\n")

    def log_reveal(self, visitor_id, reveal):
        """Record one reveal decision (from reveal_for_visitor) for the
        treatment vs. holdout comparison. Never includes target or floor."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a") as file:
            file.write(json.dumps({
                "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "event": "reveal", "visitor_id": visitor_id, **reveal}) + "\n")

    def _load(self, session_id):
        session = self.store.get(session_id)
        policy = self.policies.get(session.product_id) if session else None
        return session, policy

    def open(self, product_id):
        policy = self.policies.get(product_id)
        if not policy:
            return refused("This product is not open to negotiation.")
        session = Session(product_id=product_id, code_prefix=policy.code_prefix)
        self.store.save(session)
        return {"decision": "opened", "session_id": session.id,
                **policy.public_terms()}

    def submit(self, session_id, offer, message=""):
        session, policy = self._load(session_id)
        if not session or not policy:
            return refused("Negotiation session not found.")
        if session.refused_offers >= MAX_REFUSED_OFFERS:
            return refused_with_context(
                policy, session, "Too many invalid offers in this session.")
        if problem := rules.check_offer(policy, session, offer):
            session.refused_offers += 1
            self.store.save(session)
            self.log_private(session, {"event": "refused", "offer": offer,
                                       "reason": problem})
            return refused_with_context(policy, session, problem)

        try:
            action, price, reply, private = brain.seller_move(
                policy, session, self.get_listing(policy), offer, message,
                self._mode())
        except LLMConfigError as error:
            self.log_private(session, {"event": "config_error", "error": str(error)})
            return refused("The seller's agent is not configured. See the seller log.")

        rules.apply_move(session, offer, action, price, reply)
        self.store.save(session)
        self.log_private(session, {"event": "offer", "offer": offer, "action": action,
                                   "counter_price": price, "message": reply,
                                   **private})
        return {
            "decision": action,
            "seller_price": session.standing_price if action != "reject" else None,
            "message": reply,
            "offers_left": session.offers_left(policy),
        }

    def finalize(self, session_id, accepted_price):
        session, policy = self._load(session_id)
        if not session or not policy:
            return refused("Negotiation session not found.")
        if session.status == "finalized":
            return session.result  # same code, never a second one
        if problem := rules.check_final_price(policy, session, accepted_price):
            return refused(problem)

        amount = policy.list_price - accepted_price
        try:
            discount = (self.create_discount(policy, amount, session.discount_code)
                        if amount else {"discount_code": None, "discount_amount": 0})
        except Exception as error:
            # Details stay on the seller's side.
            self.log_private(session, {"event": "discount_error", "error": str(error)})
            return {"decision": "error",
                    "message": "Could not create the discount."}

        session.status = "finalized"
        session.result = {"decision": "finalized", "agreed_price": accepted_price,
                          **discount}
        self.store.save(session)
        self.log_private(session, {"event": "finalized", **session.result})
        return session.result
