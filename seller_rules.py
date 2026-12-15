"""Seller's deterministic control layer.

Everything here is plain Python on the seller's server. The seller LLM proposes
a move; this module decides whether that move is allowed. MINIMUM_PRICE is
never put in a prompt (not even the seller's) and never returned to the buyer.
"""

import secrets
import uuid
from dataclasses import dataclass, field

RETAIL_PRICE = 1000
TARGET_PRICE = 890
MINIMUM_PRICE = 850  # confidential
MAX_OFFERS = 5


@dataclass
class Session:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    listing: dict | None = None  # public product facts the seller may state
    status: str = "open"  # open -> agreed -> finalized, or closed
    standing_price: int | None = None  # what the buyer may finalize at
    last_offer: int | None = None
    history: list = field(default_factory=list)
    # Chosen once per session, so retrying finalize can never create two codes.
    discount_code: str = field(
        default_factory=lambda: "DAYBED-" + secrets.token_hex(4).upper()
    )
    result: dict | None = None

    @property
    def offers_left(self):
        return MAX_OFFERS - len(self.history)


def check_offer(session, offer):
    """Return why a buyer's offer is inadmissible, or None."""
    if session.status != "open":
        return "This negotiation is no longer open."
    if session.offers_left <= 0:
        return "No offers left. Accept the seller's last price or walk away."
    if offer <= 0 or offer > RETAIL_PRICE:
        return f"Offers must be between $1 and ${RETAIL_PRICE}."
    if session.last_offer is not None and offer <= session.last_offer:
        return "Each new offer must be higher than your previous offer."
    return None


def may_accept(offer, floor=MINIMUM_PRICE):
    return offer >= floor


def check_seller_move(session, offer, action, counter_price, floor=MINIMUM_PRICE):
    """Return why the seller agent's proposed move is not allowed, or None.

    The text goes back to the seller LLM, so it must not reveal the floor.
    """
    if action == "accept":
        return None if may_accept(offer, floor) else (
            "You are not authorized to accept this offer. Counter or reject."
        )
    if action == "counter":
        if counter_price is None:
            return "A counter needs a counter_price."
        if counter_price < floor:
            return "You are not authorized to go that low. Propose a higher price."
        ceiling = session.standing_price or RETAIL_PRICE
        if counter_price > ceiling:
            return f"Your counter cannot be above your current price of ${ceiling}."
        if counter_price <= offer:
            return "Your counter must be above the buyer's offer. Otherwise accept."
    return None


def baseline_move(session, offer):
    """The original static policy, kept for comparison with the LLM."""
    if may_accept(offer):
        return "accept", None
    return "counter", TARGET_PRICE


def hold_move(session, offer):
    """Safe move when the LLM fails or keeps proposing disallowed moves.

    It holds the current price. Clamping to the floor would disclose the floor.
    """
    price = min(session.standing_price or RETAIL_PRICE, TARGET_PRICE)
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


def check_final_price(session, accepted_price):
    """Last gate before a discount exists. Trusts nothing decided earlier."""
    if session.status not in ("open", "agreed"):
        return "This negotiation is not available."
    if session.standing_price is None:
        return "The seller has not made or accepted an offer yet."
    if accepted_price != session.standing_price:
        return "Accepted price does not match the seller's price."
    if not MINIMUM_PRICE <= accepted_price <= RETAIL_PRICE:
        return "This price cannot be finalized."
    return None
