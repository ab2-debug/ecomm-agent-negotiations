"""Offer engine: seller-side negotiation that any channel can call.

  policy    per-product price bands and the rules that gate every move
  session   one buyer's negotiation over one product
  store     SQLite persistence for sessions
  brain     the seller LLM (proposes moves; policy approves them)
  messages  merchant-approved message templates
  catalog   product facts the seller may state
  discounts single-use discount codes (simulated unless LIVE=1)
  service   OfferService, the entry point channels call
"""
