"""Admin dashboard: overview, products, categories, orders, AI support tickets, ML analytics, audit log."""
import csv
import json
import re
from datetime import datetime, timedelta, timezone

from . import ml_client, orders, support
from .config import REPORTS_DIR, ROOT, UPLOAD_DIR, MAX_UPLOAD_BYTES
from .core import route, html_response, redirect, HTTPError, json_response
from .db import now, audit
from . import security
from .views import (esc, inr, csrf, admin_layout, fmt_dt, order_badge, ticket_badge, urgency_badge, badge, hbar, donut, line_chart,
                    table, pager, qs, CHART_COLORS)

PAGE = 15


def _one(conn, sql, args=()):
    r = conn.execute(sql, args).fetchone()
    return r[0] if r and r[0] is not None else 0


# ---------------------------------------------------------------- data
def dashboard_stats(conn) -> dict:
    s = {"customers": _one(conn, "SELECT COUNT(*) FROM users WHERE role='customer'"), "products": _one(conn, "SELECT COUNT(*) FROM products"),
         "orders": _one(conn, "SELECT COUNT(*) FROM orders"), "pending_orders": _one(conn, "SELECT COUNT(*) FROM orders WHERE status IN ('Placed','Confirmed','Processing')"),
         "tickets": _one(conn, "SELECT COUNT(*) FROM support_tickets"), "auto_routed": _one(conn, "SELECT COUNT(*) FROM support_tickets WHERE routing_decision='auto'"),
         "human_review": _one(conn, "SELECT COUNT(*) FROM support_tickets WHERE routing_decision='human_review'"),
         "open_tickets": _one(conn, "SELECT COUNT(*) FROM support_tickets WHERE ticket_status<>'resolved'"),
         "avg_confidence": _one(conn, "SELECT AVG(calibrated_confidence) FROM support_tickets WHERE calibrated_confidence IS NOT NULL")}
    s["by_category"] = [tuple(r) for r in conn.execute("SELECT COALESCE(predicted_category,'Unclassified'), COUNT(*) FROM support_tickets GROUP BY 1 ORDER BY 2 DESC")]
    s["by_urgency"] = [tuple(r) for r in conn.execute("SELECT COALESCE(urgency,'unclassified'), COUNT(*) FROM support_tickets GROUP BY 1 ORDER BY 2 DESC")]
    s["order_status"] = [tuple(r) for r in conn.execute("SELECT status, COUNT(*) FROM orders GROUP BY 1 ORDER BY 2 DESC")]
    have = dict(conn.execute("SELECT date(created_at), COUNT(*) FROM support_tickets GROUP BY 1").fetchall())
    today = datetime.now(timezone.utc).date()
    s["daily"] = [((today - timedelta(days=i)).strftime("%d %b"), have.get((today - timedelta(days=i)).isoformat(), 0)) for i in range(13, -1, -1)]
    s["monthly"] = [tuple(r) for r in conn.execute("SELECT strftime('%Y-%m', created_at), COUNT(*) FROM support_tickets GROUP BY 1 ORDER BY 1 DESC LIMIT 12")][::-1]
    return s


def read_csv(name):
    p = REPORTS_DIR / name
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_json(path):
    try:
        return json.load(open(path))
    except Exception:
        return {}


def ml_data(conn) -> dict:
    """Offline results come ONLY from the saved evaluation files. Live data comes from tickets in this store."""
    train_dist = {}
    try:
        with open(ROOT / "data" / "processed" / "train.csv", newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                train_dist[row["category"]] = train_dist.get(row["category"], 0) + 1
    except Exception:
        pass
    hist = [0] * 10
    for (c,) in conn.execute("SELECT calibrated_confidence FROM support_tickets WHERE calibrated_confidence IS NOT NULL"):
        hist[min(9, int(c * 10))] += 1
    return {"results": read_csv("results.csv"), "threshold_sweep": read_csv("threshold_sweep.csv"), "model_comparison": read_csv("model_comparison.csv"),
            "hinglish_errors": read_csv("hinglish_errors.csv"), "thresholds": read_json(ROOT / "models" / "thresholds.json"),
            "temperature": read_json(ROOT / "models" / "temperature.json"), "training_distribution": train_dist,
            "live": {"confidence_histogram": hist, "by_category": [tuple(r) for r in conn.execute("SELECT predicted_category, COUNT(*) FROM support_tickets WHERE predicted_category IS NOT NULL GROUP BY 1 ORDER BY 2 DESC")],
                     "auto": _one(conn, "SELECT COUNT(*) FROM support_tickets WHERE routing_decision='auto'"), "human": _one(conn, "SELECT COUNT(*) FROM support_tickets WHERE routing_decision='human_review'")}}


# ---------------------------------------------------------------- dashboard
def stat(label, value, icon, hint=""):
    return f'<div class="stat card"><span class="sicon">{icon}</span><div><small>{label}</small><b>{value}</b>{f"<em>{hint}</em>" if hint else ""}</div></div>'


@route("GET", r"/admin", auth="admin")
def dashboard(req):
    s = dashboard_stats(req.conn)
    ratio = f'{s["auto_routed"] / s["tickets"]:.0%} auto' if s["tickets"] else ""
    cards = (stat("Customers", s["customers"], "👥") + stat("Products", s["products"], "🛒") + stat("Orders", s["orders"], "📦") + stat("Pending orders", s["pending_orders"], "⏳")
             + stat("Support tickets", s["tickets"], "🎫", f'{s["open_tickets"]} open') + stat("Auto-routed tickets", s["auto_routed"], "🤖", ratio)
             + stat("Need human review", s["human_review"], "🧑‍💼") + stat("Avg. calibrated confidence", f'{s["avg_confidence"]:.0%}' if s["tickets"] and s["avg_confidence"] else "-", "🎯"))
    body = (f'<div class="stats">{cards}</div><div class="charts">'
            f'<section class="card pad"><h3>Tickets by category</h3>{hbar(s["by_category"])}</section>'
            f'<section class="card pad"><h3>Tickets by urgency</h3>{donut(s["by_urgency"])}</section>'
            f'<section class="card pad"><h3>Automatic routing vs human escalation</h3>{donut([("Automatically routed", s["auto_routed"]), ("Human review", s["human_review"])])}</section>'
            f'<section class="card pad"><h3>Order status distribution</h3>{hbar(s["order_status"])}</section>'
            f'<section class="card pad wide"><h3>Daily tickets (last 14 days)</h3>{line_chart(s["daily"])}</section>'
            f'<section class="card pad wide"><h3>Monthly tickets</h3>{hbar(s["monthly"], "#5b7db1")}</section></div>'
            '<p class="muted small">Ticket charts show tickets submitted in this store. Model accuracy figures are on the ML analytics page and come from offline evaluation.</p>')
    return html_response(admin_layout(req, "Dashboard", body, "dash"))


# ---------------------------------------------------------------- ML analytics
def pct(x, d=2):
    try:
        return f"{float(x) * 100:.{d}f}%"
    except (TypeError, ValueError):
        return "-"


@route("GET", r"/admin/ml", auth="admin")
def ml_page(req):
    d = ml_data(req.conn)
    h = ml_client.health()
    res = {r["dataset"]: r for r in d["results"]}
    banner = ('<div class="notice">These are <b>offline evaluation results</b> from the saved test sets (3,611 English tickets and 154 Hinglish tickets). '
              'They are <b>not live production performance</b>.</div>')
    if not res:
        return html_response(admin_layout(req, "ML analytics", banner + '<p class="muted">No evaluation files found in reports/.</p>', "ml"))
    cards = ""
    for ds, label in (("english_test", "English test set"), ("hinglish_test", "Hinglish test set")):
        r = res.get(ds)
        if r:
            cards += (f'<section class="card pad"><h3>{label} <small class="muted">({int(float(r["n"])):,} tickets)</small></h3><div class="kv">'
                      f'<div><small>Accuracy</small><b>{pct(r["accuracy"])}</b></div><div><small>Macro F1</small><b>{pct(r["macro_f1"])}</b></div><div><small>ECE</small><b>{pct(r["ece"])}</b></div>'
                      f'<div><small>Automatic routing rate</small><b>{pct(r["automation_rate"])}</b></div><div><small>Error rate on auto-routed</small><b>{pct(r["error_rate_auto"])}</b></div>'
                      f'<div><small>Human escalation rate</small><b>{pct(r["escalation_rate"])}</b></div></div></section>')
    cmp_items = []
    for ds, label in (("english_test", "English"), ("hinglish_test", "Hinglish")):
        if ds in res:
            cmp_items += [(f"{label} accuracy", float(res[ds]["accuracy"]) * 100), (f"{label} macro F1", float(res[ds]["macro_f1"]) * 100)]
    sweep = d["threshold_sweep"]
    sweep_rows = [(esc(r["dataset"]), r["threshold"], pct(r["automation_rate"]), pct(r["error_rate_auto"]), pct(r["escalation_rate"])) for r in sweep]
    lines = ""
    for ds, label in (("english_test", "English"), ("hinglish_test", "Hinglish")):
        pts = [(r["threshold"], round(float(r["error_rate_auto"]) * 100, 2)) for r in sweep if r["dataset"] == ds]
        if pts:
            lines += f'<div><h4>{label}: error rate on auto-routed tickets (%) by threshold</h4>{line_chart(pts, "#c0562f" if ds == "hinglish_test" else "#2e7d6b")}</div>'
    cmp_rows = [(esc(r["model"]), esc(r["dataset"]), pct(r["accuracy"]), pct(r["macro_f1"]), pct(r["ece_uncalibrated"]), esc(r["train_seconds"]) + " s") for r in d["model_comparison"]]
    thr_rows = [(esc(k), v) for k, v in d["thresholds"].items()]
    tmp = d["temperature"]
    info = (f'<div class="kv"><div><small>Temperature T</small><b>{tmp.get("T", 0):.3f}</b></div><div><small>ECE English (before → after)</small><b>{pct(tmp.get("ece_before"))} → {pct(tmp.get("ece_after"))}</b></div>'
            f'<div><small>ECE Hinglish (before → after)</small><b>{pct(tmp.get("ece_hinglish_before"))} → {pct(tmp.get("ece_hinglish_after"))}</b></div>'
            f'<div><small>TF-IDF features</small><b>{h["n_features"]:,}</b></div><div><small>ML service</small><b>{"online" if h else "OFFLINE"}</b></div></div>' if h else
            f'<div class="kv"><div><small>Temperature T</small><b>{tmp.get("T", 0):.3f}</b></div><div><small>ML service</small><b>OFFLINE</b></div></div>')
    figs = "".join(f'<figure class="card pad"><img class="fig" src="/reports/fig/{n}" alt="{n}"><figcaption>{c}</figcaption></figure>' for n, c in
                   (("calibration.png", "Calibration curves and confidence histograms (offline)"), ("confusion_matrix.png", "English test confusion matrix (offline)")) if (REPORTS_DIR / "figures" / n).exists())
    err_rows = [(esc(r.get("instruction", "")), esc(r.get("category", "")), esc(r.get("predicted", "")), esc(r.get("confidence", "")), esc(r.get("routed", ""))) for r in d["hinglish_errors"]]
    live = d["live"]
    hist_items = [(f"{i / 10:.1f}-{(i + 1) / 10:.1f}", v) for i, v in enumerate(live["confidence_histogram"])]
    body = (banner + f'<div class="charts">{cards}</div>'
            f'<section class="card pad"><h3>English versus Hinglish (offline)</h3>{hbar(cmp_items, None, lambda v: f"{v:.2f}%")}</section>'
            f'<section class="card pad"><h3>Calibration and model details</h3>{info}</section>'
            f'<section class="card pad"><h3>Threshold trade-off analysis (offline)</h3><p class="muted small">The same confidence threshold applied to every category.</p><div class="charts">{lines}</div>'
            f'{table(["Dataset", "Threshold", "Automatic routing", "Error on auto-routed", "Human escalation"], sweep_rows)}</section>'
            f'<section class="card pad"><h3>Category-specific thresholds in use</h3>{table(["Category", "Confidence threshold"], thr_rows)}</section>'
            f'<section class="card pad"><h3>Model comparison (offline)</h3>{table(["Model", "Dataset", "Accuracy", "Macro F1", "ECE (uncalibrated)", "Training time"], cmp_rows)}</section>'
            f'<section class="card pad"><h3>Training data category distribution (offline)</h3>{hbar(sorted(d["training_distribution"].items(), key=lambda x: -x[1]))}</section>'
            f'<div class="charts">{figs}</div>'
            f'<section class="card pad"><h3>Hinglish test mistakes (offline)</h3><p class="muted small">Most are DELIVERY tickets predicted as ORDER, some with very high confidence.</p>{table(["Query", "True category", "Predicted", "Confidence", "Routing"], err_rows)}</section>'
            f'<section class="card pad"><h3>Live data from this store <small class="muted">(not an accuracy measure)</small></h3><div class="charts">'
            f'<div><h4>Predicted categories of submitted tickets</h4>{hbar(live["by_category"])}</div><div><h4>Confidence distribution</h4>{hbar(hist_items, "#5b7db1")}</div>'
            f'<div><h4>Automatic routing vs human escalation</h4>{donut([("Automatically routed", live["auto"]), ("Human review", live["human"])])}</div></div></section>'
            '<p class="muted small">Known limits: the training data is template generated, the Hinglish set is small, and urgency comes from a manually defined rule table.</p>')
    return html_response(admin_layout(req, "ML analytics", body, "ml"))


# ---------------------------------------------------------------- support tickets
def ticket_filters(req):
    q = req.query
    where, args = ["1=1"], []
    if q.get("category"):
        if q["category"] == "UNCLASSIFIED":
            where.append("t.predicted_category IS NULL")
        else:
            where.append("t.predicted_category=?")
            args.append(q["category"])
    if q.get("urgency"):
        where.append("t.urgency=?")
        args.append(q["urgency"])
    if q.get("team"):
        where.append("t.assigned_team=?")
        args.append(q["team"])
    if q.get("routing") in ("auto", "human_review"):
        where.append("t.routing_decision=?")
        args.append(q["routing"])
    if q.get("state") == "open":
        where.append("t.ticket_status<>'resolved'")
    elif q.get("state") == "closed":
        where.append("t.ticket_status='resolved'")
    if q.get("q"):
        where.append("(t.ticket_code LIKE ? OR t.original_query LIKE ?)")
        args += [f"%{q['q'][:80]}%"] * 2
    return " AND ".join(where), args


@route("GET", r"/admin/tickets", auth="admin")
def tickets(req):
    w, args = ticket_filters(req)
    page = max(1, req.qint("page", 1) or 1)
    total = _one(req.conn, f"SELECT COUNT(*) FROM support_tickets t WHERE {w}", args)
    pages = max(1, -(-total // PAGE))
    page = min(page, pages)
    rows = req.conn.execute(f"SELECT t.*, u.name uname FROM support_tickets t JOIN users u ON u.id=t.user_id WHERE {w} ORDER BY t.id DESC LIMIT ? OFFSET ?", (*args, PAGE, (page - 1) * PAGE)).fetchall()
    keep = {k: req.query.get(k, "") for k in ("category", "urgency", "team", "routing", "state", "q")}

    def sel(name, label, options):
        o = '<option value="">All</option>' + "".join(f'<option value="{esc(v)}" {"selected" if keep[name] == v else ""}>{esc(t)}</option>' for v, t in options)
        return f'<label>{label}<select name="{name}">{o}</select></label>'
    cats = [(c, c.title()) for c in ml_client.KNOWN] + [("UNCLASSIFIED", "Unclassified (ML unavailable)")]
    filt = (f'<form class="filterbar card pad" method="get" action="/admin/tickets">{sel("category", "Category", sorted(cats))}'
            f'{sel("urgency", "Urgency", [("high", "High"), ("medium", "Medium"), ("low", "Low")])}{sel("team", "Assigned team", [(t, t) for t in support.TEAMS])}'
            f'{sel("routing", "Routing", [("auto", "Automatically routed"), ("human_review", "Human review required")])}{sel("state", "State", [("open", "Open"), ("closed", "Closed")])}'
            f'<label>Search<input name="q" value="{esc(keep["q"])}" placeholder="Ticket ID or text"></label><button class="btn btn-primary">Filter</button><a class="btn" href="/admin/tickets">Reset</a></form>')
    trs = []
    for t in rows:
        conf = f'{t["calibrated_confidence"]:.1%}' if t["calibrated_confidence"] is not None else "-"
        thr = f'{t["applicable_threshold"]:.2f}' if t["applicable_threshold"] is not None else "-"
        route_b = badge("Auto-routed", "green") if t["routing_decision"] == "auto" else badge("Human review", "amber")
        trs.append((f'<a href="/admin/tickets/{t["ticket_code"]}"><b>{t["ticket_code"]}</b></a>', esc(t["uname"]), esc(t["original_query"][:70]) + ("…" if len(t["original_query"]) > 70 else ""),
                    esc(t["predicted_category"] or "-"), esc(t["predicted_team"] or "-"), urgency_badge(t["urgency"]), t["priority_score"] if t["priority_score"] is not None else "-",
                    conf, thr, route_b, esc(t["assigned_team"]), ticket_badge(t["ticket_status"]), fmt_dt(t["created_at"])))
    heads = ["Ticket", "Customer", "Query", "Category", "Suggested team", "Urgency", "Priority", "Confidence", "Threshold", "Routing", "Assigned to", "Status", "Created"]
    body = f'{filt}<p class="muted">{total} ticket{"s" if total != 1 else ""}</p>{table(heads, trs)}{pager("/admin/tickets", keep, page, pages)}'
    return html_response(admin_layout(req, "AI support tickets", body, "tickets"))


def get_ticket(req, code):
    t = req.conn.execute("SELECT t.*, u.name uname, u.email uemail FROM support_tickets t JOIN users u ON u.id=t.user_id WHERE t.ticket_code=?", (code,)).fetchone()
    if not t:
        raise HTTPError(404, "Ticket not found.")
    return t


@route("GET", r"/admin/urgent-alerts", auth="admin")
def admin_urgent_alerts(req):
    """High-urgency open tickets still waiting for a person to reply (polled by static/alerts.js)."""
    rows = req.conn.execute(
        "SELECT t.ticket_code, t.original_query, t.assigned_team, t.urgency, u.name, "
        "  (SELECT COALESCE(MAX(id),0) FROM support_replies WHERE ticket_id=t.id AND author_role='customer') AS last_customer, "
        "  (SELECT COALESCE(MAX(id),0) FROM support_replies WHERE ticket_id=t.id AND author_role='admin' "
        "     AND author_id IS NOT NULL AND is_internal=0) AS last_staff "
        "FROM support_tickets t JOIN users u ON u.id=t.user_id "
        "WHERE t.ticket_status!='resolved' ORDER BY t.id DESC").fetchall()
    waiting = [r for r in rows if (str(r["urgency"]).lower() == "high" or support.is_urgent(r["original_query"]))
               and (not r["last_staff"] or r["last_customer"] > r["last_staff"])]
    return json_response({"tickets": [
        {"code": r["ticket_code"], "customer": r["name"], "team": r["assigned_team"],
         "text": r["original_query"][:140], "key": f'{r["ticket_code"]}:{r["last_customer"]}'} for r in waiting]})


@route("GET", r"/admin/tickets/(?P<code>TKT-\d{6})", auth="admin")
def ticket_detail(req):
    t = get_ticket(req, req.params["code"])
    order = req.conn.execute("SELECT * FROM orders WHERE id=?", (t["order_id"],)).fetchone() if t["order_id"] else None
    ctx = support.order_context(req.conn, order, t["predicted_category"])
    top3 = json.loads(t["top3"] or "[]")
    pred = ""
    if t["predicted_category"]:
        pred = (f'<table class="spec"><tr><th>Predicted category</th><td>{esc(t["predicted_category"])}</td></tr><tr><th>Suggested team</th><td>{esc(t["predicted_team"])}</td></tr>'
                f'<tr><th>Urgency (rule table)</th><td>{urgency_badge(t["urgency"])}</td></tr><tr><th>Model priority score</th><td>{t["model_priority_score"]}</td></tr>'
                f'<tr><th>Current priority score</th><td>{t["priority_score"]}</td></tr><tr><th>Calibrated confidence</th><td>{t["calibrated_confidence"]:.2%}</td></tr>'
                f'<tr><th>Applicable threshold</th><td>{t["applicable_threshold"]:.2f}</td></tr>'
                f'<tr><th>Routing decision</th><td>{"Automatically routed (confidence at or above threshold)" if t["routing_decision"] == "auto" else "Human review (confidence below threshold)"}</td></tr>'
                f'<tr><th>Top 3 predictions</th><td>{", ".join(f"{esc(c)} {p:.0%}" for c, p in top3)}</td></tr></table>')
    else:
        pred = f'<p class="notice">No prediction is available for this ticket (ML service status: <b>{esc(t["ml_status"])}</b>). It was sent to the human review queue.</p>'
    ctx_html = ('<ul>' + "".join(f"<li>{esc(l)}</li>" for l in ctx["lines"]) + f'</ul><a href="/admin/orders/{ctx["order_code"]}">Open order</a>') if ctx else '<p class="muted">No order linked.</p>'
    thread = req.conn.execute("SELECT r.*, u.name FROM support_replies r LEFT JOIN users u ON u.id=r.author_id WHERE r.ticket_id=? ORDER BY r.id", (t["id"],)).fetchall()
    th = "".join(f'<div class="msg {"internal" if r["is_internal"] else "mine" if r["author_role"] == "customer" else "staff"}"><small>{"INTERNAL NOTE · " if r["is_internal"] else ""}{esc(r["name"] or "")} ({r["author_role"]}) · {fmt_dt(r["created_at"])}</small><p>{esc(r["message"])}</p></div>' for r in thread) or '<p class="muted">No messages yet.</p>'
    team_opts = "".join(f'<option {"selected" if x == t["assigned_team"] else ""}>{esc(x)}</option>' for x in support.TEAMS)
    acts = (f'<form method="post" action="/admin/tickets/{t["ticket_code"]}/action">{csrf(req)}<input type="hidden" name="action" value="reassign"><label>Reassign team<select name="team">{team_opts}</select></label><button class="btn">Reassign</button></form>'
            f'<form method="post" action="/admin/tickets/{t["ticket_code"]}/action">{csrf(req)}<input type="hidden" name="action" value="priority"><label>Priority score (0-100)<input type="number" name="priority" min="0" max="100" value="{t["priority_score"] if t["priority_score"] is not None else 50}"></label><button class="btn">Change priority</button></form>'
            f'<form method="post" action="/admin/tickets/{t["ticket_code"]}/action">{csrf(req)}<input type="hidden" name="action" value="note"><label>Internal note (not shown to customer)<textarea name="message" rows="2" maxlength="1000" required></textarea></label><button class="btn">Add note</button></form>'
            f'<form method="post" action="/admin/tickets/{t["ticket_code"]}/action">{csrf(req)}<input type="hidden" name="action" value="reply"><label>Reply to customer<textarea name="message" rows="3" maxlength="1000" required></textarea></label><button class="btn btn-primary">Send reply</button></form>'
            f'<div class="btnrow"><form method="post" action="/admin/tickets/{t["ticket_code"]}/action">{csrf(req)}<input type="hidden" name="action" value="escalate"><button class="btn btn-danger">Escalate</button></form>'
            f'<form method="post" action="/admin/tickets/{t["ticket_code"]}/action">{csrf(req)}<input type="hidden" name="action" value="resolve"><button class="btn btn-accent">Resolve ticket</button></form></div>')
    body = (f'<div class="sec-head"><div>{ticket_badge(t["ticket_status"])} {badge("Auto-routed", "green") if t["routing_decision"] == "auto" else badge("Human review", "amber")}</div><a class="btn" href="/admin/tickets">← All tickets</a></div>'
            f'<div class="two"><div><section class="card pad"><h3>Customer query</h3><p class="quote">{esc(t["original_query"])}</p><small class="muted">{esc(t["uname"])} ({esc(t["uemail"])}) · {fmt_dt(t["created_at"])}</small></section>'
            f'<section class="card pad"><h3>Model prediction</h3>{pred}<p class="muted small">The model only classifies the text. It does not verify payment, refund, delivery or cancellation.</p></section>'
            f'<section class="card pad"><h3>Order context (from the database)</h3>{ctx_html}</section></div>'
            f'<div><section class="card pad"><h3>Conversation</h3>{th}</section><section class="card pad"><h3>Actions</h3><p>Assigned to: <b>{esc(t["assigned_team"])}</b></p>{acts}</section></div></div>')
    return html_response(admin_layout(req, f"Ticket {t['ticket_code']}", body, "tickets"))


@route("POST", r"/admin/tickets/(?P<code>TKT-\d{6})/action", auth="admin")
def ticket_action(req):
    t = get_ticket(req, req.params["code"])
    conn, a, ts = req.conn, req.f("action"), now()
    back = f"/admin/tickets/{t['ticket_code']}"
    msg = req.f("message", maxlen=1000)
    if a == "reassign":
        team = req.f("team")
        if team not in support.TEAMS:
            return redirect(back, ("error", "Unknown team."))
        conn.execute("UPDATE support_tickets SET assigned_team=?, ticket_status=CASE WHEN ticket_status='pending_review' THEN 'routed' ELSE ticket_status END, updated_at=? WHERE id=?", (team, ts, t["id"]))
        audit(conn, req.user, "ticket_reassign", "ticket", t["ticket_code"], f"{t['assigned_team']} -> {team}")
    elif a == "priority":
        p = req.fint("priority")
        if p is None or not 0 <= p <= 100:
            return redirect(back, ("error", "Priority must be a number from 0 to 100."))
        conn.execute("UPDATE support_tickets SET priority_score=?, updated_at=? WHERE id=?", (p, ts, t["id"]))
        audit(conn, req.user, "ticket_priority", "ticket", t["ticket_code"], f"{t['priority_score']} -> {p}")
    elif a in ("note", "reply"):
        if len(msg) < 2:
            return redirect(back, ("error", "Please type a message."))
        conn.execute("INSERT INTO support_replies(ticket_id,author_id,author_role,message,is_internal,created_at) VALUES(?,?,?,?,?,?)", (t["id"], req.user["id"], "admin", msg, 1 if a == "note" else 0, ts))
        if a == "reply":
            conn.execute("UPDATE support_tickets SET ticket_status=CASE WHEN ticket_status IN ('routed','pending_review') THEN 'in_progress' ELSE ticket_status END, updated_at=? WHERE id=?", (ts, t["id"]))
        else:
            conn.execute("UPDATE support_tickets SET updated_at=? WHERE id=?", (ts, t["id"]))
        audit(conn, req.user, "ticket_" + a, "ticket", t["ticket_code"], msg[:120])
    elif a == "escalate":
        conn.execute("UPDATE support_tickets SET ticket_status='escalated', assigned_team=?, updated_at=? WHERE id=?", (support.SENIOR, ts, t["id"]))
        audit(conn, req.user, "ticket_escalate", "ticket", t["ticket_code"], "Escalated to Senior Support")
    elif a == "resolve":
        conn.execute("UPDATE support_tickets SET ticket_status='resolved', updated_at=? WHERE id=?", (ts, t["id"]))
        audit(conn, req.user, "ticket_resolve", "ticket", t["ticket_code"], "")
    else:
        return redirect(back, ("error", "Unknown action."))
    conn.commit()
    return redirect(back, ("ok", "Ticket updated."))


# ---------------------------------------------------------------- orders
@route("GET", r"/admin/orders", auth="admin")
def admin_orders(req):
    q, st = req.query.get("q", "").strip()[:40], req.query.get("status", "")
    where, args = ["1=1"], []
    if q:
        where.append("(o.order_code LIKE ? OR u.name LIKE ? OR u.email LIKE ?)")
        args += [f"%{q}%"] * 3
    if st in orders.STATUSES:
        where.append("o.status=?")
        args.append(st)
    if req.query.get("cancel") == "1":
        where.append("o.cancellation_requested=1")
    rows = req.conn.execute(f"SELECT o.*, u.name uname FROM orders o JOIN users u ON u.id=o.user_id WHERE {' AND '.join(where)} ORDER BY o.id DESC LIMIT 100", args).fetchall()
    opts = '<option value="">All statuses</option>' + "".join(f'<option {"selected" if s == st else ""}>{s}</option>' for s in orders.STATUSES)
    filt = (f'<form class="filterbar card pad" method="get"><label>Search<input name="q" value="{esc(q)}" placeholder="Order ID, name or email"></label><label>Status<select name="status">{opts}</select></label>'
            f'<label class="check"><input type="checkbox" name="cancel" value="1" {"checked" if req.query.get("cancel") == "1" else ""}> Cancellation requests only</label><button class="btn btn-primary">Filter</button></form>')
    trs = [(f'<a href="/admin/orders/{o["order_code"]}"><b>{o["order_code"]}</b></a>', esc(o["uname"]), fmt_dt(o["created_at"]), inr(o["total"]), esc(o["payment_method"]),
            order_badge(o["status"]) + (" " + badge("Cancel requested", "amber") if o["cancellation_requested"] else "")) for o in rows]
    return html_response(admin_layout(req, "Orders", filt + table(["Order", "Customer", "Date", "Total", "Payment", "Status"], trs), "orders"))


def get_order(req, code):
    o = req.conn.execute("SELECT o.*, u.name uname, u.email uemail FROM orders o JOIN users u ON u.id=o.user_id WHERE o.order_code=?", (code,)).fetchone()
    if not o:
        raise HTTPError(404, "Order not found.")
    return o


@route("GET", r"/admin/orders/(?P<code>[A-Z0-9\-]+)", auth="admin")
def admin_order_detail(req):
    o = get_order(req, req.params["code"])
    items = req.conn.execute("SELECT * FROM order_items WHERE order_id=?", (o["id"],)).fetchall()
    hist = req.conn.execute("SELECT * FROM order_status_history WHERE order_id=? ORDER BY id", (o["id"],)).fetchall()
    rows = "".join(f'<tr><td>{esc(i["name"])}</td><td>{inr(i["unit_price"])}</td><td>{i["quantity"]}</td><td>{inr(i["unit_price"] * i["quantity"])}</td></tr>' for i in items)
    h = "".join(f'<li><b>{esc(x["status"])}</b> · {fmt_dt(x["created_at"])}<br><small class="muted">{esc(x["note"])}</small></li>' for x in hist)
    final = o["status"] in orders.FINAL
    nxt = orders.next_status(o)
    status_form = "<p class='muted'>This order is final and its status cannot be changed.</p>" if final else (
        f'<form method="post" action="/admin/orders/{o["order_code"]}/status">{csrf(req)}<label>Update status<select name="status">'
        + "".join(f'<option {"selected" if s == o["status"] else ""}>{s}</option>' for s in orders.STATUSES) + '</select></label><button class="btn btn-primary">Update status</button></form>'
        + (f'<form method="post" action="/admin/orders/{o["order_code"]}/status">{csrf(req)}<input type="hidden" name="status" value="{nxt}"><button class="btn">Advance to “{nxt}” (demo)</button></form>' if nxt else ""))
    cancel = ""
    if o["cancellation_requested"]:
        cancel = (f'<section class="card pad"><h3>Cancellation request</h3><p>Reason given: {esc(o["cancellation_reason"] or "-")}</p><div class="btnrow">'
                  f'<form method="post" action="/admin/orders/{o["order_code"]}/cancel-review">{csrf(req)}<input type="hidden" name="decision" value="approve"><button class="btn btn-danger" data-confirm="Approve the cancellation? Stock will be restored.">Approve</button></form>'
                  f'<form method="post" action="/admin/orders/{o["order_code"]}/cancel-review">{csrf(req)}<input type="hidden" name="decision" value="decline"><button class="btn">Decline</button></form></div></section>')
    body = (f'<div class="sec-head"><div>{order_badge(o["status"])}</div><a class="btn" href="/admin/orders">← All orders</a></div><div class="two"><div>'
            f'<section class="card pad"><h3>Customer</h3><p><b>{esc(o["uname"])}</b> ({esc(o["uemail"])})<br>{esc(o["customer_name"])}, {esc(o["phone"])}<br>{esc(o["address_text"])}</p></section>'
            f'<section class="card pad"><h3>Items</h3><div class="tbl-wrap"><table class="tbl"><thead><tr><th>Product</th><th>Price</th><th>Qty</th><th>Total</th></tr></thead><tbody>{rows}</tbody></table></div>'
            f'<p>Subtotal {inr(o["subtotal"])} · Shipping {inr(o["shipping"])} · <b>Total {inr(o["total"])}</b></p><p>Payment: {esc(o["payment_method"])} - {esc(o["payment_status"])}</p></section></div>'
            f'<div>{cancel}<section class="card pad"><h3>Status</h3>{status_form}</section><section class="card pad"><h3>History</h3><ul class="hist">{h}</ul></section></div></div>')
    return html_response(admin_layout(req, f"Order {o['order_code']}", body, "orders"))


@route("POST", r"/admin/orders/(?P<code>[A-Z0-9\-]+)/status", auth="admin")
def admin_order_status(req):
    o = get_order(req, req.params["code"])
    back = f"/admin/orders/{o['order_code']}"
    try:
        orders.admin_set_status(req.conn, o, req.f("status"))
        audit(req.conn, req.user, "order_status", "order", o["order_code"], f"{o['status']} -> {req.f('status')}")
        req.conn.commit()
    except orders.OrderError as e:
        req.conn.rollback()
        return redirect(back, ("error", str(e)))
    return redirect(back, ("ok", "Order status updated."))


@route("POST", r"/admin/orders/(?P<code>[A-Z0-9\-]+)/cancel-review", auth="admin")
def admin_cancel_review(req):
    o = get_order(req, req.params["code"])
    back = f"/admin/orders/{o['order_code']}"
    approve = req.f("decision") == "approve"
    try:
        orders.review_cancellation(req.conn, o, approve)
        audit(req.conn, req.user, "cancel_approved" if approve else "cancel_declined", "order", o["order_code"], "")
        req.conn.commit()
    except orders.OrderError as e:
        req.conn.rollback()
        return redirect(back, ("error", str(e)))
    return redirect(back, ("ok", "Cancellation approved." if approve else "Cancellation request declined."))


# ---------------------------------------------------------------- products
def save_image(req):
    """Validate and store an uploaded product image. Returns file name or None."""
    if "image" not in req.files:
        return None
    fn, data = req.files["image"]
    if not fn or not data:
        return None
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("The image is larger than 2 MB.")
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        ext = "png"
    elif data[:3] == b"\xff\xd8\xff":
        ext = "jpg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ext = "webp"
    else:
        raise ValueError("Only PNG, JPG or WEBP images are allowed.")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{security.new_token(10)}.{ext}"
    (UPLOAD_DIR / name).write_bytes(data)
    return name


def drop_image(name):
    if name and re.fullmatch(r"[a-f0-9]{20}\.(png|jpg|webp)", name):
        try:
            (UPLOAD_DIR / name).unlink()
        except OSError:
            pass


@route("GET", r"/admin/products", auth="admin")
def admin_products(req):
    q = req.query.get("q", "").strip()[:60]
    rows = req.conn.execute("SELECT p.*, c.name cname FROM products p LEFT JOIN categories c ON c.id=p.category_id WHERE p.name LIKE ? ORDER BY p.id DESC", (f"%{q}%",)).fetchall()
    trs = [(p["id"], f'<a href="/admin/products/{p["id"]}/edit"><b>{esc(p["name"])}</b></a>', esc(p["cname"] or "-"), inr(p["price"]), f'{p["discount_pct"]}%',
            badge(p["stock"], "red" if p["stock"] == 0 else "amber" if p["stock"] <= 5 else "green"), p["sold_count"], f'<a class="btn btn-sm" href="/admin/products/{p["id"]}/edit">Edit</a>') for p in rows]
    head = (f'<div class="sec-head"><form class="filterbar" method="get"><input name="q" value="{esc(q)}" placeholder="Search products"><button class="btn">Search</button></form>'
            f'<a class="btn btn-primary" href="/admin/products/new">+ Add product</a></div>')
    return html_response(admin_layout(req, "Products", head + table(["ID", "Name", "Category", "Price", "Discount", "Stock", "Sold", ""], trs), "products"))


def product_form(req, p=None, err_vals=None):
    v = err_vals or (dict(p) if p else {"name": "", "category_id": None, "description": "", "price": "", "discount_pct": 0, "stock": 0, "featured": 0, "specs": "{}"})
    cats = req.conn.execute("SELECT * FROM categories ORDER BY name").fetchall()
    opts = "".join(f'<option value="{c["id"]}" {"selected" if str(v.get("category_id")) == str(c["id"]) else ""}>{esc(c["name"])}</option>' for c in cats)
    specs = v["specs"] if isinstance(v.get("specs"), str) and not v["specs"].startswith("{") else "\n".join(f"{k}: {x}" for k, x in json.loads(v.get("specs") or "{}").items())
    img = f'<p>Current image:</p>{"<img class=thumb src=/uploads/" + esc(p["image"]) + ">" if p and p["image"] else "<small class=muted>Generated illustration is used.</small>"}' if p else ""
    pid = f'<input type="hidden" name="id" value="{p["id"]}">' if p else ""
    return (f'<form class="card pad formpage" method="post" action="/admin/products/save" enctype="multipart/form-data">{csrf(req)}{pid}'
            f'<div class="formgrid"><label class="wide">Product name<input name="name" required maxlength="120" value="{esc(v["name"])}"></label>'
            f'<label>Category<select name="category_id" required>{opts}</select></label><label>Price (₹)<input type="number" name="price" min="0" max="1000000" required value="{esc(str(v["price"]))}"></label>'
            f'<label>Discount (%)<input type="number" name="discount_pct" min="0" max="90" required value="{esc(str(v["discount_pct"]))}"></label>'
            f'<label>Stock<input type="number" name="stock" min="0" max="100000" required value="{esc(str(v["stock"]))}"></label>'
            f'<label class="wide">Description<textarea name="description" rows="3" maxlength="2000">{esc(v["description"])}</textarea></label>'
            f'<label class="wide">Specifications (one per line, “Name: value”)<textarea name="specs" rows="4">{esc(specs)}</textarea></label>'
            f'<label>Product image (PNG, JPG or WEBP, max 2 MB)<input type="file" name="image" accept="image/png,image/jpeg,image/webp"></label>'
            f'<label class="check"><input type="checkbox" name="featured" value="1" {"checked" if v.get("featured") else ""}> Show in Featured Products</label>'
            f'{"<label class=check><input type=checkbox name=remove_image value=1> Remove current image</label>" if p and p["image"] else ""}</div>{img}'
            f'<button class="btn btn-primary">Save product</button> <a class="btn" href="/admin/products">Cancel</a></form>')


@route("GET", r"/admin/products/new", auth="admin")
def product_new(req):
    return html_response(admin_layout(req, "Add product", product_form(req), "products"))


@route("GET", r"/admin/products/(?P<id>\d+)/edit", auth="admin")
def product_edit(req):
    p = req.conn.execute("SELECT * FROM products WHERE id=?", (int(req.params["id"]),)).fetchone()
    if not p:
        raise HTTPError(404, "Product not found.")
    body = product_form(req, p) + (f'<form method="post" action="/admin/products/{p["id"]}/delete" data-confirm="Delete this product permanently?">{csrf(req)}<button class="btn btn-danger">Delete product</button></form>')
    return html_response(admin_layout(req, "Edit product", body, "products"))


@route("POST", r"/admin/products/save", auth="admin")
def product_save(req):
    conn, pid = req.conn, req.fint("id")
    old = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone() if pid else None
    if pid and not old:
        raise HTTPError(404, "Product not found.")
    name, desc = req.f("name", maxlen=120), req.f("description", maxlen=2000)
    cat, price, disc, stock = req.fint("category_id"), req.fint("price"), req.fint("discount_pct"), req.fint("stock")
    back = f"/admin/products/{pid}/edit" if pid else "/admin/products/new"
    if len(name) < 2:
        return redirect(back, ("error", "Product name is too short."))
    if not conn.execute("SELECT 1 FROM categories WHERE id=?", (cat,)).fetchone():
        return redirect(back, ("error", "Please choose a valid category."))
    if price is None or not 0 <= price <= 1000000 or disc is None or not 0 <= disc <= 90 or stock is None or not 0 <= stock <= 100000:
        return redirect(back, ("error", "Price, discount (0-90) and stock must be valid numbers."))
    specs = {}
    for line in req.f("specs", maxlen=2000).splitlines()[:12]:
        if ":" in line:
            k, val = line.split(":", 1)
            if k.strip() and val.strip():
                specs[k.strip()[:40]] = val.strip()[:100]
    try:
        image = save_image(req)
    except ValueError as e:
        return redirect(back, ("error", str(e)))
    featured = 1 if req.f("featured") else 0
    if old:
        keep_image = old["image"]
        if image or req.f("remove_image"):
            drop_image(old["image"])
            keep_image = image
        conn.execute("UPDATE products SET name=?,category_id=?,description=?,price=?,discount_pct=?,stock=?,featured=?,specs=?,image=? WHERE id=?",
                     (name, cat, desc, price, disc, stock, featured, json.dumps(specs), keep_image, pid))
        audit(conn, req.user, "product_update", "product", pid, f"{name}; price {old['price']}->{price}; stock {old['stock']}->{stock}")
    else:
        pid = conn.execute("INSERT INTO products(name,category_id,description,price,discount_pct,stock,featured,specs,image,rating,review_count,sold_count,created_at) VALUES(?,?,?,?,?,?,?,?,?,0,0,0,?)",
                           (name, cat, desc, price, disc, stock, featured, json.dumps(specs), image, now())).lastrowid
        audit(conn, req.user, "product_create", "product", pid, name)
    conn.commit()
    return redirect("/admin/products", ("ok", "Product saved."))


@route("POST", r"/admin/products/(?P<id>\d+)/delete", auth="admin")
def product_delete(req):
    p = req.conn.execute("SELECT * FROM products WHERE id=?", (int(req.params["id"]),)).fetchone()
    if not p:
        raise HTTPError(404, "Product not found.")
    req.conn.execute("DELETE FROM products WHERE id=?", (p["id"],))
    drop_image(p["image"])
    audit(req.conn, req.user, "product_delete", "product", p["id"], p["name"])
    req.conn.commit()
    return redirect("/admin/products", ("ok", "Product deleted."))


# ---------------------------------------------------------------- categories & audit
@route("GET", r"/admin/categories", auth="admin")
def admin_categories(req):
    rows = req.conn.execute("SELECT c.*, (SELECT COUNT(*) FROM products WHERE category_id=c.id) n FROM categories c ORDER BY c.id").fetchall()
    trs = [(esc(c["icon"]), esc(c["name"]), esc(c["slug"]), c["n"], f'<form method="post" action="/admin/categories/delete" data-confirm="Delete this category?" class="inline">{csrf(req)}<input type="hidden" name="id" value="{c["id"]}"><button class="btn btn-sm btn-danger">Delete</button></form>') for c in rows]
    add = (f'<form class="filterbar card pad" method="post" action="/admin/categories/add">{csrf(req)}<label>Name<input name="name" required maxlength="40"></label>'
           f'<label>Icon (emoji)<input name="icon" maxlength="4" value="🛍️"></label><button class="btn btn-primary">Add category</button></form>')
    return html_response(admin_layout(req, "Categories", add + table(["Icon", "Name", "Slug", "Products", ""], trs), "cats"))


@route("POST", r"/admin/categories/add", auth="admin")
def category_add(req):
    name, icon = req.f("name", maxlen=40), req.f("icon", maxlen=4) or "🛍️"
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if len(name) < 2 or not slug:
        return redirect("/admin/categories", ("error", "Please enter a category name."))
    if req.conn.execute("SELECT 1 FROM categories WHERE name=? OR slug=?", (name, slug)).fetchone():
        return redirect("/admin/categories", ("error", "That category already exists."))
    req.conn.execute("INSERT INTO categories(name,slug,icon) VALUES(?,?,?)", (name, slug, icon))
    audit(req.conn, req.user, "category_create", "category", slug, name)
    req.conn.commit()
    return redirect("/admin/categories", ("ok", "Category added."))


@route("POST", r"/admin/categories/delete", auth="admin")
def category_delete(req):
    cid = req.fint("id", 0)
    if _one(req.conn, "SELECT COUNT(*) FROM products WHERE category_id=?", (cid,)):
        return redirect("/admin/categories", ("error", "This category still has products. Move or delete them first."))
    req.conn.execute("DELETE FROM categories WHERE id=?", (cid,))
    audit(req.conn, req.user, "category_delete", "category", cid, "")
    req.conn.commit()
    return redirect("/admin/categories", ("ok", "Category deleted."))


@route("GET", r"/admin/audit", auth="admin")
def audit_log(req):
    rows = req.conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 200").fetchall()
    trs = [(fmt_dt(r["created_at"]), esc(r["actor_name"]), esc(r["action"]), f'{esc(r["entity_type"])} {esc(r["entity_id"])}', esc(r["details"])) for r in rows]
    return html_response(admin_layout(req, "Audit log", '<p class="muted">Latest 200 admin and system actions.</p>' + table(["Time", "Who", "Action", "Entity", "Details"], trs), "audit"))