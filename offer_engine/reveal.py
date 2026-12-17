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
