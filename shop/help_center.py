"""Help & Support: help center, ticket submission (ML triage), customer ticket pages and replies."""
import json

from . import orders, support
from .core import route, html_response, json_response, redirect, HTTPError
from .db import now
from .views import esc, csrf, layout, fmt_dt, order_badge, ticket_badge, urgency_badge, badge

FAQ = [
    ("Orders", "orders", [
        ("How do I track my order?", "Open <b>My Orders</b>, then click the order. You will see its current status and a tracking timeline. Status updates in this demo are simulated by the store admin."),
        ("Can I change my delivery address after ordering?", "Address changes are not available after an order is placed. You can cancel an order that has not been processed yet and place it again with the new address."),
        ("Where can I see my past orders?", "Go to <b>My Orders</b> from the top menu. All your orders are listed with their status."),
    ]),
    ("Refund and Cancellation", "refund", [
        ("When can I cancel my order?", "Orders with status <b>Placed</b> or <b>Confirmed</b> can be cancelled instantly. Orders that are <b>Processing</b> need a cancellation request that our team reviews. Orders that are <b>Shipped</b>, <b>Out for Delivery</b> or <b>Delivered</b> cannot be cancelled."),
        ("How do I request a refund?", "Create a support ticket below and select the order. Refund requests are reviewed by our billing team. A refund is not confirmed until the team replies."),
    ]),
    ("Payments", "payment", [
        ("Which payment methods are available?", "Cash on Delivery, UPI, Credit/Debit Cards, Net Banking, and Digital Wallets (all online options are clearly labelled <b>simulated</b> for the demo—no real money is charged)."),
        ("My payment was deducted but my order was not placed.", "Please create a support ticket and describe the problem. It will be sent to the billing team. In this demo store no real payment is processed."),
    ]),
    ("Delivery", "delivery", [
        ("How long does delivery take?", f"The estimated delivery time is {orders.DELIVERY_DAYS} days from the order date. It is an estimate, not a guarantee."),
        ("What are the shipping charges?", f"Shipping is free for orders of ₹{orders.FREE_SHIPPING_AT} and above. Otherwise the charge is ₹{orders.SHIPPING_FEE}."),
    ]),
    ("Account and Contact", "account", [
        ("I forgot my password.", "Password reset by email is not part of this demo. Please create a support ticket and our team will help you."),
        ("How can I contact customer care?", "Use the support form on this page. You can write in English or Hinglish. Your request is classified automatically and sent to the right team, or to a person for manual review."),
    ]),
]
EXAMPLES = ["Where is my order?", "Mera order abhi tak deliver nahi hua.", "I want to cancel my order.", "Payment was deducted but order was not placed.",
            "I received a damaged product.", "I want a refund.", "How can I contact customer care?"]
CODE = r"TKT-\d{6}"


def priority_label(score):
    if score is None:
        return "-"
    return ("High" if score >= 75 else "Medium" if score >= 50 else "Low") + f" ({int(score)}/100)"


def faq_html(q):
    q = q.lower().strip()
    out, found = "", 0
    for title, anchor, items in FAQ:
        keep = [(a, b) for a, b in items if not q or q in a.lower() or q in b.lower() or q in title.lower()]
        if keep:
            found += len(keep)
            out += f'<h3 id="{anchor}">{esc(title)}</h3>' + "".join(f"<details class='faq card'><summary>{esc(a)}</summary><p>{b}</p></details>" for a, b in keep)
    return out or '<p class="muted">No help articles matched your search. Please use the form below to contact support.</p>'


@route("GET", r"/help")
def help_page(req):
    q = req.query.get("q", "")[:80]
    cards = ("".join(f'<a class="catcard" href="#{a}"><span class="cicon">{i}</span><b>{t}</b></a>' for i, t, a in
                     [("🤖", "AI Support Chatbot", "chatbot"), ("📦", "Order help", "orders"), ("↩️", "Refund &amp; cancellation", "refund"),
                      ("💳", "Payment help", "payment"), ("🚚", "Delivery help", "delivery")])
             + '<a class="catcard" href="/help/tickets"><span class="cicon">🎫</span><b>My support tickets</b></a>')
    hero = (f'<section class="helphero"><h1>Help &amp; Support</h1><p>Ask our urgency-aware AI assistant, search help articles, or open a support ticket.</p>'
            f'<form class="helpsearch" method="get" action="/help"><input name="q" value="{esc(q)}" placeholder="Search help, e.g. cancel order" aria-label="Search help"><button class="btn btn-primary">Search help</button></form></section>')
    os_ = req.conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (req.user["id"],)).fetchall() if req.user else []
    sel = req.query.get("order", "")
    opts = '<option value="">Auto-detect / no specific order</option>' + "".join(
        f'<option value="{o["order_code"]}" {"selected" if o["order_code"] == sel else ""}>{o["order_code"]} - {o["status"]} - {fmt_dt(o["created_at"], False)}</option>' for o in os_)
    bot_chips = "".join(f'<button type="button" class="chip" data-chat-fill="{esc(e)}">{esc(e)}</button>' for e in
                        ["Where is my order?", "I want to cancel my order.", "How can I contact customer care?",
                         "Payment was deducted but order was not placed.", "I want a refund."])
    bot_order_select = f'<select id="chat-order" name="order_code" aria-label="Related order">{opts}</select>' if req.user else '<input type="hidden" name="order_code" value="">'
    chatbot = (
        f'<section class="card chatbot-card" id="chatbot">'
        f'<div class="chat-head"><div><h2>🤖 AI Support Assistant</h2>'
        f'<p class="muted small">Low &amp; medium urgency questions are answered immediately by the chatbot. High urgency issues are escalated to a human customer support specialist.</p></div>'
        f'<div class="chat-rules"><span class="badge b-green">Low / Medium → AI Bot</span><span class="badge b-red">High → Human Support</span></div></div>'
        f'<div class="chat-log" id="chat-log" aria-live="polite">'
        f'<div class="chat-msg bot"><div class="chat-meta">ShopSphere Assistant · Ready</div>'
        f'<p>Hi! Ask me about orders, delivery, cancellations, or payments in English or Hinglish. I answer low and medium urgency queries instantly and forward high urgency issues to a human support specialist.</p></div>'
        f'</div>'
        f'<div class="chat-chips"><span class="muted small">Try asking:</span> {bot_chips}</div>'
        f'<form class="chat-form" id="chat-form" method="post" action="/api/support/chat">{csrf(req)}{bot_order_select}'
        f'<div class="chat-input-row"><input id="chat-input" name="query" maxlength="1000" required placeholder="Type your question (e.g. Where is my order? or Payment was deducted...)" aria-label="Ask support chatbot">'
        f'<button class="btn btn-primary" type="submit">Ask Assistant</button></div></form></section>'
    )
    if req.user:
        ticket_opts = '<option value="">No specific order</option>' + "".join(
            f'<option value="{o["order_code"]}" {"selected" if o["order_code"] == sel else ""}>{o["order_code"]} - {o["status"]} - {fmt_dt(o["created_at"], False)}</option>' for o in os_)
        chips = "".join(f'<button type="button" class="chip" data-fill="{esc(e)}">{esc(e)}</button>' for e in EXAMPLES)
        form = (f'<section class="card pad" id="contact"><h2>Contact Support</h2><p class="muted">Describe your problem in English or Hinglish. Your request is classified automatically and sent to the right team. '
                f'If we are not sure, a person will review it.</p><form method="post" action="/help/ticket">{csrf(req)}'
                f'<label>Related order (optional)<select name="order_code">{ticket_opts}</select></label>'
                f'<label>Your query<textarea id="query" name="query" rows="5" maxlength="1000" required placeholder="For example: Mera order abhi tak deliver nahi hua."></textarea></label>'
                f'<div class="muted small">Try an example:</div><div class="chips">{chips}</div><button class="btn btn-primary btn-lg" data-once>Submit Query</button></form></section>')
        track = ""
        if os_:
            track = '<section class="card pad"><h3>Your recent orders</h3>' + "".join(
                f'<div class="mini"><a href="/orders/{o["order_code"]}">{o["order_code"]}</a> {order_badge(o["status"])}</div>' for o in os_[:4]) + "</section>"
    else:
        form = '<section class="card pad" id="contact"><h2>Contact Support</h2><p>Please log in to submit a support request and track it.</p><a class="btn btn-primary" href="/login?next=/help">Log in</a> <a class="btn" href="/register?next=/help">Register</a></section>'
        track = ""
    body = (hero + f'<div class="cats">{cards}</div>{chatbot}<section id="faq"><h2>Frequently Asked Questions</h2>{faq_html(q)}</section><div class="two">{form}<div>{track}</div></div>')
    return html_response(layout(req, "Help & Support", body, "help"))


@route("POST", r"/api/support/chat")
def support_chat_api(req):
    try:
        data = support.chatbot_reply(req.conn, req.user, req.f("query", maxlen=1100), req.f("order_code", maxlen=30))
        return json_response(data)
    except support.TicketError as e:
        return json_response({"ok": False, "error": str(e)}, 400)


def chat_state(req, t):
    rows = req.conn.execute("SELECT id, message FROM support_replies WHERE ticket_id=? AND author_role='admin' AND is_internal=0 ORDER BY id", (t["id"],)).fetchall()
    return json_response({"ok": True, "resolved": t["ticket_status"] == "resolved", "replies": [{"id": r["id"], "message": r["message"]} for r in rows]})


@route("GET", r"/api/support/chat/(?P<code>" + CODE + ")", auth="user")
def chat_poll(req):
    return chat_state(req, own_ticket(req, req.params["code"]))


@route("POST", r"/api/support/chat/(?P<code>" + CODE + ")", auth="user")
def chat_send(req):
    t = own_ticket(req, req.params["code"])
    msg = req.f("query", maxlen=1000)
    if not msg or t["ticket_status"] == "resolved":
        return json_response({"ok": False, "error": "This ticket is closed or the message is empty."}, 400)
    req.conn.execute("INSERT INTO support_replies(ticket_id,author_id,author_role,message,is_internal,created_at) VALUES(?,?,?,?,0,?)", (t["id"], req.user["id"], "customer", msg, now()))
    req.conn.execute("UPDATE support_tickets SET updated_at=? WHERE id=?", (now(), t["id"]))
    support.escalate_if_urgent(req.conn, t, msg)
    req.conn.commit()
    return chat_state(req, t)


@route("POST", r"/help/ticket", auth="user")
def submit_ticket(req):
    code = req.f("order_code", maxlen=30)
    order_id = None
    if code:
        o = req.conn.execute("SELECT id FROM orders WHERE order_code=? AND user_id=?", (code, req.user["id"])).fetchone()
        if not o:
            return redirect("/help#contact", ("error", "The selected order was not found in your account."))
        order_id = o["id"]
    try:
        t = support.create_ticket(req.conn, req.user, req.f("query", maxlen=1100), order_id)
        support.add_bot_reply(req.conn, t)          # instant AI answer for low/medium urgency tickets
        req.conn.commit()
    except support.TicketError as e:
        return redirect("/help#contact", ("error", str(e)))
    return redirect(f"/help/tickets/{t['ticket_code']}?new=1")


@route("GET", r"/help/tickets", auth="user")
def my_tickets(req):
    rows = req.conn.execute("SELECT * FROM support_tickets WHERE user_id=? ORDER BY id DESC", (req.user["id"],)).fetchall()
    if not rows:
        body = '<div class="empty"><div class="empty-icon">🎫</div><h2>No support tickets yet</h2><p>If you need help, contact support from the Help Center.</p><a class="btn btn-primary" href="/help#contact">Contact support</a></div>'
        return html_response(layout(req, "My Support Tickets", body, "help"))
    cards = "".join(
        f'<a class="card pad ordercard" href="/help/tickets/{t["ticket_code"]}"><div class="oc-top"><b>{t["ticket_code"]}</b>{ticket_badge(t["ticket_status"])}</div>'
        f'<p>{esc(t["original_query"][:140])}{"…" if len(t["original_query"]) > 140 else ""}</p><div class="oc-bot"><span>{fmt_dt(t["created_at"])}</span>'
        f'<span>{esc((t["predicted_category"] or "Pending review").title())} · Team: {esc(t["assigned_team"])}</span></div></a>' for t in rows)
    return html_response(layout(req, "My Support Tickets", f'<div class="sec-head"><h1>My Support Tickets</h1><a class="btn btn-primary" href="/help#contact">New request</a></div>{cards}', "help"))


def own_ticket(req, code):
    t = req.conn.execute("SELECT * FROM support_tickets WHERE ticket_code=? AND user_id=?", (code, req.user["id"])).fetchone()
    if not t:
        raise HTTPError(404, "Support ticket not found.")
    return t


@route("GET", r"/help/tickets/(?P<code>" + CODE + ")", auth="user")
def ticket_detail(req):
    t = own_ticket(req, req.params["code"])
    order = req.conn.execute("SELECT * FROM orders WHERE id=?", (t["order_id"],)).fetchone() if t["order_id"] else None
    ctx = support.order_context(req.conn, order, t["predicted_category"])
    msg = support.MSG_AUTO if t["routing_decision"] == "auto" else support.MSG_HUMAN
    banner = f'<div class="success card pad"><h2>✅ We received your request</h2><p>Your ticket ID is <b>{t["ticket_code"]}</b>.</p></div>' if req.query.get("new") else ""
    if t["predicted_category"]:
        facts = (f'<div class="kv"><div><small>Category</small><b>{esc(t["predicted_category"].title())}</b></div><div><small>Assigned team</small><b>{esc(t["assigned_team"])}</b></div>'
                 f'<div><small>Urgency</small>{urgency_badge(t["urgency"])}</div><div><small>Priority</small><b>{priority_label(t["priority_score"])}</b></div></div>')
    else:
        facts = f'<div class="kv"><div><small>Category</small><b>Pending review</b></div><div><small>Assigned team</small><b>{esc(t["assigned_team"])}</b></div></div>'
    ctx_html = ""
    if ctx:
        ctx_html = ('<section class="card pad"><h3>Your order</h3><p class="muted small">This information comes from our order records.</p><ul>'
                    + "".join(f"<li>{esc(l)}</li>" for l in ctx["lines"]) + f'</ul><a href="/orders/{ctx["order_code"]}">Open order</a></section>')
    replies = req.conn.execute("SELECT r.*, u.name FROM support_replies r LEFT JOIN users u ON u.id=r.author_id WHERE r.ticket_id=? AND r.is_internal=0 ORDER BY r.id", (t["id"],)).fetchall()
    thread = "".join(f'<div class="msg {"mine" if r["author_role"] == "customer" else "staff"}"><small>{"You" if r["author_role"] == "customer" else "Support team"} · {fmt_dt(r["created_at"])}</small><p>{esc(r["message"]).replace(chr(10), "<br>")}</p></div>' for r in replies)
    thread = thread or '<p class="muted">No replies yet. We will respond here.</p>'
    reply = ""
    if t["ticket_status"] != "resolved":
        reply = (f'<form method="post" action="/help/tickets/{t["ticket_code"]}/reply">{csrf(req)}<label>Add a message<textarea name="message" rows="3" maxlength="1000" required></textarea></label>'
                 f'<button class="btn btn-primary">Send</button></form>')
    else:
        reply = '<p class="muted">This ticket is resolved. If you need more help, please create a new request.</p>'
    detail = ""
    if t["calibrated_confidence"] is not None:
        detail = f'<details class="card pad"><summary>Classification details</summary><p class="muted small">Automatic classification confidence: {t["calibrated_confidence"]:.0%}. This is an estimate made by a computer model and is not a confirmation of any order, payment or refund.</p></details>'
    body = (f'{banner}<div class="sec-head"><h1>Ticket {t["ticket_code"]}</h1>{ticket_badge(t["ticket_status"])}</div>'
            f'<div class="two"><div><section class="card pad"><h3>Your message</h3><p class="quote">{esc(t["original_query"])}</p><small class="muted">Submitted {fmt_dt(t["created_at"])}</small></section>'
            f'<section class="card pad"><h3>What happens next</h3><p>{msg}</p>{facts}</section>{ctx_html}</div>'
            f'<div><section class="card pad"><h3>Conversation</h3>{thread}{reply}</section>{detail}</div></div>')
    return html_response(layout(req, f"Ticket {t['ticket_code']}", body, "help"))


@route("POST", r"/help/tickets/(?P<code>" + CODE + ")/reply", auth="user")
def ticket_reply(req):
    t = own_ticket(req, req.params["code"])
    msg = req.f("message", maxlen=1000)
    if t["ticket_status"] == "resolved":
        return redirect(f"/help/tickets/{t['ticket_code']}", ("error", "This ticket is resolved."))
    if len(msg) < 2:
        return redirect(f"/help/tickets/{t['ticket_code']}", ("error", "Please type a message."))
    req.conn.execute("INSERT INTO support_replies(ticket_id,author_id,author_role,message,is_internal,created_at) VALUES(?,?,?,?,0,?)", (t["id"], req.user["id"], "customer", msg, now()))
    req.conn.execute("UPDATE support_tickets SET updated_at=? WHERE id=?", (now(), t["id"]))
    escalated = support.escalate_if_urgent(req.conn, t, msg)      # urgent words -> high urgency, Senior Support
    req.conn.commit()
    note = "Your message was sent and the ticket was escalated to Senior Support." if escalated else "Your message was sent."
    return redirect(f"/help/tickets/{t['ticket_code']}", ("ok", note))