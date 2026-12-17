"""Run one purchase: request -> product -> negotiation -> checkout link.

  python run_negotiation.py                           two LLM agents, simulated discount
  python run_negotiation.py --buyer rules --seller rules    the original static flow
  python run_negotiation.py --live                    real discount and checkout

A person always completes the payment in Shopify's hosted checkout.
"""

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import buyer_llm
import shopify_checkout
from agent_llm import LLMConfigError, LLMUnavailable

HERE = Path(__file__).parent
DEFAULT_REQUEST = (
    "I'm furnishing a small guest room and want a solid wood daybed, ideally oak "
    "with a simple Scandinavian look. I'd like to keep it under $900."
)


def load_buyer_env():
    """The buyer side takes only these two values, not the Shopify admin secret."""
    values = dotenv_values(HERE / ".env")
    for name in ("SHOPIFY_SHOP", "ANTHROPIC_API_KEY"):
        if values.get(name):
            os.environ.setdefault(name, values[name])


def find_product(args):
    """Return (product, context for the negotiating agent, spending limit)."""
    if args.buyer == "rules":
        products = shopify_checkout.search("Nordic Solid Oak Daybed")
        return (products[0] if products else None), {}, args.max_price

    needs = buyer_llm.interpret(args.request)
    limit = buyer_llm.spending_limit(args.max_price, needs.stated_budget)
    print(f"\nBUYER understood: {needs.model_dump()}\nSpending limit: ${limit}")

    products = shopify_checkout.search(needs.search_query)
    if not products:
        return None, {}, limit
    choice = buyer_llm.choose_product(needs, products, limit)
    print(f"\nBUYER assessment: {choice.assessment}")
    product = next((p for p in products if p["product_id"] == choice.product_id), None)
    return product, {"requirements": needs.model_dump(),
                     "product": product, "assessment": choice.assessment,
                     "to_confirm": choice.to_confirm}, limit


async def negotiate(tool, args, product, context, limit):
    """Alternate buyer and seller moves. Returns (agreed_price, session_id, history)."""
    opened = await tool("open_negotiation", product_id=product["product_id"])
    if opened["decision"] != "opened":
        raise RuntimeError(opened["message"])
    if opened["list_price"] != product["list_price"]:
        raise RuntimeError(
            f"Seller's list price ${opened['list_price']} differs from Shopify's "
            f"${product['list_price']}. Update list_price in config/policies.json.")

    session_id, offers_left, history = opened["session_id"], opened["max_offers"], []
    while True:
        move, decided_by = buyer_llm.buyer_move(
            context, limit, opened["list_price"], history, offers_left, args.buyer)
        print(f"\nBUYER [{decided_by}] {move.action}"
              f"{f' ${move.offer}' if move.action == 'offer' else ''}: {move.message}"
              f"\n   private: {move.rationale}")
        if move.action == "walk_away":
            return None, session_id, history
        if move.action == "accept":
            return history[-1]["seller_price"], session_id, history

        reply = await tool("submit_offer", session_id=session_id,
                           offer=move.offer, message=move.message)
        if reply["decision"] == "refused":
            raise RuntimeError(f"Seller refused the offer: {reply['message']}")
        price = reply["seller_price"]
        print(f"\nSELLER {reply['decision']}{f' ${price}' if price else ''}: "
              f"{reply['message']}")
        history.append({"buyer_offer": move.offer, "buyer_message": move.message,
                        "seller_action": reply["decision"], "seller_price": price,
                        "seller_message": reply["message"]})
        if reply["decision"] == "accept":
            return price, session_id, history
        if reply["decision"] == "reject":
            return None, session_id, history
        offers_left = reply["offers_left"]


async def run(args):
    product, context, limit = find_product(args)
    if not product:
        print("\nNo suitable product found.")
        return
    print(f"\nPRODUCT: {product['title']} (${product['list_price']:.0f})")

    server = StdioServerParameters(
        command=sys.executable, args=["-m", "channels.mcp_server"], cwd=str(HERE),
        env={**os.environ, "SELLER_MODE": args.seller, "LIVE": "1" if args.live else "0"},
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()

            async def tool(name, **arguments):
                result = await client.call_tool(name, arguments=arguments)
                if result.isError:
                    raise RuntimeError(f"{name} failed: {result.content[0].text}")
                return json.loads(result.content[0].text)

            price, session_id, history = await negotiate(
                tool, args, product, context, limit)
            deal = None
            if price is not None:
                if price > limit:  # independent of anything the LLM decided
                    raise RuntimeError("Agreed price is above the spending limit.")
                deal = await tool("finalize_deal", session_id=session_id,
                                  accepted_price=price)
                if deal["decision"] != "finalized":
                    raise RuntimeError(f"Finalize failed: {deal['message']}")

    record = {"buyer": args.buyer, "seller": args.seller, "live": args.live,
              "request": args.request, "limit": limit, "session_id": session_id,
              "agreed_price": price,
              "to_confirm": context.get("to_confirm", []), "offers": len(history), "history": history,
              "deal": deal}
    out = HERE / "runs" / f"{datetime.now():%Y%m%d-%H%M%S}-{session_id[:8]}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(record, indent=2))

    if not deal:
        print("\nNO DEAL")
    else:
        print(f"\nDEAL at ${price}, code {deal['discount_code']} "
              f"(${deal['discount_amount']} off)")
        if context.get("to_confirm"):
            print("\nCHECK BEFORE PAYING:")
            for item in context["to_confirm"]:
                print(f"  - {item}")
        if args.live:
            url = shopify_checkout.checkout_with_discount(
                product["variant_id"], deal["discount_code"], deal["discount_amount"])
            print(f"\nComplete the test payment here:\n{url}")
    print(f"\nSaved to {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--request", default=DEFAULT_REQUEST)
    parser.add_argument("--max-price", type=int, default=900,
                        help="hard limit on the item price, before shipping and tax")
    parser.add_argument("--buyer", choices=["llm", "rules"], default="llm")
    parser.add_argument("--seller", choices=["llm", "rules"], default="llm")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    load_buyer_env()
    try:
        asyncio.run(run(args))
    except* (LLMConfigError, LLMUnavailable, RuntimeError) as group:
        error = group
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        sys.exit(f"\nStopped: {error}")


if __name__ == "__main__":
    main()
