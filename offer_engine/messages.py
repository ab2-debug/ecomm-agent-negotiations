"""Seller message templates. Used as-is in rules mode and as the safe fallback
whenever an LLM message is rejected. A merchant can approve these once."""

TEMPLATES = {
    "accept": "We accept your offer.",
    "counter": "Thank you for your offer. Our counteroffer is ${price}.",
    "reject": "Thank you for your interest, but we can't reach a deal.",
}


def default_message(action, price=None):
    return TEMPLATES[action].format(price=price)
