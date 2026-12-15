
# Seller Negotiation Agent
# Confidential pricing rules stay on the seller's backend.

RETAIL_PRICE = 1000
TARGET_PRICE = 890
MINIMUM_PRICE = 850


def negotiate(buyer_offer):
    print(f"\nBuyer offered: ${buyer_offer}")

    if buyer_offer >= RETAIL_PRICE:
        return {
            "decision": "accept",
            "message": "We accept your offer.",
            "agreed_price": RETAIL_PRICE
        }

    if buyer_offer >= TARGET_PRICE:
        return {
            "decision": "accept",
            "message": "We can accept your offer.",
            "agreed_price": buyer_offer
        }

    if buyer_offer >= MINIMUM_PRICE:
        return {
            "decision": "accept",
            "message": "We can accept your offer.",
            "agreed_price": buyer_offer
        }

    if buyer_offer < MINIMUM_PRICE:
        return {
            "decision": "counter",
            "message": "We appreciate your offer. Our counteroffer is $890.",
            "counter_price": TARGET_PRICE
        }


if __name__ == "__main__":
    result = negotiate(820)
    print("\nSeller response:")
    print(result)
