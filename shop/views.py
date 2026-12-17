"""HTML building blocks: layouts, product cards, badges, charts (SVG drawn on the server) and formatting helpers."""
import html
import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from .config import STORE_NAME, UPLOAD_DIR
from .db import IST

esc = html.escape


def inr(n) -> str:
    n = int(round(n or 0))
    s = str(abs(n))
    if len(s) > 3:
        head, tail, parts = s[:-3], s[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if n < 0 else "") + "₹" + s


def fmt_dt(s, with_time=True) -> str:
    if not s:
        return "-"
    try:
        d = datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(IST)
        return d.strftime("%d %b %Y, %I:%M %p" if with_time else "%d %b %Y")
    except ValueError:
        return esc(str(s))


def stars(rating) -> str:
    r = float(rating or 0)
    full = int(round(r))
    return f'<span class="stars" title="{r:.1f} out of 5">{"★" * full}{"☆" * (5 - full)}</span>'


def badge(text, kind="gray") -> str:
    return f'<span class="badge b-{kind}">{esc(str(text))}</span>'


ORDER_KIND = {"Placed": "blue", "Confirmed": "blue", "Processing": "amber", "Shipped": "purple", "Out for Delivery": "purple", "Delivered": "green", "Cancelled": "red"}
URGENCY_KIND = {"high": "red", "medium": "amber", "low": "green"}
TICKET_LABEL = {"routed": ("Routed to team", "blue"), "pending_review": ("Waiting for manual review", "amber"), "in_progress": ("In progress", "purple"),
                "escalated": ("Escalated", "red"), "resolved": ("Resolved", "green")}


def order_badge(s):
    return badge(s, ORDER_KIND.get(s, "gray"))


def ticket_badge(s):
    label, kind = TICKET_LABEL.get(s, (s, "gray"))
    return badge(label, kind)


def urgency_badge(u):
    return badge((u or "-").title(), URGENCY_KIND.get((u or "").lower(), "gray"))


def csrf(req) -> str:
    return f'<input type="hidden" name="csrf" value="{esc(req.csrf)}">'


def qs(params: dict, **over) -> str:
    d = {k: v for k, v in {**params, **over}.items() if v not in (None, "")}
    return "?" + urlencode(d) if d else ""


# ----- product visuals (generated illustrations, no external images) -----
PALETTES = [("#e0f2f1", "#80cbc4"), ("#fce4ec", "#f48fb1"), ("#fff8e1", "#ffd54f"), ("#e8eaf6", "#9fa8da"), ("#e3f2fd", "#90caf9"), ("#f1f8e9", "#aed581")]


def product_img(p, cls="pimg") -> str:
    if p["image"]:
        return f'<img class="{cls}" src="/uploads/{esc(p["image"])}" alt="{esc(p["name"])}" loading="lazy">'
    slug = re.sub(r"[^a-z0-9]+", "-", p["name"].lower()).strip("-")
    for ext in ("webp", "jpg", "png"):          # real photo named after the product, if present
        if (UPLOAD_DIR / f"{slug}.{ext}").is_file():
            return f'<img class="{cls}" src="/uploads/{slug}.{ext}" alt="{esc(p["name"])}" loading="lazy">'
    return f'<img class="{cls}" src="/img/p/{int(p["id"])}.svg" alt="{esc(p["name"])}" loading="lazy">'


def product_svg(name: str, icon: str, cat_id: int) -> str:
    a, b = PALETTES[(cat_id or 0) % len(PALETTES)]
    words = name.split()
    l1, l2 = " ".join(words[:3]), " ".join(words[3:6])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>'
            f'<rect width="400" height="400" fill="url(#g)"/><circle cx="330" cy="70" r="90" fill="#ffffff" opacity=".35"/>'
            f'<circle cx="60" cy="350" r="110" fill="#ffffff" opacity=".25"/>'
            f'<text x="200" y="215" font-size="150" text-anchor="middle">{esc(icon)}</text>'
            f'<text x="200" y="320" font-size="24" font-family="Segoe UI,Arial,sans-serif" font-weight="600" text-anchor="middle" fill="#37474f">{esc(l1)}</text>'
            f'<text x="200" y="350" font-size="24" font-family="Segoe UI,Arial,sans-serif" font-weight="600" text-anchor="middle" fill="#37474f">{esc(l2)}</text></svg>')


def price_block(p) -> str:
    from .orders import final_price
    fp = final_price(p["price"], p["discount_pct"])
    if p["discount_pct"]:
        return (f'<div class="price"><span class="now">{inr(fp)}</span> <span class="was">{inr(p["price"])}</span> '
                f'<span class="off">{p["discount_pct"]}% off</span></div>')
    return f'<div class="price"><span class="now">{inr(fp)}</span></div>'


def stock_label(p) -> str:
    if p["stock"] <= 0:
        return '<span class="stock out">Out of stock</span>'
    if p["stock"] <= 5:
        return f'<span class="stock low">Only {p["stock"]} left</span>'
    return '<span class="stock in">In stock</span>'


def add_button(req, p) -> str:
    if p["stock"] <= 0:
        return '<button class="btn btn-cart-full" disabled>Out of stock</button>'
    if not req.user:
        return f'<a class="btn btn-primary btn-cart-full" href="/login?next=/product/{p["id"]}">🛒 Add to Cart</a>'
    return (f'<form method="post" action="/cart/add" class="inline">{csrf(req)}<input type="hidden" name="product_id" value="{p["id"]}">'
            f'<input type="hidden" name="qty" value="1"><button class="btn btn-primary btn-cart-full">🛒 Add to Cart</button></form>')


def product_card(req, p) -> str:
    if p["discount_pct"] >= 20:
        badge_html = f'<span class="pbadge pbadge-sale">SALE · {p["discount_pct"]}% OFF</span>'
    elif p["sold_count"] >= 40:
        badge_html = '<span class="pbadge pbadge-best">BESTSELLER</span>'
    elif p["featured"]:
        badge_html = '<span class="pbadge pbadge-new">NEW</span>'
    else:
        badge_html = ""
    return (f'<article class="card pcard"><a href="/product/{p["id"]}" class="pimg-wrap">{product_img(p)}{badge_html}</a>'
            f'<div class="pbody"><a class="pname" href="/product/{p["id"]}">{esc(p["name"])}</a>'
            f'<div class="rating">{stars(p["rating"])} <span class="muted small">{p["rating"]:.1f} ({p["review_count"]:,})</span></div>'
            f'{price_block(p)}<div class="pstock-row">{stock_label(p)}<a class="pdetail-link" href="/product/{p["id"]}">Details →</a></div>'
            f'<div class="actions">{add_button(req, p)}</div></div></article>')


def pager(path: str, params: dict, page: int, pages: int) -> str:
    if pages <= 1:
        return ""
    items = []
    for i in range(1, pages + 1):
        cls = "pg active" if i == page else "pg"
        items.append(f'<a class="{cls}" href="{path}{qs(params, page=i)}">{i}</a>')
    prev = f'<a class="pg" href="{path}{qs(params, page=page - 1)}">‹ Prev</a>' if page > 1 else ""
    nxt = f'<a class="pg" href="{path}{qs(params, page=page + 1)}">Next ›</a>' if page < pages else ""
    return f'<nav class="pager">{prev}{"".join(items)}{nxt}</nav>'


# ----- charts -----
CHART_COLORS = ["#2e7d6b", "#5b7db1", "#d98e04", "#8e5572", "#c0562f", "#5a6a80", "#7cb342", "#00acc1", "#e91e63", "#795548", "#9e9e9e"]


def hbar(items, color=None, fmt=lambda v: f"{v:,}") -> str:
    """Horizontal bar chart. items = [(label, value)]"""
    if not items or not any(v for _, v in items):
        return '<p class="muted">No data yet.</p>'
    mx = max(v for _, v in items) or 1
    row_h, w, label_w = 26, 520, 150
    h = row_h * len(items) + 6
    out = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img">']
    for i, (label, v) in enumerate(items):
        y = i * row_h + 3
        bw = max(2, (w - label_w - 70) * v / mx) if v else 0
        c = color or CHART_COLORS[i % len(CHART_COLORS)]
        out.append(f'<text x="{label_w - 8}" y="{y + 16}" text-anchor="end" class="cl">{esc(str(label))}</text>'
                   f'<rect x="{label_w}" y="{y + 3}" width="{bw:.1f}" height="17" rx="4" fill="{c}"/>'
                   f'<text x="{label_w + bw + 6:.1f}" y="{y + 16}" class="cv">{esc(fmt(v))}</text>')
    out.append("</svg>")
    return "".join(out)


def donut(items) -> str:
    """Donut chart with legend. items = [(label, value)]"""
    total = sum(v for _, v in items)
    if not total:
        return '<p class="muted">No data yet.</p>'
    import math
    cx = cy = 80
    r, sw = 58, 26
    circ = 2 * math.pi * r
    offset, segs, legend = 0.0, [], []
    for i, (label, v) in enumerate(items):
        frac = v / total
        c = CHART_COLORS[i % len(CHART_COLORS)]
        if v:
            segs.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{c}" stroke-width="{sw}" '
                        f'stroke-dasharray="{frac * circ:.2f} {circ - frac * circ:.2f}" stroke-dashoffset="{-offset * circ:.2f}" transform="rotate(-90 {cx} {cy})"/>')
        offset += frac
        legend.append(f'<li><span class="dot" style="background:{c}"></span>{esc(str(label))}: <b>{v:,}</b> ({frac:.0%})</li>')
    return (f'<div class="donut"><svg viewBox="0 0 160 160" class="donut-svg">{"".join(segs)}'
            f'<text x="80" y="86" text-anchor="middle" class="dtotal">{total:,}</text></svg><ul class="legend">{"".join(legend)}</ul></div>')


def line_chart(points, color="#2e7d6b") -> str:
    """points = [(label, value)]"""
    if not points or not any(v for _, v in points):
        return '<p class="muted">No data yet.</p>'
    w, h, pad = 520, 170, 28
    mx = max(v for _, v in points) or 1
    n = len(points)
    xs = [pad + (w - 2 * pad) * (i / max(1, n - 1)) for i in range(n)]
    ys = [h - pad - (h - 2 * pad) * v / mx for _, v in points]
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{color}"><title>{esc(str(l))}: {v}</title></circle>' for x, y, (l, v) in zip(xs, ys, points))
    step = max(1, n // 7)
    labels = "".join(f'<text x="{xs[i]:.1f}" y="{h - 8}" text-anchor="middle" class="cl">{esc(str(points[i][0]))}</text>' for i in range(0, n, step))
    return (f'<svg class="chart" viewBox="0 0 {w} {h}"><line x1="{pad}" y1="{h - pad}" x2="{w - pad}" y2="{h - pad}" stroke="#cfd8dc"/>'
            f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.5"/>{dots}{labels}'
            f'<text x="{pad}" y="14" class="cl">max {mx}</text></svg>')


# ----- layouts -----
def flash_html(req) -> str:
    if not req.flash:
        return ""
    kind, msg = req.flash
    icon = {"ok": "✅", "error": "⚠️", "info": "ℹ️"}.get(kind, "ℹ️")
    return f'<div class="toast t-{kind}" role="status"><span>{icon} {esc(msg)}</span><button class="toast-x" aria-label="Close">×</button></div>'


_BRAND_ICON = '<svg class="logo-mark" viewBox="0 0 28 28" fill="none" aria-hidden="true"><path d="M14 2L24.5 8V20L14 26L3.5 20V8L14 2Z" fill="#1d63ff"/><path d="M14 7L19.5 10.2V17.8L14 21L8.5 17.8V10.2L14 7Z" fill="#ffffff" fill-opacity="0.92"/><circle cx="14" cy="14" r="2.6" fill="#1d63ff"/></svg>'


def layout(req, title: str, body: str, active: str = "") -> str:
    from . import core  # noqa: F401  (kept for symmetry)
    u = req.user
    cats = req.conn.execute("SELECT name, slug, icon FROM categories ORDER BY id").fetchall()
    cat_links = "".join(f'<a href="/shop?category={c["slug"]}">{esc(c["icon"])} {esc(c["name"])}</a>' for c in cats)
    cat_foot = "".join(f'<a href="/shop?category={c["slug"]}">{esc(c["name"])}</a>' for c in cats[:4])

    def nav(href, label, key):
        return f'<a href="{href}" class="{"active" if active == key else ""}">{label}</a>'
    if u:
        account = (f'<div class="dropdown"><a href="/account" class="nav-pill {"active" if active == "account" else ""}">👤 {esc(u["name"].split()[0])} ▾</a>'
                   f'<div class="dd">{"<a href=/admin>Admin dashboard</a>" if u["role"] == "admin" else ""}<a href="/account">My account</a><a href="/orders">My orders</a>'
                   f'<a href="/help/tickets">My support tickets</a>'
                   f'<form method="post" action="/logout">{csrf(req)}<button class="linkbtn">Log out</button></form></div></div>')
    else:
        account = f'{nav("/login", "Login", "login")}<a class="btn btn-sm btn-primary nav-reg" href="/register">Register</a>'
    main_cls = "home-shell" if active == "home" else "container"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | {STORE_NAME}</title><link rel="stylesheet" href="/static/style.css"></head><body>
<header class="nav"><div class="nav-in"><a class="logo" href="/">{_BRAND_ICON}<span>{STORE_NAME}</span></a>
<nav class="links">{nav("/", "Home", "home")}{nav("/shop", "Shop", "shop")}{nav("/shop?sort=newest", "New Arrivals", "new")}
<div class="dropdown"><a href="/categories" class="{"active" if active == "categories" else ""}">Categories ▾</a><div class="dd">{cat_links}</div></div>
{nav("/orders", "My Orders", "orders")}{nav("/help", "Help &amp; Support", "help")}</nav>
<form class="search" action="/shop" method="get"><input name="q" placeholder="Search products..." aria-label="Search products" value="{esc(req.query.get('q', '')) if req.path == '/shop' else ''}"><button aria-label="Search">🔍</button></form>
<div class="nav-right">{account}<a class="cart" href="/cart" aria-label="Cart">🛒<span class="count">{req.cart_count}</span></a></div></div></header>
{flash_html(req)}<main class="{main_cls}">{body}</main>
<footer class="foot"><div class="foot-in"><div class="foot-brand"><a class="logo" href="/">{_BRAND_ICON}<span>{STORE_NAME}</span></a><p>Your trusted destination for smart gadgets, home essentials &amp; AI-powered customer care.</p><div class="foot-badges"><span>COD</span><span>UPI</span><span>Cards</span><span>NetBanking</span></div></div>
<div><h4>Shop</h4><a href="/shop">All Products</a><a href="/shop?sort=newest">New Arrivals</a><a href="/shop?sort=popularity">Best Sellers</a>{cat_foot}</div>
<div><h4>Customer Service</h4><a href="/help">Help &amp; AI Chatbot</a><a href="/help#faq">FAQs</a><a href="/orders">Track Your Order</a><a href="/help/tickets">My Support Tickets</a></div>
<div><h4>Policies &amp; Demo</h4><p>Free shipping above ₹999, otherwise ₹49.</p><p>Instant cancel before processing.</p><p>Contact: support@shopsphere.example</p></div></div>
<p class="copy">© {datetime.now().year} {STORE_NAME} (college project demo). Products, reviews and payments are samples; no real payments are processed.</p></footer>
<script src="/static/app.js"></script></body></html>"""


def auth_layout(req, title: str, body: str, alt_href: str = "/register", alt_label: str = "Register") -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | {STORE_NAME}</title><link rel="stylesheet" href="/static/style.css"></head><body class="auth-page">
<div class="auth-bg" aria-hidden="true"><img src="/static/login-bg.svg" alt=""><div class="auth-scrim"></div></div>
<header class="auth-top"><a class="auth-brand" href="/">← {STORE_NAME}</a><a class="auth-pill-link" href="{esc(alt_href)}">{esc(alt_label)}</a></header>
<div class="auth-flash">{flash_html(req)}</div>
<main class="auth-stage">{body}</main>
<script src="/static/app.js"></script></body></html>"""


def admin_layout(req, title: str, body: str, active: str = "") -> str:
    items = [("/admin", "📊 Dashboard", "dash"), ("/admin/tickets", "🎫 Support tickets", "tickets"), ("/admin/orders", "📦 Orders", "orders"),
             ("/admin/products", "🛒 Products", "products"), ("/admin/categories", "🗂️ Categories", "cats"), ("/admin/ml", "🤖 ML analytics", "ml"),
             ("/admin/audit", "📜 Audit log", "audit")]
    side = "".join(f'<a href="{h}" class="{"active" if active == k else ""}">{l}</a>' for h, l, k in items)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | Admin | {STORE_NAME}</title><link rel="stylesheet" href="/static/style.css"></head><body class="admin">
<aside class="side"><a class="logo" href="/admin">🛠️ <span>{STORE_NAME} Admin</span></a><nav>{side}</nav>
<div class="side-foot"><a href="/">← View store</a><form method="post" action="/logout">{csrf(req)}<button class="linkbtn">Log out ({esc(req.user["name"])})</button></form></div></aside>
<section class="adm-main"><header class="adm-top"><h1>{esc(title)}</h1></header>{flash_html(req)}<div class="adm-body">{body}</div></section>
<script src="/static/app.js"></script><script src="/static/alerts.js"></script></body></html>"""


def table(headers, rows, cls="tbl") -> str:
    if not rows:
        return '<p class="muted">Nothing to show.</p>'
    th = "".join(f"<th>{h}</th>" for h in headers)
    tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tbl-wrap"><table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'