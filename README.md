# ecomm-agent-negotiations

Two AI agents haggle over a purchase in a Shopify store: a **buyer** that shops for you and a **seller** that guards the store's margins. A good deal ends in a real discount code and a checkout link. A person always completes the payment.

```
request ──► buyer agent ──► Shopify catalog search ──► pick product
                 │
                 ▼   offers / counters (MCP)
           seller agent  ◄── hard price rules (seller_rules.py)
                 │
                 ▼
     discount code ──► Shopify checkout link ──► human pays
```

## How it stays safe

The LLMs propose moves; plain Python decides whether those moves are allowed.

- **Seller floor is secret.** `MINIMUM_PRICE` lives only in `seller_rules.py`. It never appears in a prompt, not even the seller's, and never goes to the buyer.
- **Moves are checked.** Each LLM move is validated (`check_seller_move`, `check_buyer_move`). Rejected moves are retried, then replaced by a safe fallback.
- **No price leaks.** `safe_message` blocks any chat message that mentions a price not already on the table.
- **Buyer spending limit.** The buyer's reading of your request can lower `--max-price`, never raise it, and the final price is checked against it again.
- **One discount per deal.** Retrying `finalize_deal` returns the same code.
- **Checkout is verified.** If Shopify applies a different discount than agreed, no checkout link is returned.

## Project layout

| File | What it does |
|---|---|
| `run_negotiation.py` | Entry point: request → product → negotiation → checkout link |
| `buyer_llm.py` | Buyer agent: reads the request, picks a product, makes offers |
| `negotiation_server.py` | Seller MCP server (`open_negotiation`, `submit_offer`, `finalize_deal`) |
| `seller_llm.py` | Seller agent's negotiating moves |
| `seller_rules.py` | Seller's deterministic rules: list, target and minimum price, offer limit |
| `agent_llm.py` | Shared Claude calls, move validation, message filtering |
| `shopify_checkout.py` | Shopify UCP calls: catalog search, cart, checkout |
| `seller_mcp.py` | Shopify Admin API discount creation (plus an older single-tool server) |
| `seller_agent.py` | Original static seller policy, kept for reference |
| `evaluation/` | Compares Claude, OpenAI and Gemini models as negotiators |
| `test_negotiation.py`, `test_evaluation.py` | Offline tests, no network or keys needed |
| `test_shopify.py`, `test_ucp.py`, `test_buyer_*.py`, `test_mcp.py`, `apply_discount.py`, `update_checkout.py` | Manual scripts that call a real Shopify store |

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

Even simulated runs search the Shopify catalog, so `SHOPIFY_SHOP` is always needed. Each run is saved to `runs/<timestamp>.json`. The seller's private reasoning goes to `runs/seller_private.jsonl`.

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
python -m unittest test_negotiation test_evaluation -v
```

These replace the LLMs with scripted, hostile ones to check the guardrails. They need no network access and no keys.

## Current limits

- Negotiation is wired to a single product (a Nordic oak daybed at $1,000). Prices live in `seller_rules.py`, and `RETAIL_PRICE` must match Shopify's price.
- The checkout uses a demo buyer email and address (`shopify_checkout.py`).
- Seller sessions live in memory, so they disappear when the server stops.
