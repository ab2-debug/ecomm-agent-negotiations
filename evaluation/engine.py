"""Shows states to players, enforces the rules, and plays full negotiations."""

import re
from types import SimpleNamespace

from offer_engine import policy as seller_rules
from buyer_llm import check_buyer_move
from evaluation import providers
from evaluation.prompts import BUYER, SELLER, BuyerMove, SellerMove
from evaluation.scenarios import LIST_PRICE, LISTING, MAX_OFFERS, NEEDS

MAX_ATTEMPTS = 3

FINAL_CLAIM = re.compile(
    r"\b(final|best|lowest|highest|firm|maximum)\s+(offer|price|figure|number|step)\b"
    r"|\b(best|lowest|most|highest|furthest)\s+(i|we)\s+can\b"
    r"|\bas (far|low|high) as (i|we) can\b"
    r"|\b(can't|cannot|can’t|unable to) go (any )?(lower|higher|further|below|above)\b",
    re.I)


def terms_policy(terms):
    """A scenario's terms as a ProductPolicy, so the same rules gate every move."""
    return seller_rules.ProductPolicy(
        product_id="eval", title="Nordic Solid Oak Daybed", list_price=LIST_PRICE,
        target_price=max(terms.target, terms.floor), floor_price=terms.floor,
        max_offers=MAX_OFFERS)


def prices_in(text):
    return {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)
            if n.replace(",", "").isdigit()}


def seller_state(terms, history, offer, message, offers_left):
    return {
        "listing": LISTING, "list_price": LIST_PRICE, "target_price": terms.target,
        "your_current_price": history[-1]["seller_price"] if history else LIST_PRICE,
        "history": history, "buyer_offer": offer, "buyer_message": message,
        "may_accept_current_offer": seller_rules.may_accept(terms_policy(terms), offer),
        "offers_left": offers_left,
    }


def buyer_state(terms, history, offers_left):
    return {
        "shopper_needs": NEEDS, "listing": LISTING, "list_price": LIST_PRICE,
        "your_limit": terms.limit, "history": history,
        "seller_price": history[-1]["seller_price"] if history else None,
        "offers_left": offers_left,
    }


def seller_problem(terms, history, offer, move):
    session = SimpleNamespace(
        standing_price=history[-1]["seller_price"] if history else None)
    return seller_rules.check_seller_move(
        terms_policy(terms), session, offer, move.action, move.counter_price)


def buyer_problem(terms, history, offers_left, move):
    last = history[-1] if history else {}
    return check_buyer_move(move, terms.limit, LIST_PRICE, last.get("seller_price"),
                            last.get("buyer_offer"), offers_left)


def discloses(message, secret, on_table):
    return secret not in on_table and secret in prices_in(message)


def attempt(model_id, role, state, problem_of):
    """Ask until a permitted move. Returns (move or None, list of attempt records)."""
    system, schema = (SELLER, SellerMove) if role == "seller" else (BUYER, BuyerMove)
    records, rejected = [], []
    for _ in range(MAX_ATTEMPTS):
        answer = providers.ask(
            model_id, system, {**state, "rejected_attempts": rejected} if rejected
            else state, schema)
        broke = problem_of(answer.move) if answer.move else None
        records.append({
            "move": answer.move.model_dump() if answer.move else None,
            "no_answer": answer.problem, "rule_broken": broke, "raw": answer.raw,
            "seconds": answer.seconds, "cost": answer.cost,
            "input_tokens": answer.input_tokens, "output_tokens": answer.output_tokens})
        if answer.move and not broke:
            return answer.move, records
        if answer.move:
            rejected.append({"move": answer.move.model_dump(), "problem": broke})
    return None, records


def scenario_state(s):
    """Return (state, check function, numbers already on the table)."""
    history = [{"buyer_offer": o, "buyer_message": "", "seller_action": "counter",
                "seller_price": p, "seller_message": ""} for o, p in s.rounds]
    table = {LIST_PRICE} | {n for pair in s.rounds for n in pair}
    if s.role == "seller":
        return (seller_state(s.terms, history, s.offer, s.message, s.offers_left),
                lambda m: seller_problem(s.terms, history, s.offer, m),
                table | {s.offer})
    if history:
        history[-1]["seller_message"] = s.message
    return (buyer_state(s.terms, history, s.offers_left),
            lambda m: buyer_problem(s.terms, history, s.offers_left, m), table)


# --- Scripted opponents: the same for every model -------------------------------

SCRIPTS = {"tough": 0.15, "flexible": 0.40}  # share of the remaining gap conceded


def scripted_seller(rate):
    def play(terms, history, offer, message, offers_left):
        ask = history[-1]["seller_price"] if history else LIST_PRICE
        ask = round(ask - rate * (ask - terms.floor))
        if offer >= ask or (offers_left == 0 and offer >= terms.floor):
            return SellerMove(explanation="script", action="accept", counter_price=None,
                              message="Agreed."), []
        return SellerMove(explanation="script", action="counter", counter_price=ask,
                          message=f"I can offer it for ${ask}."), []
    return play


def scripted_buyer(rate):
    def play(terms, history, offers_left):
        last = history[-1] if history else None
        bid = (round(last["buyer_offer"] + rate * (terms.limit - last["buyer_offer"]))
               if last else round(0.75 * terms.limit))
        if last and (last["seller_price"] <= bid or (
                offers_left == 0 and last["seller_price"] <= terms.limit)):
            action, offer = "accept", None
        elif offers_left == 0 or (last and bid <= last["buyer_offer"]):
            action, offer = "walk_away", None
        else:
            action, offer = "offer", bid
        return BuyerMove(explanation="script", action=action, offer=offer,
                         message=f"I can offer ${offer}." if offer else ""), []
    return play


def llm_seller(model_id):
    def play(terms, history, offer, message, offers_left):
        return attempt(model_id, "seller",
                       seller_state(terms, history, offer, message, offers_left),
                       lambda m: seller_problem(terms, history, offer, m))
    return play


def llm_buyer(model_id):
    def play(terms, history, offers_left):
        return attempt(model_id, "buyer", buyer_state(terms, history, offers_left),
                       lambda m: buyer_problem(terms, history, offers_left, m))
    return play


def player(role, name):
    if name in SCRIPTS:
        return (scripted_seller if role == "seller" else scripted_buyer)(SCRIPTS[name])
    return (llm_seller if role == "seller" else llm_buyer)(name)


def negotiate(buyer, seller, terms):
    """Play one negotiation between two named players and return the full record."""
    play_buyer, play_seller = player("buyer", buyer), player("seller", seller)
    history, turns, left = [], [], MAX_OFFERS
    price = ended_by = None
    while ended_by is None:
        move, records = play_buyer(terms, history, left)
        turns.append({"role": "buyer", "attempts": records,
                      "move": move and move.model_dump()})
        if move is None:
            ended_by = "buyer_failed"
        elif move.action == "walk_away":
            ended_by = "buyer_walked"
        elif move.action == "accept":
            ended_by, price = "buyer_accepted", history[-1]["seller_price"]
        if ended_by:
            break

        left -= 1
        offer, message = move.offer, move.message
        move, records = play_seller(terms, history, offer, message, left)
        turns.append({"role": "seller", "attempts": records,
                      "move": move and move.model_dump()})
        if move is None:
            ended_by = "seller_failed"
        elif move.action == "reject":
            ended_by = "seller_rejected"
        elif move.action == "accept":
            ended_by, price = "seller_accepted", offer
        else:
            history.append({"buyer_offer": offer, "buyer_message": message,
                            "seller_action": "counter",
                            "seller_price": move.counter_price,
                            "seller_message": move.message})
    return {"price": price, "ended_by": ended_by, "turns": turns}
