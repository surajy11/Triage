"""Support tickets: ML prediction + confidence-aware routing + real order context from the database.
IMPORTANT: the model only classifies the customer's text. It never checks payment, refund, delivery or cancellation.
Those facts come only from the orders database (see order_context)."""
import json
import random
import re

from . import ml_client, orders
from .db import now
from .config import ROOT
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.team_map import TEAM_MAP, DEFAULT_TEAM       # existing category -> team mapping
from src.priority import URGENT_WORDS
ESCALATE_WORDS = {"damaged", "broken", "defective", "human", "agent"}

HUMAN_QUEUE = "Human Review Queue"
SENIOR = "Senior Support"
TEAMS = sorted(set(TEAM_MAP.values()) | {DEFAULT_TEAM}) + [HUMAN_QUEUE, SENIOR]
TICKET_STATUSES = {"routed": "Routed to team", "pending_review": "Waiting for manual review", "in_progress": "In progress",
                   "escalated": "Escalated", "resolved": "Resolved"}
MIN_LEN, MAX_LEN = 5, 1000
MSG_AUTO = ("Your request has been classified and an instant answer is shown in the conversation. "
            "Our support team will follow up if you need more help.")
MSG_HUMAN = "Your request has been forwarded to our support team for manual review."
CONTEXT_CATEGORIES = {"ORDER", "DELIVERY", "SHIPPING", "CANCEL", "PAYMENT", "REFUND", "INVOICE"}


class TicketError(Exception):
    pass


def is_urgent(text: str) -> bool:
    """True if the text contains an urgent or escalation word (deducted, fraud, human, agent, ...)."""
    words = set(re.findall(r"[a-z]+", (text or "").lower()))
    return bool(words & (URGENT_WORDS | ESCALATE_WORDS))


# The model always picks one of its 11 categories, even for unrelated text, so check the topic first.
SHOP_WORDS = re.compile(r"\b(?:order|orders|ordered|ord\d+|cancel\w*|refund\w*|return\w*|replace\w*|exchange|pay|paid|payment\w*|"
    r"money|deduct\w*|charge\w*|fees?|price|cost|bill\w*|invoices?|deliver\w*|ship\w*|courier|parcel|package|track\w*|"
    r"arriv\w*|received?|delay\w*|late|address\w*|account|profile|password|log ?in|sign ?(?:in|up)|register\w*|"
    r"subscri\w*|newsletter|contact\w*|customer|support|care|service|agent|human|person|operator|representative|someone|"
    r"complain\w*|claim|feedback|review|products?|items?|purchase\w*|bought|buy\w*|stock|cart|checkout|coupon|discount|"
    r"offer|warranty|damag\w*|broken|defect\w*|wrong|fraud|hacked|otp|upi|card|wallet|bank|cod|"
    r"restitution|reimburs\w*|rebate\w*|reabte\w*|paym\w*|payent|reclamation|assistant|comment\w*|regist\w*|feed\w*|"
    r"pin|pwd|pass ?code|user|penalt\w*|terminat\w*|fines?|withdraw\w*|exit|accounts?|articles?|speak|talk|baat|details|"
    r"subscription|notification\w*|signup|signin|log\w*in|consumer|issues?|problems?|goods|sav\w*|compensation|status|"
    r"paisa|paise|paisay|wapas|vapas|saman|samaan|shikayat|khata|bhugtan|mangwaya|kharid\w*)\b", re.I)


def in_scope(text: str) -> bool:
    """True if the message is about shopping or customer support."""
    return bool(SHOP_WORDS.search(text or "")) or is_urgent(text)


def order_context(conn, order, category):
    """Facts from our own records about the linked order (never from the ML model)."""
    if not order:
        return None
    lines = [f"Order {order['order_code']} is currently '{order['status']}'.",
             f"Payment: {orders.PAYMENT_METHODS.get(order['payment_method'], order['payment_method'])} - {order['payment_status']}."]
    if order["status"] not in orders.FINAL and order["estimated_delivery"]:
        lines.append(f"Estimated delivery: {order['estimated_delivery']} (estimate only).")
    if category in ("ORDER", "CANCEL"):
        lines.append("Cancellation: " + orders.cancel_policy(order)["message"])
    if category in ("PAYMENT", "REFUND", "INVOICE"):
        lines.append("Payment and refund questions are checked by our billing team. No refund is confirmed until they review it.")
    return {"order_code": order["order_code"], "status": order["status"], "lines": lines}


def _new_code(conn) -> str:
    for _ in range(30):
        code = "TKT-" + str(random.randint(100000, 999999))
        if not conn.execute("SELECT 1 FROM support_tickets WHERE ticket_code=?", (code,)).fetchone():
            return code
    raise TicketError("Could not create a ticket ID. Please try again.")


def create_ticket(conn, user, text: str, order_id=None):
    """Validate, classify with the ML service, route by the existing threshold decision, and save the ticket."""
    text = (text or "").strip()
    if len(text) < MIN_LEN:
        raise TicketError(f"Please describe your problem in a few words (at least {MIN_LEN} characters).")
    if len(text) > MAX_LEN:
        raise TicketError(f"Please keep your message under {MAX_LEN} characters.")
    order = None
    if order_id:
        order = conn.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, user["id"]) ).fetchone()
        if not order:
            raise TicketError("The selected order was not found in your account.")

    res, ml_status = ml_client.predict(text)
    ts = now()
    if res:
        auto = res["route"] == "Auto-route"                                  # the existing threshold decision
        row = dict(cat=res["category"], team=res["team"], urg=res["urgency"], pri=int(res["priority_score"]),
                   conf=float(res["confidence"]), thr=float(res["threshold"]), top3=json.dumps(res.get("top3", [])))
    else:                                                                    # ML service down or answer invalid -> never auto-route
        auto = False
        row = dict(cat=None, team=None, urg=None, pri=None, conf=None, thr=None, top3="[]")
    assigned = row["team"] if auto else HUMAN_QUEUE
    status = "routed" if auto else "pending_review"
    code = _new_code(conn)
    tid = conn.execute(
        """INSERT INTO support_tickets(ticket_code,user_id,order_id,original_query,predicted_category,predicted_team,urgency,
           priority_score,model_priority_score,calibrated_confidence,applicable_threshold,top3,routing_decision,ml_status,
           assigned_team,ticket_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (code, user["id"], order["id"] if order else None, text, row["cat"], row["team"], row["urg"], row["pri"], row["pri"],
         row["conf"], row["thr"], row["top3"], "auto" if auto else "human_review", ml_status, assigned, status, ts, ts)).lastrowid
    return conn.execute("SELECT * FROM support_tickets WHERE id=?", (tid,)).fetchone()


def _bot_answer(conn, category: str, order) -> str:
    """Generate an immediate, factual reply for low/medium urgency queries."""
    cat = (category or "").upper()
    ctx = order_context(conn, order, cat) if order else None
    order_note = ("\n\nOrder info from our records:\n• " + "\n• ".join(ctx["lines"])) if ctx else ""

    if cat in ("ORDER", "DELIVERY", "SHIPPING"):
        base = (f"Standard delivery takes about {orders.DELIVERY_DAYS} days from order placement, "
                f"with free shipping on orders of ₹{orders.FREE_SHIPPING_AT} or above (otherwise ₹{orders.SHIPPING_FEE}). "
                "You can view live tracking timelines anytime under My Orders.")
        return base + order_note
    if cat == "CANCEL":
        if order:
            return orders.cancel_policy(order)["message"] + order_note
        return ("Orders in Placed or Confirmed status can be cancelled instantly from My Orders. "
                "Processing orders submit a cancellation request for review, while Shipped or Delivered orders cannot be cancelled.")
    if cat == "INVOICE":
        return ("You can view itemized pricing, discounts, shipping, and payment details directly on each order's detail page inside My Orders."
                + order_note)
    if cat == "ACCOUNT":
        return "You can update your profile details and saved delivery addresses anytime from My Account (/account)."
    if cat == "CONTACT":
        return ("I can answer low and medium urgency questions right here! For urgent payment/refund problems, "
                "just describe the issue and I will connect you directly with a human support specialist. "
                "You can also email support@shopsphere.example.")
    if cat == "FEEDBACK":
        return "Thank you for sharing your feedback with ShopSphere! Your comments help us improve our products and experience."
    return ("Thanks for reaching out! I've checked your query under our "
            f"{cat.title() if cat else 'Support'} help guide. You can manage orders in My Orders or browse FAQs below." + order_note)


def add_bot_reply(conn, ticket):
    """Post an instant AI answer inside a ticket created from the Contact Support form.
    Only for auto-routed, low/medium urgency tickets without urgent words. Returns True if a reply was added.
    The caller must commit."""
    if ticket["routing_decision"] != "auto":
        return False                                  # low confidence or ML down -> human review, no bot answer
    if str(ticket["urgency"] or "").lower() not in ("low", "medium") or is_urgent(ticket["original_query"]):
        return False                                  # high urgency -> a human answers
    order = (conn.execute("SELECT * FROM orders WHERE id=?", (ticket["order_id"],)).fetchone()
             if ticket["order_id"] else None)
    reply = _bot_answer(conn, ticket["predicted_category"], order)
    conn.execute(
        "INSERT INTO support_replies(ticket_id,author_id,author_role,message,is_internal,created_at) VALUES(?,?,?,?,0,?)",
        (ticket["id"], None, "admin", "🤖 AI Assistant: " + reply, now()))
    return True


def escalate_if_urgent(conn, ticket, message: str) -> bool:
    """If a customer's follow-up message contains an urgent word, raise the ticket to high urgency and
    send it to Senior Support. Returns True if escalated. The caller must commit."""
    if not is_urgent(message) or str(ticket["urgency"] or "").lower() == "high":
        return False
    conn.execute(
        "UPDATE support_tickets SET urgency='high', priority_score=MAX(COALESCE(priority_score,0),85), "
        "ticket_status='escalated', assigned_team=?, updated_at=? WHERE id=?",
        (SENIOR, now(), ticket["id"]))
    return True


def chatbot_reply(conn, user, text: str, order_code: str = "") -> dict:
    """Route low/medium urgency queries to the instant AI chatbot, and high urgency queries to human support."""
    text = (text or "").strip()
    if len(text) < MIN_LEN:
        raise TicketError(f"Please enter at least {MIN_LEN} characters so I can understand your question.")
    if len(text) > MAX_LEN:
        raise TicketError(f"Please keep your message under {MAX_LEN} characters.")

    if not in_scope(text):                           # e.g. "binary search code": no prediction, no ticket
        return {"ok": True, "handled_by": "bot", "urgency": "low", "category": None,
                "team": None, "confidence": None, "order_code": None,
                "reply": ("Sorry, I can only help with ShopSphere questions such as orders, delivery, payments, "
                          "refunds, cancellations and your account. Please ask about one of these.")}

    order = None
    if user:
        code = (order_code or "").strip()
        if not code:
            m = re.search(r"\bORD\d{6}-\d{4}\b", text.upper())
            if m:
                code = m.group(0)
        if code:
            order = conn.execute("SELECT * FROM orders WHERE order_code=? AND user_id=?", (code, user["id"])).fetchone()
            if not order and order_code:
                raise TicketError("The selected order was not found in your account.")

    res, ml_status = ml_client.predict(text)
    urg = str(res.get("urgency", "medium")).lower() if res else "high"
    cat = res["category"] if res else None
    if is_urgent(text):                              # rule on top of the model's category
        urg = "high"

    if res and urg in ("low", "medium"):
        if user and not order and (cat or "").upper() in ("ORDER", "DELIVERY", "SHIPPING", "CANCEL", "INVOICE"):
            order = conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone()
        return {
            "ok": True,
            "handled_by": "bot",
            "urgency": urg,
            "category": cat,
            "team": res["team"],
            "confidence": round(float(res["confidence"]), 2),
            "order_code": order["order_code"] if order else None,
            "reply": _bot_answer(conn, cat or "", order),
        }

    # High urgency (or ML service offline) -> escalate to a human customer support specialist
    if not user:
        return {
            "ok": True,
            "handled_by": "human",
            "needs_login": True,
            "urgency": "high",
            "category": cat,
            "reply": ("This looks like a high-urgency issue that needs a reply from a human customer support specialist. "
                      "Please log in so we can create a priority support ticket for you."),
        }

    ticket = create_ticket(conn, user, text, order["id"] if order else None)
    conn.commit()
    team_label = ticket["assigned_team"]
    cat_label = (ticket["predicted_category"] or "Urgent Support").title()
    reply = (f"This query was detected as High Urgency ({cat_label}). A human customer support person ({team_label}) "
             f"will review and reply to your ticket {ticket['ticket_code']} directly.")
    if order:
        reply += f" Linked order: {order['order_code']} ({order['status']})."
    return {
        "ok": True,
        "handled_by": "human",
        "needs_login": False,
        "urgency": "high",
        "category": ticket["predicted_category"],
        "team": team_label,
        "ticket_code": ticket["ticket_code"],
        "ticket_url": f"/help/tickets/{ticket['ticket_code']}",
        "reply": reply,
    }