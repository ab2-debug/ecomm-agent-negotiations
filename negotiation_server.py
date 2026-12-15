"""Seller MCP server: LLM negotiation behind deterministic price controls.

Environment:
  SELLER_MODE  llm (default) or rules (the original static policy)
  LIVE         1 creates real Shopify discounts; otherwise codes are simulated
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv(Path(__file__).with_name(".env"))

import seller_rules as rules
import shopify_checkout
from agent_llm import LLMConfigError
from seller_llm import seller_move

mcp = FastMCP("Seller Negotiation Agent", log_level="WARNING")
sessions = {}
PRIVATE_LOG = Path(__file__).with_name("runs") / "seller_private.jsonl"


def log_private(session, event):
    """Seller-side audit trail. Never sent to the buyer."""
    PRIVATE_LOG.parent.mkdir(exist_ok=True)
    with PRIVATE_LOG.open("a") as file:
        file.write(json.dumps({
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "session_id": session.id, **event}) + "\n")


def create_discount(amount, code):
    if os.getenv("LIVE") != "1":
        return {"discount_code": "SIMULATED-" + code, "discount_amount": amount}
    from seller_mcp import create_shopify_discount  # needs Shopify credentials
    return create_shopify_discount(amount, code)


def get_listing(product_id):
    """The store's own listing, so the seller only states what is published."""
    try:
        found = shopify_checkout.search("Nordic Solid Oak Daybed")
    except Exception:
        return None
    return next(({"title": p["title"], "description": p["description"]}
                 for p in found if p["product_id"] == product_id), None)


def refuse(message):
    return json.dumps({"decision": "refused", "message": message})


@mcp.tool()
def open_negotiation(product_id: str) -> str:
    """Start negotiating a product. Returns a session_id and the public terms."""
    if product_id != os.environ.get("SHOPIFY_PRODUCT_ID"):
        return refuse("This product is not open to negotiation.")
    session = rules.Session(listing=get_listing(product_id))
    sessions[session.id] = session
    return json.dumps({
        "decision": "opened",
        "session_id": session.id,
        "list_price": rules.RETAIL_PRICE,
        "max_offers": rules.MAX_OFFERS,
    })


@mcp.tool()
def submit_offer(session_id: str, offer: int, message: str = "") -> str:
    """Make an offer in whole dollars. The seller accepts, counters or rejects."""
    session = sessions.get(session_id)
    if not session:
        return refuse("Negotiation session not found.")
    if problem := rules.check_offer(session, offer):
        return refuse(problem)

    try:
        action, price, reply, private = seller_move(
            session, offer, message, os.getenv("SELLER_MODE", "llm"))
    except LLMConfigError as error:
        log_private(session, {"event": "config_error", "error": str(error)})
        return refuse("The seller's agent is not configured. See the seller log.")

    rules.apply_move(session, offer, action, price, reply)
    log_private(session, {"event": "offer", "offer": offer, "action": action,
                          "counter_price": price, "message": reply, **private})
    return json.dumps({
        "decision": action,
        "seller_price": session.standing_price if action != "reject" else None,
        "message": reply,
        "offers_left": session.offers_left,
    })


@mcp.tool()
def finalize_deal(session_id: str, accepted_price: int) -> str:
    """Finalize at the seller's accepted or countered price; issues the discount."""
    session = sessions.get(session_id)
    if not session:
        return refuse("Negotiation session not found.")
    if session.status == "finalized":
        return json.dumps(session.result)  # same code, never a second one
    if problem := rules.check_final_price(session, accepted_price):
        return refuse(problem)

    amount = rules.RETAIL_PRICE - accepted_price
    try:
        discount = (create_discount(amount, session.discount_code) if amount
                    else {"discount_code": None, "discount_amount": 0})
    except Exception as error:
        # Details stay on the seller's side.
        log_private(session, {"event": "discount_error", "error": str(error)})
        return json.dumps({"decision": "error",
                           "message": "Could not create the Shopify discount."})

    session.status = "finalized"
    session.result = {"decision": "finalized", "agreed_price": accepted_price,
                      **discount}
    log_private(session, {"event": "finalized", **session.result})
    return json.dumps(session.result)


if __name__ == "__main__":
    mcp.run(transport="stdio")
