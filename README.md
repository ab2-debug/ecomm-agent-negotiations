# ecomm-agent-negotiations

Two AI agents haggle over a purchase in a Shopify store: a **buyer** that shops for you and a **seller** that guards the store's margins. A good deal ends in a real discount code and a checkout link. A person always completes the payment.

```
request ──► buyer agent ──► Shopify catalog search ──► pick product
                 │
                 ▼   offers / counters (MCP)
           seller agent  ◄── per-product rules (offer_engine/policy.py)
                 │
                 ▼
     discount code ──► Shopify checkout link ──► human pays
```

## How it stays safe

The LLMs propose moves; plain Python decides whether those moves are allowed.

- **Seller floor is secret.** Each product's `floor_price` lives only in `config/policies.json` and `offer_engine/policy.py`. It never appears in a prompt, not even the seller's, and never goes to the buyer.
- **Moves are checked.** Each LLM move is validated (`check_seller_move`, `check_buyer_move`). Rejected moves are retried, then replaced by a safe fallback.
- **No price leaks.** `safe_message` blocks any chat message that mentions a price not already on the table.
- **Buyer spending limit.** The buyer's reading of your request can lower `--max-price`, never raise it, and the final price is checked against it again.
- **One discount per deal.** Retrying `finalize_deal` returns the same code, even after a server restart (sessions are stored in SQLite).
- **Checkout is verified.** If Shopify applies a different discount than agreed, no checkout link is returned.

## Project layout

| Path | What it does |
|---|---|
| `offer_engine/` | Seller core that any channel can call |
| `offer_engine/policy.py` | Per-product price bands and the rules that gate every move |
| `offer_engine/session.py`, `store.py` | Negotiation sessions, persisted in SQLite (`runs/offers.db`) |
| `offer_engine/brain.py` | Seller LLM: proposes moves, which `policy.py` approves |
| `offer_engine/messages.py` | Merchant-approved message templates (rules mode and fallback) |
| `offer_engine/catalog.py` | Product facts the seller may state (Shopify or mock) |
| `offer_engine/discounts.py` | Single-use discount codes (simulated unless `LIVE=1`) |
| `offer_engine/service.py` | `OfferService`: `open`, `submit`, `finalize` |
| `config/policies.json` | Products open to negotiation: list, target and floor price, offer limit |
| `offer_engine/reveal.py` | When to show the offer form: reveal band, recovering filtered-out products, 20% holdout |
| `web/signals.py` | Budget signals from a price filter, site search or price sort |
| `web/markup.py` | Product page `<head>` tags: offer link and structured data (list price only) |
| `channels/mcp_server.py` | Seller MCP server (`open_negotiation`, `submit_offer`, `finalize_deal`) |
| `run_negotiation.py` | Entry point: request → product → negotiation → checkout link |
| `buyer_llm.py` | Buyer agent: reads the request, picks a product, makes offers |
| `agent_llm.py` | Shared Claude calls, move validation, message filtering |
| `shopify_checkout.py` | Shopify UCP calls: catalog search, cart, checkout |
| `evaluation/` | Compares Claude, OpenAI and Gemini models as negotiators |
| `test_*.py` | Offline tests, no network or keys needed |
| `scripts/` | Manual scripts that call a real Shopify store |
| `mockstore/demo/index.html` | Step-by-step demo of a fake store before and after the offer form (open in a browser; no server needed) |

## When the offer form appears

Every product page shows a quiet one-line "Make an offer" link. A visitor who has told the store a budget (a price filter, or "under 900" in the search box) gets the full offer box, but only if that budget is within the product's public `reveal_band` below the list price (default 20%). The rule uses the list price only, never the target or floor, so a bot can't find the floor by probing filters. Signals change what's shown, never the price.

A stable 20% of visitors are a holdout group that only ever sees the quiet link. Every reveal is logged with its group, so treatment vs. holdout measures the real lift.

## Adding a product

Add an entry to `config/policies.json`:

```json
{"product_id": "gid://shopify/Product/123", "title": "Walnut Nightstand",
 "list_price": 240, "target_price": 215, "floor_price": 199,
 "max_offers": 4, "code_prefix": "NIGHTSTAND", "reveal_band": 0.2,
 "listing": {"title": "Walnut Nightstand", "description": "..."}}
```

`product_id` can also be `env:VAR|default` to read it from the environment. The daybed uses `env:SHOPIFY_PRODUCT_ID|mock-oak-daybed`. Policies must satisfy floor ≤ target ≤ list price.

## Setup

Requires Python 3.11+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` in the repo root (it's git-ignored):

```bash
ANTHROPIC_API_KEY=...        # buyer and seller agents
SHOPIFY_SHOP=your-store      # the part before .myshopify.com
SHOPIFY_PRODUCT_ID=gid://shopify/Product/...   # the one product open to negotiation

# Only for --live (real discount codes):
SHOPIFY_CLIENT_ID=...
SHOPIFY_CLIENT_SECRET=...    # app needs the write_discounts scope
SHOPIFY_API_VERSION=2026-10  # optional

# Optional model overrides (default: claude-opus-5-5)
BUYER_MODEL=...
SELLER_MODEL=...

# Only for the evaluation:
OPENAI_API_KEY=...
GEMINI_API_KEY=...
```

## Run it

```bash
python run_negotiation.py                              # two LLM agents, simulated discount
python run_negotiation.py --buyer rules --seller rules # original scripted flow
python run_negotiation.py --request "..." --max-price 800
python run_negotiation.py --live                       # real discount + checkout link
```

`run_negotiation.py` searches the Shopify catalog, so `SHOPIFY_SHOP` is needed even for simulated runs. The seller server alone runs without Shopify: `SELLER_MODE=rules python -m channels.mcp_server`. Each run is saved to `runs/<timestamp>.json`. The seller's private reasoning goes to `runs/seller_private.jsonl`.

## Evaluate models

Runs entirely in simulation and never touches Shopify.

```bash
python -m evaluation.run --dry-run                     # count the work, spend nothing
python -m evaluation.run --models claude-sonnet-5-5 --repeats 1
python -m evaluation.run --models flagship --max-cost 5
```

Options: `--models` (IDs, or a tier `everyday` / `flagship`), `--parts decisions scripted headtohead`, `--repeats`, `--max-cost` (USD, default 2), `--workers`. Results go to `eval_results/<timestamp>/`. Model IDs and prices are in `evaluation/providers.py`. Check them before a new study.

## Tests

```bash
python -m unittest test_negotiation test_offer_engine test_evaluation test_signals test_reveal test_markup -v
```

These replace the LLMs with scripted, hostile ones to check the guardrails. They need no network access and no keys.

## Current limits

- The buyer flow in `run_negotiation.py` still searches for the daybed by name.
- The checkout uses a demo buyer email and address (`shopify_checkout.py`).
- List prices are set in `config/policies.json`, not read from Shopify, so they must be kept in sync.
