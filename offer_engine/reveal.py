"""When to show the offer form, and how prominently.

Every visitor gets a quiet "Make an offer" link. A visitor who has stated a
budget close enough to the list price gets the prominent offer box.

The rule uses only the public list price and the public reveal_band, never the
target or the floor. If it used the floor, a bot could try filters at $900,
$880, $860... and find the floor by watching when the box appears.
"""

import hashlib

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


HOLDOUT, TREATMENT = "holdout", "treatment"


def in_holdout(visitor_id, pct=20):
    """Stable assignment: the same visitor is always in the same group."""
    if not 0 <= pct <= 100:
        raise ValueError("holdout pct must be between 0 and 100")
    bucket = int(hashlib.sha256(str(visitor_id).encode()).hexdigest()[:8], 16) % 100
    return bucket < pct


def reveal_for_visitor(policy, signal, visitor_id, holdout_pct=20):
    """The reveal decision with the experiment applied.

    Holdout visitors get the quiet link even when the box would show, so
    treatment vs. holdout measures what the box adds. Returns a dict that is
    also what gets logged.
    """
    would_be = reveal_offer(policy, signal)
    group = HOLDOUT if in_holdout(visitor_id, holdout_pct) else TREATMENT
    return {
        "product_id": policy.product_id,
        "decision": LINK if group == HOLDOUT else would_be,
        "would_be": would_be,
        "group": group,
        "signal_source": signal.source if signal else None,
        "budget": signal.budget if signal else None,
    }
