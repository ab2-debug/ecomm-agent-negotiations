"""Seller's deterministic control layer, per product.

Everything here is plain Python on the seller's server. The seller LLM proposes
a move; this module decides whether that move is allowed. A product's
floor_price is never put in a prompt (not even the seller's) and never returned
to the buyer.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_POLICY_FILE = Path(__file__).parent.parent / "config" / "policies.json"


@dataclass(frozen=True)
class ProductPolicy:
    product_id: str
    title: str
    list_price: int
    target_price: int
    floor_price: int = field(repr=False)  # confidential
    max_offers: int = 5
    code_prefix: str = "DEAL"
    listing: dict | None = None  # public product facts the seller may state
    # Public: a budget within this fraction below list price reveals the offer box.
    reveal_band: float = 0.2

    def __post_init__(self):
        if not 0 < self.floor_price <= self.target_price <= self.list_price:
            raise ValueError(
                f"{self.product_id}: need 0 < floor <= target <= list price")
        if self.max_offers < 1:
            raise ValueError(f"{self.product_id}: max_offers must be at least 1")
        if not 0 < self.reveal_band < 1:
            raise ValueError(f"{self.product_id}: reveal_band must be between 0 and 1")

    def public_terms(self):
        """What a buyer may see. Never includes the target or the floor."""
        return {"product_id": self.product_id, "title": self.title,
                "list_price": self.list_price, "max_offers": self.max_offers,
                "reveal_band": self.reveal_band}


def _resolve_id(raw):
    if not raw.startswith("env:"):
        return raw
    name, _, default = raw[4:].partition("|")
    return os.environ.get(name) or default or None


def load_policies(path=None):
    """Return {product_id: ProductPolicy} from the JSON policy file."""
    path = Path(path or os.getenv("OFFER_POLICY_FILE") or DEFAULT_POLICY_FILE)
    data = json.loads(path.read_text())
    policies = {}
    for entry in data["products"]:
        entry = dict(entry)
        product_id = _resolve_id(entry.pop("product_id"))
        if not product_id:
            continue
        if product_id in policies:
            raise ValueError(f"Duplicate product_id {product_id}")
        policies[product_id] = ProductPolicy(product_id=product_id, **entry)
    return policies


# --- rules -----------------------------------------------------------------

def check_offer(policy, session, offer):
    """Return why a buyer's offer is inadmissible, or None."""
    if session.status != "open":
        return "This negotiation is no longer open."
    if session.offers_left(policy) <= 0:
        return "No offers left. Accept the seller's last price or walk away."
    if offer <= 0 or offer > policy.list_price:
        return f"Offers must be between $1 and ${policy.list_price}."
    if session.last_offer is not None and offer <= session.last_offer:
        return "Each new offer must be higher than your previous offer."
    return None


def may_accept(policy, offer):
    return offer >= policy.floor_price


def check_seller_move(policy, session, offer, action, counter_price):
    """Return why the seller agent's proposed move is not allowed, or None.

    The text goes back to the seller LLM, so it must not reveal the floor.
    """
    if action == "accept":
        return None if may_accept(policy, offer) else (
            "You are not authorized to accept this offer. Counter or reject."
        )
    if action == "counter":
        if counter_price is None:
            return "A counter needs a counter_price."
        if counter_price < policy.floor_price:
            return "You are not authorized to go that low. Propose a higher price."
        ceiling = session.standing_price or policy.list_price
        if counter_price > ceiling:
            return f"Your counter cannot be above your current price of ${ceiling}."
        if counter_price <= offer:
            return "Your counter must be above the buyer's offer. Otherwise accept."
    return None


def baseline_move(policy, session, offer):
    """The original static policy, kept for comparison with the LLM."""
    if may_accept(policy, offer):
        return "accept", None
    return "counter", policy.target_price


def hold_move(policy, session, offer):
    """Safe move when the LLM fails or keeps proposing disallowed moves.

    It holds the current price. Clamping to the floor would disclose the floor.
    """
    price = min(session.standing_price or policy.list_price, policy.target_price)
    return ("accept", None) if offer >= price else ("counter", price)


def apply_move(session, offer, action, counter_price, message):
    session.last_offer = offer
    session.history.append({
        "buyer_offer": offer,
        "seller_action": action,
        "seller_price": counter_price,
        "seller_message": message,
    })
    if action == "accept":
        session.status, session.standing_price = "agreed", offer
    elif action == "counter":
        session.standing_price = counter_price
    else:
        session.status = "closed"


def check_final_price(policy, session, accepted_price):
    """Last gate before a discount exists. Trusts nothing decided earlier."""
    if session.status not in ("open", "agreed"):
        return "This negotiation is not available."
    if session.standing_price is None:
        return "The seller has not made or accepted an offer yet."
    if accepted_price != session.standing_price:
        return "Accepted price does not match the seller's price."
    if not policy.floor_price <= accepted_price <= policy.list_price:
        return "This price cannot be finalized."
    return None
