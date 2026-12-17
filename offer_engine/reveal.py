"""When to show the offer form, and how prominently.

Every visitor gets a quiet "Make an offer" link. A visitor who has stated a
budget close enough to the list price gets the prominent offer box.

The rule uses only the public list price and the public reveal_band, never the
target or the floor. If it used the floor, a bot could try filters at $900,
$880, $860... and find the floor by watching when the box appears.
"""

BOX, LINK = "box", "link"


def reveal_offer(policy, signal):
    """Return BOX or LINK for one product and the session's budget signal."""
    if signal is None or signal.budget is None:
        return LINK
    lowest = policy.list_price * (1 - policy.reveal_band)
    return BOX if lowest <= signal.budget < policy.list_price else LINK


def recoverable(policies, signal, shown_ids=()):
    """Negotiable products a price filter hid that are inside their reveal band.

    shown_ids are products already in the visitor's results. Returns policies
    sorted by list price, for an "Open to offers near your budget" line.
    """
    return sorted(
        (p for p in policies.values()
         if p.product_id not in shown_ids and reveal_offer(p, signal) == BOX),
        key=lambda p: p.list_price)
