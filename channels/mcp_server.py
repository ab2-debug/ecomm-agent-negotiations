"""Seller MCP server: a thin channel over OfferService.

  python -m channels.mcp_server        (run from the repo root)

Environment:
  SELLER_MODE  llm (default) or rules (the original static policy)
  LIVE         1 creates real Shopify discounts; otherwise codes are simulated
  OFFER_DB     SQLite file for sessions (default runs/offers.db)
"""

import json
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv(Path(__file__).parent.parent / ".env")

from offer_engine.service import OfferService  # noqa: E402  (after .env)

mcp = FastMCP("Seller Negotiation Agent", log_level="WARNING")
service = OfferService()


@mcp.tool()
def open_negotiation(product_id: str) -> str:
    """Start negotiating a product. Returns a session_id and the public terms."""
    return json.dumps(service.open(product_id))


@mcp.tool()
def submit_offer(session_id: str, offer: int, message: str = "") -> str:
    """Make an offer in whole dollars. The seller accepts, counters or rejects.

    A refused offer costs nothing and returns offers_left, seller_price and
    min_next_offer so you can correct it.
    """
    return json.dumps(service.submit(session_id, offer, message))


@mcp.tool()
def finalize_deal(session_id: str, accepted_price: int) -> str:
    """Finalize at the seller's accepted or countered price; issues the discount."""
    return json.dumps(service.finalize(session_id, accepted_price))


if __name__ == "__main__":
    mcp.run(transport="stdio")
