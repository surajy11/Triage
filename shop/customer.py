"""Customer website: home, shop, product, cart, checkout, account, orders and tracking."""
import json
import re
import time

from urllib.parse import quote

from . import orders, security, views
from .core import route, html_response, redirect, Response, HTTPError, safe_next
from .db import now, audit
from .views import esc, inr, csrf, layout, auth_layout, product_card, fmt_dt, order_badge, price_block, stock_label, stars, product_img, pager

PAGE_SIZE = 8
FINAL_PRICE_SQL = "CAST(ROUND(p.price * (100 - p.discount_pct) / 100.0) AS INTEGER)"
SORTS = {"popularity": "p.sold_count DESC, p.id", "price_asc": FINAL_PRICE_SQL + " ASC", "price_desc": FINAL_PRICE_SQL + " DESC",
         "rating": "p.rating DESC, p.review_count DESC", "newest": "p.id DESC"}
SORT_LABELS = {"popularity": "Popularity", "price_asc": "Price: low to high", "price_desc": "Price: high to low", "rating": "Customer rating", "newest": "Newest first"}
FAILS = {}                                           # login throttling: email -> [count, locked_until]


def products(conn, where="1=1", args=(), order="p.id", limit=8, offset=0):
    return conn.execute(f"SELECT p.*, c.name AS cat_name, c.slug AS cat_slug, c.icon FROM products p LEFT JOIN categories c ON c.id=p.category_id "
                        f"WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()


def grid(req, rows, empty="No products found."):
    if not rows:
        return f'<div class="empty"><div class="empty-icon">🛍️</div><p>{esc(empty)}</p></div>'
    return '<div class="grid">' + "".join(product_card(req, p) for p in rows) + "</div>"


def section(title, inner, link=None):
    more = f'<a class="more" href="{link}">View all →</a>' if link else ""
    return f'<section class="sec"><div class="sec-head"><h2>{title}</h2>{more}</div>{inner}</section>'


# ---------------------------------------------------------------- images
@route("GET", r"/img/p/(?P<id>\d+)\.svg")
def product_svg(req):
    p = req.conn.execute("SELECT p.name, p.category_id, c.icon FROM products p LEFT JOIN categories c ON c.id=p.category_id WHERE p.id=?", (int(req.params["id"]),)).fetchone()
    if not p:
        raise HTTPError(404)
    return Response(200, views.product_svg(p["name"], p["icon"] or "🛍️", p["category_id"] or 0).encode(),
                    [("Content-Type", "image/svg+xml"), ("Cache-Control", "public, max-age=300")])


# ---------------------------------------------------------------- home / shop
@route("GET", r"/")
def home(req):
    c = req.conn
    cats = c.execute("SELECT c.*, (SELECT COUNT(*) FROM products WHERE category_id=c.id) n FROM categories c ORDER BY c.id").fetchall()
    tints = ["cat-tint-1", "cat-tint-2", "cat-tint-3", "cat-tint-4"]
    cat_html = '<div class="cats cats-modern">' + "".join(
        f'<a class="catcard catcard-modern {tints[i % 4]}" href="/shop?category={x["slug"]}">'
        f'<div class="cat-copy"><b>{esc(x["name"])}</b><small>{x["n"]} products</small><span class="cat-go">Shop Now →</span></div>'
        f'<span class="cicon cicon-modern">{esc(x["icon"])}</span></a>' for i, x in enumerate(cats)) + "</div>"
    revs = c.execute("SELECT r.*, p.name pname FROM reviews r JOIN products p ON p.id=r.product_id ORDER BY r.id LIMIT 6").fetchall()
    rev_html = '<div class="revs">' + "".join(
        f'<blockquote class="card rev">{stars(r["rating"])}<p>“{esc(r["comment"])}”</p><footer>{esc(r["author"])} on <a href="/product/{r["product_id"]}">{esc(r["pname"])}</a></footer></blockquote>' for r in revs) + "</div>"
    hero = (
        '<section class="hero-band"><div class="hero-inner">'
        '<div class="hero-copy"><span class="hero-eyebrow">UPGRADE YOUR LIFE</span>'
        '<h1>Smart Tech.<br>Better Everyday.</h1>'
        '<p>Discover innovative gadgets, fashion, books &amp; home essentials built for performance, style, and value.</p>'
        '<div class="hero-cta-row"><a class="btn btn-primary btn-lg hero-cta" href="/shop">Explore Now →</a>'
        '<a class="btn btn-lg hero-ghost" href="/help#chatbot">AI Support Chat</a></div>'
        '<div class="hero-dots" aria-hidden="true"><span class="on"></span><span></span><span></span><span></span></div></div>'
        '<div class="hero-visual"><img src="/static/hero-showcase.svg" alt="Smart gadgets and lifestyle essentials"></div>'
        '</div></section>'
    )
    trust = (
        '<section class="trust-bar"><div class="container trust-grid">'
        '<div class="trust-item"><span class="trust-ico">🚚</span><div><b>Free Shipping</b><small>On orders above ₹999</small></div></div>'
        '<div class="trust-item"><span class="trust-ico">↩️</span><div><b>Easy Returns</b><small>Instant cancel before processing</small></div></div>'
        '<div class="trust-item"><span class="trust-ico">🛡️</span><div><b>Secure Payments</b><small>COD, UPI, Cards &amp; NetBanking</small></div></div>'
        '<div class="trust-item"><span class="trust-ico">🎧</span><div><b>24/7 Support</b><small>AI chatbot + human specialists</small></div></div>'
        '</div></section>'
    )
    mid_promo = (
        '<section class="promo-dark">'
        '<div class="promo-copy"><span class="promo-eyebrow">WORK SMART, PLAY HARD</span>'
        '<h2>Boost Your Productivity</h2>'
        '<p>Essential tech &amp; desk gear for work, study, and everyday comfort.</p>'
        '<a class="btn promo-btn" href="/shop?category=electronics">Shop Accessories →</a></div>'
        '<div class="promo-art"><img src="/static/promo-desk.svg" alt="Productivity desk setup"></div>'
        '</section>'
    )
    split_promos = (
        '<section class="split-promos">'
        '<a class="split-card split-blue" href="/shop?sort=newest"><div><span class="split-tag">FRESH DROPS</span><h3>New Arrivals</h3><p>Explore the latest additions across every category.</p><span class="split-link">Shop New →</span></div><span class="split-emoji">🚀</span></a>'
        '<a class="split-card split-mint" href="/shop?sort=popularity"><div><span class="split-tag">CUSTOMER FAVORITES</span><h3>Best Sellers</h3><p>Shop our highest-rated, most popular picks.</p><span class="split-link">Shop Bestsellers →</span></div><span class="split-emoji">🎧</span></a>'
        '</section>'
    )
    newsletter = (
        '<section class="news-banner"><div class="news-inner">'
        '<div class="news-copy"><span class="news-ico">✉️</span><div><h3>Join Our Newsletter</h3><p>Get updates on fresh arrivals, offers &amp; store news.</p></div></div>'
        '<form class="news-form" method="post" action="/newsletter">' + csrf(req) +
        '<input type="email" name="email" placeholder="Enter your email" required aria-label="Email for newsletter">'
        '<button type="submit">Subscribe</button></form></div></section>'
    )
    main_sections = (
        '<div class="container home-body">'
        + section("Shop by Category", cat_html, "/categories")
        + section("Featured Products", grid(req, products(c, "p.featured=1", (), "p.sold_count DESC", 4)), "/shop")
        + mid_promo
        + split_promos
        + section("Best Sellers", grid(req, products(c, "1=1", (), "p.sold_count DESC", 4)), "/shop?sort=popularity")
        + section("New Arrivals", grid(req, products(c, "1=1", (), "p.id DESC", 4)), "/shop?sort=newest")
        + section("Special Offers", grid(req, products(c, "p.discount_pct>=40", (), "p.discount_pct DESC, p.id", 4)), "/shop?sort=price_asc")
        + section("What our customers say <small class='muted'>(sample reviews for the demo)</small>", rev_html)
        + newsletter
        + '</div>'
    )
    return html_response(layout(req, "Home", hero + trust + main_sections, "home"))


@route("POST", r"/newsletter")
def newsletter_post(req):
    email = req.f("email", maxlen=254).lower()
    if not security.valid_email(email):
        return redirect("/", ("error", "Please enter a valid email address."))
    return redirect("/", ("ok", f"Subscribed {email} to ShopSphere demo updates!"))


@route("GET", r"/categories")
def categories(req):
    cats = req.conn.execute("SELECT c.*, (SELECT COUNT(*) FROM products WHERE category_id=c.id) n FROM categories c ORDER BY c.id").fetchall()
    inner = '<div class="cats big">' + "".join(
        f'<a class="catcard" href="/shop?category={x["slug"]}"><span class="cicon">{esc(x["icon"])}</span><b>{esc(x["name"])}</b><small>{x["n"]} products</small></a>' for x in cats) + "</div>"
    return html_response(layout(req, "Categories", section("All Categories", inner), "categories"))


@route("GET", r"/shop")
def shop(req):
    q = req.query.get("q", "").strip()[:80]
    slug = req.query.get("category", "")
    sort = req.query.get("sort", "popularity")
    sort = sort if sort in SORTS else "popularity"
    pmin, pmax = req.qint("min"), req.qint("max")
    page = max(1, req.qint("page", 1) or 1)
    where, args = ["1=1"], []
    if q:
        where.append("(p.name LIKE ? OR p.description LIKE ?)")
        args += [f"%{q}%", f"%{q}%"]
    if slug:
        where.append("c.slug=?")
        args.append(slug)
    if pmin is not None:
        where.append(f"{FINAL_PRICE_SQL} >= ?")
        args.append(pmin)
    if pmax is not None:
        where.append(f"{FINAL_PRICE_SQL} <= ?")
        args.append(pmax)
    w = " AND ".join(where)
    total = req.conn.execute(f"SELECT COUNT(*) n FROM products p LEFT JOIN categories c ON c.id=p.category_id WHERE {w}", args).fetchone()["n"]
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(page, pages)
    rows = products(req.conn, w, args, SORTS[sort], PAGE_SIZE, (page - 1) * PAGE_SIZE)
    cats = req.conn.execute("SELECT * FROM categories ORDER BY id").fetchall()
    keep = {"q": q, "category": slug, "sort": sort, "min": pmin, "max": pmax}
    side_cats = f'<a class="{"on" if not slug else ""}" href="/shop{views.qs(keep, category=None, page=None)}">All categories</a>' + "".join(
        f'<a class="{"on" if slug == c["slug"] else ""}" href="/shop{views.qs(keep, category=c["slug"], page=None)}">{esc(c["icon"])} {esc(c["name"])}</a>' for c in cats)
    sort_opts = "".join(f'<option value="{k}" {"selected" if k == sort else ""}>{v}</option>' for k, v in SORT_LABELS.items())
    side = (f'<aside class="filters card"><h3>Categories</h3><div class="flist">{side_cats}</div><h3>Filters</h3>'
            f'<form method="get" action="/shop"><input type="hidden" name="q" value="{esc(q)}"><input type="hidden" name="category" value="{esc(slug)}">'
            f'<label>Min price (₹)<input type="number" name="min" min="0" value="{"" if pmin is None else pmin}"></label>'
            f'<label>Max price (₹)<input type="number" name="max" min="0" value="{"" if pmax is None else pmax}"></label>'
            f'<label>Sort by<select name="sort">{sort_opts}</select></label><button class="btn btn-primary">Apply</button> '
            f'<a class="btn" href="/shop">Clear</a></form></aside>')
    title = "Search results" if q else "Shop"
    head = f'<div class="sec-head"><h1>{title}{" for “" + esc(q) + "”" if q else ""}</h1><span class="muted">{total} product{"s" if total != 1 else ""}</span></div>'
    body = f'<div class="shop">{side}<div>{head}{grid(req, rows, "No products match your search. Try different words or clear the filters.")}{pager("/shop", keep, page, pages)}</div></div>'
    return html_response(layout(req, title, body, "shop"))


@route("GET", r"/product/(?P<id>\d+)")
def product(req):
    rows = products(req.conn, "p.id=?", (int(req.params["id"]),), "p.id", 1)
    if not rows:
        raise HTTPError(404, "That product does not exist.")
    p = rows[0]
    specs = json.loads(p["specs"] or "{}")
    spec_html = "".join(f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in specs.items())
    revs = req.conn.execute("SELECT * FROM reviews WHERE product_id=? ORDER BY id DESC", (p["id"],)).fetchall()
    rev_html = "".join(f'<div class="rev-line">{stars(r["rating"])} <b>{esc(r["author"])}</b><p>{esc(r["comment"])}</p></div>' for r in revs) or '<p class="muted">No written reviews yet.</p>'
    if p["stock"] > 0 and req.user:
        mx = min(p["stock"], 10)
        buy = (f'<form method="post" action="/cart/add" class="buybox">{csrf(req)}<input type="hidden" name="product_id" value="{p["id"]}">'
               f'<label>Quantity <input type="number" name="qty" value="1" min="1" max="{mx}"></label>'
               f'<button class="btn btn-primary btn-lg">Add to Cart</button><button class="btn btn-accent btn-lg" name="buy_now" value="1">Buy Now</button></form>')
    elif p["stock"] > 0:
        buy = f'<div class="buybox"><a class="btn btn-primary btn-lg" href="/login?next=/product/{p["id"]}">Log in to buy</a></div>'
    else:
        buy = '<div class="buybox"><button class="btn btn-lg" disabled>Out of stock</button></div>'
    related = products(req.conn, "p.category_id=? AND p.id<>?", (p["category_id"], p["id"]), "p.sold_count DESC", 4)
    body = (f'<nav class="crumbs"><a href="/">Home</a> › <a href="/shop?category={esc(p["cat_slug"] or "")}">{esc(p["cat_name"] or "Shop")}</a> › {esc(p["name"])}</nav>'
            f'<div class="pdetail"><div class="pgallery card">{product_img(p, "pimg-lg")}</div><div class="pinfo"><h1>{esc(p["name"])}</h1>'
            f'<div class="rating">{stars(p["rating"])} <span class="muted">{p["rating"]:.1f} · {p["review_count"]:,} ratings</span></div>{price_block(p)}'
            f'<p>{stock_label(p)}</p><p class="desc">{esc(p["description"])}</p>{buy}'
            f'<p class="muted small">Free delivery above ₹999, otherwise ₹49. Estimated delivery in {orders.DELIVERY_DAYS} days.</p></div></div>'
            f'<section class="card pad"><h2>Specifications</h2><table class="spec">{spec_html}</table></section>'
            f'<section class="card pad"><h2>Customer reviews <small class="muted">(sample reviews)</small></h2>{rev_html}</section>'
            + section("You may also like", grid(req, related)))
    return html_response(layout(req, p["name"], body, "shop"))


# ---------------------------------------------------------------- auth
_ICON_MAIL = '<svg class="auth-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="M4 7l8 6 8-6"/></svg>'
_ICON_LOCK = '<svg class="auth-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2.5"/><path d="M8 11V7.5a4 4 0 0 1 8 0V11"/></svg>'
_ICON_EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M2 12s3.8-6.5 10-6.5S22 12 22 12s-3.8 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>'


def _login_form(req, nxt):
    reg_href = "/register?next=" + quote(nxt)
    return (
        f'<section class="auth-glass" aria-labelledby="auth-title">'
        f'<h1 id="auth-title">login</h1>'
        f'<p class="auth-sub">Sign in to continue to ShopSphere</p>'
        f'<form method="post" action="/login" class="auth-form">{csrf(req)}'
        f'<input type="hidden" name="next" value="{esc(nxt)}">'
        f'<div class="auth-field">{_ICON_MAIL}<input id="login-email" type="email" name="email" placeholder="email" required autocomplete="email" aria-label="Email"></div>'
        f'<div class="auth-field auth-field-pw">{_ICON_LOCK}<input id="login-password" type="password" name="password" placeholder="password" required autocomplete="current-password" aria-label="Password">'
        f'<button type="button" class="auth-eye" data-toggle-pw="login-password" aria-label="Show password" title="Show or hide password">{_ICON_EYE}</button></div>'
        f'<div class="auth-row"><label class="auth-check"><input type="checkbox" name="remember" value="1"><span>remember me</span></label>'
        f'<a class="auth-link" href="/forgot-password">forget password</a></div>'
        f'<button class="auth-submit" type="submit">login</button></form>'
        f'<p class="auth-foot">Don\'t have an account? <a href="{esc(reg_href)}">register</a></p>'
        f'<div class="auth-demo"><span>Demo: demo@shop.local / Demo@12345</span>'
        f'<button type="button" class="auth-demo-btn" data-demo-login="1">Use demo</button></div>'
        f'</section>'
    )


@route("GET", r"/login")
def login_page(req):
    if req.user:
        return redirect("/")
    nxt = safe_next(req.query.get("next", "/"))
    return html_response(auth_layout(req, "Log in", _login_form(req, nxt), "/register?next=" + quote(nxt), "Register"))


@route("POST", r"/login")
def login_post(req):
    email, pw, nxt = req.f("email", maxlen=254).lower(), req.f("password", maxlen=200), safe_next(req.f("next", "/"))
    remember = req.f("remember") == "1"
    rec = FAILS.get(email, [0, 0])
    if rec[1] > time.time():
        return redirect("/login", ("error", "Too many failed attempts. Please wait a minute and try again."))
    user = req.conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    ok = security.verify_password(pw, user["password_hash"] if user else "scrypt$00$00")
    if not (user and ok):
        rec[0] += 1
        if rec[0] >= 5:
            rec = [0, time.time() + 60]
        FAILS[email] = rec
        return redirect("/login?next=" + quote(nxt), ("error", "Incorrect email or password."))
    FAILS.pop(email, None)
    req.login(user, remember=remember)
    if user["role"] == "admin" and nxt == "/":
        nxt = "/admin"
    return redirect(nxt, ("ok", f"Welcome back, {user['name'].split()[0]}!"))


@route("GET", r"/forgot-password")
def forgot_page(req):
    if req.user:
        return redirect("/")
    body = (
        f'<section class="auth-glass" aria-labelledby="forgot-title">'
        f'<h1 id="forgot-title">reset password</h1>'
        f'<p class="auth-sub">Enter your email and we will check local demo recovery options.</p>'
        f'<form method="post" action="/forgot-password" class="auth-form">{csrf(req)}'
        f'<div class="auth-field">{_ICON_MAIL}<input type="email" name="email" placeholder="email" required autocomplete="email" aria-label="Email"></div>'
        f'<button class="auth-submit" type="submit">send reset note</button></form>'
        f'<p class="auth-foot">Remembered your password? <a href="/login">login</a></p>'
        f'<div class="auth-demo"><span>Demo customer: demo@shop.local / Demo@12345</span></div>'
        f'</section>'
    )
    return html_response(auth_layout(req, "Forgot password", body, "/login", "Login"))


@route("POST", r"/forgot-password")
def forgot_post(req):
    email = req.f("email", maxlen=254).lower()
    if not security.valid_email(email):
        return redirect("/forgot-password", ("error", "Please enter a valid email address."))
    return redirect("/login", ("info", "Demo store mode: email delivery is disabled. Use demo@shop.local / Demo@12345 or register a new account."))


@route("GET", r"/register")
def register_page(req):
    if req.user:
        return redirect("/")
    nxt = safe_next(req.query.get("next", "/"))
    login_href = "/login?next=" + quote(nxt)
    body = (
        f'<section class="auth-glass auth-glass-wide" aria-labelledby="reg-title">'
        f'<h1 id="reg-title">register</h1>'
        f'<p class="auth-sub">Create your ShopSphere account</p>'
        f'<form method="post" action="/register" class="auth-form">{csrf(req)}'
        f'<input type="hidden" name="next" value="{esc(nxt)}">'
        f'<div class="auth-field"><input name="name" placeholder="full name" required maxlength="60" aria-label="Full name"></div>'
        f'<div class="auth-field"><input type="email" name="email" placeholder="email" required autocomplete="email" aria-label="Email"></div>'
        f'<div class="auth-field"><input name="phone" inputmode="numeric" maxlength="10" placeholder="mobile number (optional, 10 digits)" aria-label="Mobile number"></div>'
        f'<div class="auth-field auth-field-pw"><input id="reg-pw" type="password" name="password" placeholder="password (8+ chars, letter &amp; number)" required minlength="8" autocomplete="new-password" aria-label="Password">'
        f'<button type="button" class="auth-eye" data-toggle-pw="reg-pw" aria-label="Show password">{_ICON_EYE}</button></div>'
        f'<div class="auth-field auth-field-pw"><input id="reg-confirm" type="password" name="confirm" placeholder="confirm password" required minlength="8" autocomplete="new-password" aria-label="Confirm password">'
        f'<button type="button" class="auth-eye" data-toggle-pw="reg-confirm" aria-label="Show confirm password">{_ICON_EYE}</button></div>'
        f'<button class="auth-submit" type="submit">register</button></form>'
        f'<p class="auth-foot">Already have an account? <a href="{esc(login_href)}">login</a></p>'
        f'</section>'
    )
    return html_response(auth_layout(req, "Register", body, login_href, "Login"))


@route("POST", r"/register")
def register_post(req):
    name, email, phone = req.f("name", maxlen=60), req.f("email", maxlen=254).lower(), req.f("phone", maxlen=10)
    pw, confirm, nxt = req.f("password", maxlen=200), req.f("confirm", maxlen=200), safe_next(req.f("next", "/"))
    err = None
    if len(name) < 2:
        err = "Please enter your full name."
    elif not security.valid_email(email):
        err = "Please enter a valid email address."
    elif phone and not re.fullmatch(r"\d{10}", phone):
        err = "Mobile number must be 10 digits."
    elif security.password_problem(pw):
        err = security.password_problem(pw)
    elif pw != confirm:
        err = "The two passwords do not match."
    elif req.conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        err = "An account with this email already exists. Please log in."
    if err:
        return redirect("/register?next=" + nxt, ("error", err))
    uid = req.conn.execute("INSERT INTO users(name,email,password_hash,role,phone,created_at) VALUES(?,?,?,?,?,?)",
                           (name, email, security.hash_password(pw), "customer", phone or None, now())).lastrowid
    req.conn.commit()
    req.login(req.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())
    return redirect(nxt, ("ok", "Your account has been created. Welcome!"))


@route("POST", r"/logout")
def logout(req):
    req.logout()
    return redirect("/", ("ok", "You have been logged out."))


# ---------------------------------------------------------------- cart
@route("POST", r"/cart/add", auth="user")
def cart_add(req):
    pid, qty = req.fint("product_id"), req.fint("qty", 1) or 1
    try:
        orders.add_to_cart(req.conn, req.user["id"], pid or 0, qty)
        req.conn.commit()
    except orders.OrderError as e:
        return redirect(f"/product/{pid}" if pid else "/shop", ("error", str(e)))
    if req.f("buy_now"):
        return redirect("/checkout")
    return redirect("/cart", ("ok", "Added to your cart."))


@route("POST", r"/cart/update", auth="user")
def cart_update(req):
    pid, action = req.fint("product_id", 0), req.f("action")
    cur = req.conn.execute("SELECT ci.quantity FROM carts c JOIN cart_items ci ON ci.cart_id=c.id WHERE c.user_id=? AND ci.product_id=?", (req.user["id"], pid)).fetchone()
    if cur:
        qty = cur["quantity"] + (1 if action == "inc" else -1 if action == "dec" else 0)
        if action == "set":
            qty = req.fint("qty", cur["quantity"])
        orders.set_cart_qty(req.conn, req.user["id"], pid, qty)
        req.conn.commit()
    return redirect("/cart")


@route("POST", r"/cart/remove", auth="user")
def cart_remove(req):
    orders.set_cart_qty(req.conn, req.user["id"], req.fint("product_id", 0), 0)
    req.conn.commit()
    return redirect("/cart", ("info", "Item removed from your cart."))


def summary_box(t):
    ship = "FREE" if t["shipping"] == 0 and t["subtotal"] else inr(t["shipping"])
    hint = ""
    if 0 < t["subtotal"] < orders.FREE_SHIPPING_AT:
        hint = f'<p class="muted small">Add {inr(orders.FREE_SHIPPING_AT - t["subtotal"])} more for free delivery.</p>'
    return (f'<div class="sumrow"><span>Subtotal</span><b>{inr(t["subtotal"])}</b></div><div class="sumrow"><span>Shipping</span><b>{ship}</b></div>'
            f'<div class="sumrow total"><span>Total</span><b>{inr(t["total"])}</b></div>{hint}')


@route("GET", r"/cart", auth="user")
def cart(req):
    items = orders.cart_items(req.conn, req.user["id"])
    if not items:
        body = '<div class="empty"><div class="empty-icon">🛒</div><h2>Your cart is empty</h2><p>Add something you like to get started.</p><a class="btn btn-primary" href="/shop">Continue shopping</a></div>'
        return html_response(layout(req, "Cart", body))
    t = orders.cart_totals(items)
    rows = ""
    for i in items:
        fp = orders.final_price(i["price"], i["discount_pct"])
        warn = '<div class="stock low">Not enough stock for this quantity</div>' if i["stock"] < i["quantity"] else ""
        rows += (f'<div class="cartrow card"><a href="/product/{i["id"]}">{product_img(i)}</a><div class="ci"><a class="pname" href="/product/{i["id"]}">{esc(i["name"])}</a>'
                 f'<div>{inr(fp)} each</div>{warn}'
                 f'<div class="qty"><form method="post" action="/cart/update" class="inline">{csrf(req)}<input type="hidden" name="product_id" value="{i["id"]}">'
                 f'<button name="action" value="dec" class="qbtn" aria-label="Decrease">−</button><span class="qn">{i["quantity"]}</span>'
                 f'<button name="action" value="inc" class="qbtn" aria-label="Increase">+</button></form>'
                 f'<form method="post" action="/cart/remove" class="inline">{csrf(req)}<input type="hidden" name="product_id" value="{i["id"]}"><button class="linkbtn danger">Remove</button></form></div></div>'
                 f'<b class="line">{inr(fp * i["quantity"])}</b></div>')
    body = (f'<h1>Shopping Cart</h1><div class="two"><div>{rows}</div><aside class="card pad sticky"><h3>Order summary</h3>{summary_box(t)}'
            f'<a class="btn btn-primary btn-block btn-lg" href="/checkout">Proceed to Checkout</a><a class="btn btn-block" href="/shop">Continue Shopping</a></aside></div>')
    return html_response(layout(req, "Cart", body))


# ---------------------------------------------------------------- checkout
@route("GET", r"/checkout", auth="user")
def checkout(req):
    items = orders.cart_items(req.conn, req.user["id"])
    if not items:
        return redirect("/cart", ("info", "Your cart is empty."))
    t = orders.cart_totals(items)
    addrs = req.conn.execute("SELECT * FROM addresses WHERE user_id=? ORDER BY is_default DESC, id", (req.user["id"],)).fetchall()
    saved = "".join(
        f'<label class="radio card pad"><input type="radio" name="address_id" value="{a["id"]}" {"checked" if i == 0 else ""}> <b>{esc(a["label"])}</b> - {esc(a["full_name"])}, {esc(a["phone"])}<br>'
        f'<span class="muted">{esc(a["line1"])} {esc(a["line2"])}, {esc(a["city"])}, {esc(a["state"])} {esc(a["pincode"])}</span></label>' for i, a in enumerate(addrs))
    new_checked = "" if addrs else "checked"
    newform = (f'<label class="radio card pad"><input type="radio" name="address_id" value="new" {new_checked}> <b>Use a new address</b></label>'
               f'<div class="newaddr"><div class="formgrid"><label>Full name<input name="full_name" maxlength="60" value="{esc(req.user["name"])}"></label>'
               f'<label>Contact number<input name="phone" inputmode="numeric" maxlength="10" value="{esc(req.user["phone"] or "")}" placeholder="10 digits"></label>'
               f'<label class="wide">Address line 1<input name="line1" maxlength="100"></label><label class="wide">Address line 2 (optional)<input name="line2" maxlength="100"></label>'
               f'<label>City<input name="city" maxlength="50"></label><label>State<input name="state" maxlength="50"></label><label>PIN code<input name="pincode" inputmode="numeric" maxlength="6"></label></div>'
               f'<label class="check"><input type="checkbox" name="save_address" value="1" checked> Save this address for next time</label></div>')
    pay_meta = {
        "COD": ("💵", "Pay cash or scan QR at your doorstep when your package arrives.", ""),
        "UPI": ("📱", "Instant simulated UPI payment via Google Pay, PhonePe, or Paytm.",
                '<div class="pay-detail" data-pay-panel="UPI" hidden><label>UPI ID (optional for demo)<input name="upi_id" maxlength="60" placeholder="e.g. yourname@okaxis"></label></div>'),
        "CARD": ("💳", "Visa, Mastercard, or RuPay (simulated — card digits are masked, never stored).",
                 '<div class="pay-detail formgrid" data-pay-panel="CARD" hidden>'
                 '<label class="wide">Cardholder name<input name="card_name" maxlength="60" placeholder="Name on card"></label>'
                 '<label class="wide">Card number (demo)<input name="card_number" inputmode="numeric" maxlength="19" placeholder="4242 •••• •••• 4242"></label>'
                 '<label>Expiry<input name="card_expiry" maxlength="5" placeholder="MM/YY"></label>'
                 '<label>CVV<input name="card_cvv" type="password" inputmode="numeric" maxlength="4" placeholder="•••"></label></div>'),
        "NETBANKING": ("🏦", "Pay securely via your bank portal (simulated).",
                       '<div class="pay-detail" data-pay-panel="NETBANKING" hidden><label>Select Bank<select name="bank_name">'
                       '<option value="HDFC Bank">HDFC Bank</option><option value="ICICI Bank">ICICI Bank</option>'
                       '<option value="State Bank of India">State Bank of India</option><option value="Axis Bank">Axis Bank</option>'
                       '<option value="Kotak Mahindra Bank">Kotak Mahindra Bank</option></select></label></div>'),
        "WALLET": ("👛", "One-tap simulated wallet checkout.",
                   '<div class="pay-detail" data-pay-panel="WALLET" hidden><label>Choose Wallet<select name="wallet_name">'
                   '<option value="Amazon Pay">Amazon Pay</option><option value="Paytm Wallet">Paytm Wallet</option>'
                   '<option value="PhonePe Wallet">PhonePe Wallet</option><option value="Mobikwik">Mobikwik</option></select></label></div>'),
        "SIMULATED": ("⚡", "Quick one-click simulated online payment for testing.", ""),
    }
    pay = "".join(
        f'<div class="pay-opt card pad"><label class="radio pay-radio"><input type="radio" name="payment_method" value="{k}" {"checked" if k == "COD" else ""}>'
        f'<span class="pay-ico">{pay_meta[k][0]}</span><span><b>{esc(v)}</b><small class="muted pay-sub">{esc(pay_meta[k][1])}</small></span></label>{pay_meta[k][2]}</div>'
        for k, v in orders.PAYMENT_METHODS.items())
    lines = "".join(f'<div class="sumrow"><span>{esc(i["name"])} × {i["quantity"]}</span><b>{inr(orders.final_price(i["price"], i["discount_pct"]) * i["quantity"])}</b></div>' for i in items)
    body = (f'<h1>Checkout</h1><form method="post" action="/checkout" class="two">{csrf(req)}<input type="hidden" name="checkout_token" value="{security.new_token(12)}">'
            f'<div><h3>1. Delivery address</h3>{saved}{newform}<h3>2. Payment method</h3><div class="pay-list">{pay}</div>'
            f'<p class="muted small">This is a college demo. All online payment methods (UPI, Card, Net Banking, Wallets) are simulated and no real payment is taken.</p></div>'
            f'<aside class="card pad sticky"><h3>Order summary</h3>{lines}<hr>{summary_box(t)}<button class="btn btn-primary btn-block btn-lg" data-once>Place Order</button></aside></form>')
    return html_response(layout(req, "Checkout", body))


@route("POST", r"/checkout", auth="user")
def checkout_post(req):
    conn, user = req.conn, req.user
    aid = req.f("address_id")
    if aid and aid != "new":
        a = conn.execute("SELECT * FROM addresses WHERE id=? AND user_id=?", (req.fint("address_id", 0), user["id"])).fetchone()
        if not a:
            return redirect("/checkout", ("error", "Please choose a valid delivery address."))
        address = {k: a[k] for k in ("full_name", "phone", "line1", "line2", "city", "state", "pincode")}
    else:
        address = {k: req.f(k, maxlen=100) for k in ("full_name", "phone", "line1", "line2", "city", "state", "pincode")}
        err = None
        if len(address["full_name"]) < 2 or not address["line1"] or not address["city"] or not address["state"]:
            err = "Please fill in your name, address, city and state."
        elif not re.fullmatch(r"\d{10}", address["phone"]):
            err = "Contact number must be 10 digits."
        elif not re.fullmatch(r"\d{6}", address["pincode"]):
            err = "PIN code must be 6 digits."
        if err:
            return redirect("/checkout", ("error", err))
        if req.f("save_address"):
            conn.execute("INSERT INTO addresses(user_id,label,full_name,phone,line1,line2,city,state,pincode,is_default) VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (user["id"], "Home", *[address[k] for k in ("full_name", "phone", "line1", "line2", "city", "state", "pincode")],
                          0 if conn.execute("SELECT 1 FROM addresses WHERE user_id=?", (user["id"],)).fetchone() else 1))
            conn.commit()
    pm = req.f("payment_method")
    pay_note = ""
    if pm == "UPI":
        upi = req.f("upi_id", maxlen=60)
        if upi and not re.fullmatch(r"[\w.\-]{2,}@[A-Za-z]{2,}", upi):
            return redirect("/checkout", ("error", "Please enter a valid UPI ID (for example, name@okaxis) or leave it blank for demo."))
        pay_note = upi or "UPI App"
    elif pm == "CARD":
        digits = re.sub(r"\D", "", req.f("card_number", maxlen=24))
        if digits and len(digits) < 12:
            return redirect("/checkout", ("error", "Please enter a valid card number or leave it blank for demo."))
        pay_note = f"Card •••• {digits[-4:]}" if len(digits) >= 4 else "Demo Card"
    elif pm == "NETBANKING":
        pay_note = req.f("bank_name", maxlen=40) or "Net Banking"
    elif pm == "WALLET":
        pay_note = req.f("wallet_name", maxlen=40) or "Wallet"
    try:
        order, created = orders.place_order(conn, user, address, pm, req.f("checkout_token", maxlen=64), pay_note)
    except orders.OrderError as e:
        return redirect("/cart" if "stock" in str(e) or "cart" in str(e).lower() else "/checkout", ("error", str(e)))
    return redirect(f"/orders/{order['order_code']}?placed=1")


# ---------------------------------------------------------------- orders
def get_order(req, code):
    o = req.conn.execute("SELECT * FROM orders WHERE order_code=? AND user_id=?", (code, req.user["id"])).fetchone()
    if not o:
        raise HTTPError(404, "Order not found.")
    return o


def timeline(order, hist) -> str:
    done = {h["status"]: h["created_at"] for h in hist}
    if order["status"] == "Cancelled":
        steps = [("Placed", done.get("Placed")), ("Cancelled", done.get("Cancelled"))]
    else:
        steps = [(s, done.get(s)) for s in orders.FLOW]
    out = []
    for s, ts in steps:
        cls = "step done" if ts else "step"
        if s == "Cancelled":
            cls += " bad"
        out.append(f'<li class="{cls}"><span class="dotc"></span><b>{s}</b><small>{fmt_dt(ts) if ts else "Pending"}</small></li>')
    return f'<ol class="timeline">{"".join(out)}</ol>'


@route("GET", r"/orders", auth="user")
def my_orders(req):
    rows = req.conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (req.user["id"],)).fetchall()
    if not rows:
        body = '<div class="empty"><div class="empty-icon">📦</div><h2>No orders yet</h2><p>When you place an order it will appear here.</p><a class="btn btn-primary" href="/shop">Start shopping</a></div>'
        return html_response(layout(req, "My Orders", body, "orders"))
    cards = ""
    for o in rows:
        its = req.conn.execute("SELECT name, quantity FROM order_items WHERE order_id=?", (o["id"],)).fetchall()
        names = ", ".join(f'{esc(i["name"])} × {i["quantity"]}' for i in its)
        eta = f'<span class="muted">Estimated delivery: {esc(o["estimated_delivery"])}</span>' if o["status"] not in orders.FINAL else ""
        cards += (f'<a class="card pad ordercard" href="/orders/{o["order_code"]}"><div class="oc-top"><b>{o["order_code"]}</b>{order_badge(o["status"])}</div>'
                  f'<p>{names}</p><div class="oc-bot"><span>{fmt_dt(o["created_at"], False)} · {inr(o["total"])} · {esc(o["payment_method"])}</span>{eta}</div></a>')
    return html_response(layout(req, "My Orders", f"<h1>My Orders</h1>{cards}", "orders"))


@route("GET", r"/orders/(?P<code>[A-Z0-9\-]+)", auth="user")
def order_detail(req):
    o = get_order(req, req.params["code"])
    items = req.conn.execute("SELECT * FROM order_items WHERE order_id=?", (o["id"],)).fetchall()
    hist = req.conn.execute("SELECT * FROM order_status_history WHERE order_id=? ORDER BY id", (o["id"],)).fetchall()
    placed = ""
    if req.query.get("placed"):
        placed = (f'<div class="success card pad"><h2>🎉 Order placed successfully!</h2><p>Your order ID is <b>{o["order_code"]}</b>. '
                  f'Estimated delivery: <b>{esc(o["estimated_delivery"])}</b>.</p></div>')
    rows = "".join(f'<tr><td>{esc(i["name"])}</td><td>{inr(i["unit_price"])}</td><td>{i["quantity"]}</td><td>{inr(i["unit_price"] * i["quantity"])}</td></tr>' for i in items)
    pol = orders.cancel_policy(o)
    cancel = ""
    if pol["mode"] in ("instant", "request"):
        label = "Cancel order" if pol["mode"] == "instant" else "Request cancellation"
        cancel = (f'<form method="post" action="/orders/{o["order_code"]}/cancel" data-confirm="Are you sure you want to cancel this order?">{csrf(req)}'
                  f'<label>Reason (optional)<input name="reason" maxlength="200"></label><button class="btn btn-danger">{label}</button></form>')
    help_link = f'<a class="btn" href="/help?order={o["order_code"]}#contact">Need help with this order?</a>'
    body = (f'{placed}<div class="sec-head"><h1>Order {o["order_code"]}</h1>{order_badge(o["status"])}</div>'
            f'<div class="two"><div><section class="card pad"><h3>Order tracking</h3>{timeline(o, hist)}'
            f'{"<p class=muted>Estimated delivery: " + esc(o["estimated_delivery"]) + " (estimate)</p>" if o["status"] not in orders.FINAL else ""}'
            f'<p class="muted small">Status updates in this demo are simulated by the store admin. There is no real courier integration.</p></section>'
            f'<section class="card pad"><h3>Items</h3><div class="tbl-wrap"><table class="tbl"><thead><tr><th>Product</th><th>Price</th><th>Qty</th><th>Total</th></tr></thead><tbody>{rows}</tbody></table></div></section></div>'
            f'<aside><section class="card pad"><h3>Summary</h3><div class="sumrow"><span>Subtotal</span><b>{inr(o["subtotal"])}</b></div>'
            f'<div class="sumrow"><span>Shipping</span><b>{"FREE" if o["shipping"] == 0 else inr(o["shipping"])}</b></div><div class="sumrow total"><span>Total</span><b>{inr(o["total"])}</b></div>'
            f'<p><b>Payment:</b> {esc(orders.PAYMENT_METHODS.get(o["payment_method"], o["payment_method"]))}<br><b>Payment status:</b> {esc(o["payment_status"])}</p>'
            f'<p><b>Ordered on:</b> {fmt_dt(o["created_at"])}</p><p><b>Deliver to:</b><br>{esc(o["customer_name"])}, {esc(o["phone"])}<br>{esc(o["address_text"])}</p></section>'
            f'<section class="card pad"><h3>Cancellation</h3><p>{esc(pol["message"])}</p>{cancel}{help_link}</section></aside></div>')
    return html_response(layout(req, f"Order {o['order_code']}", body, "orders"))


@route("POST", r"/orders/(?P<code>[A-Z0-9\-]+)/cancel", auth="user")
def order_cancel(req):
    o = get_order(req, req.params["code"])
    try:
        msg = orders.customer_cancel(req.conn, o, req.f("reason", maxlen=200))
        audit(req.conn, req.user, "customer_cancel", "order", o["order_code"], req.f("reason", maxlen=200))
        req.conn.commit()
    except orders.OrderError as e:
        req.conn.rollback()
        return redirect(f"/orders/{o['order_code']}", ("error", str(e)))
    return redirect(f"/orders/{o['order_code']}", ("ok", msg))


# ---------------------------------------------------------------- account
@route("GET", r"/account", auth="user")
def account(req):
    u = req.user
    addrs = req.conn.execute("SELECT * FROM addresses WHERE user_id=? ORDER BY is_default DESC, id", (u["id"],)).fetchall()
    arows = "".join(
        f'<div class="card pad addr"><b>{esc(a["label"])}{" (default)" if a["is_default"] else ""}</b><p>{esc(a["full_name"])}, {esc(a["phone"])}<br>{esc(a["line1"])} {esc(a["line2"])}, {esc(a["city"])}, {esc(a["state"])} {esc(a["pincode"])}</p>'
        f'<form method="post" action="/account/address/delete" data-confirm="Delete this address?">{csrf(req)}<input type="hidden" name="id" value="{a["id"]}"><button class="linkbtn danger">Delete</button></form></div>' for a in addrs) or '<p class="muted">No saved addresses yet.</p>'
    body = (f'<h1>My Account</h1><div class="two"><section class="card pad"><h3>Profile</h3><form method="post" action="/account/profile">{csrf(req)}'
            f'<label>Name<input name="name" value="{esc(u["name"])}" maxlength="60" required></label><label>Email<input value="{esc(u["email"])}" disabled></label>'
            f'<label>Mobile number<input name="phone" value="{esc(u["phone"] or "")}" maxlength="10" inputmode="numeric"></label><button class="btn btn-primary">Save profile</button></form></section>'
            f'<section><h3>Saved delivery addresses</h3>{arows}<details class="card pad"><summary>Add a new address</summary><form method="post" action="/account/address/add">{csrf(req)}'
            f'<div class="formgrid"><label>Label<input name="label" value="Home" maxlength="20"></label><label>Full name<input name="full_name" required maxlength="60"></label>'
            f'<label>Contact number<input name="phone" required maxlength="10" inputmode="numeric"></label><label class="wide">Address line 1<input name="line1" required maxlength="100"></label>'
            f'<label class="wide">Address line 2<input name="line2" maxlength="100"></label><label>City<input name="city" required maxlength="50"></label>'
            f'<label>State<input name="state" required maxlength="50"></label><label>PIN code<input name="pincode" required maxlength="6" inputmode="numeric"></label></div>'
            f'<button class="btn btn-primary">Save address</button></form></details></section></div>')
    return html_response(layout(req, "My Account", body, "account"))


@route("POST", r"/account/profile", auth="user")
def account_profile(req):
    name, phone = req.f("name", maxlen=60), req.f("phone", maxlen=10)
    if len(name) < 2 or (phone and not re.fullmatch(r"\d{10}", phone)):
        return redirect("/account", ("error", "Enter a valid name and a 10 digit mobile number."))
    req.conn.execute("UPDATE users SET name=?, phone=? WHERE id=?", (name, phone or None, req.user["id"]))
    req.conn.commit()
    return redirect("/account", ("ok", "Profile updated."))


@route("POST", r"/account/address/add", auth="user")
def address_add(req):
    d = {k: req.f(k, maxlen=100) for k in ("label", "full_name", "phone", "line1", "line2", "city", "state", "pincode")}
    if not (d["full_name"] and d["line1"] and d["city"] and d["state"]) or not re.fullmatch(r"\d{10}", d["phone"]) or not re.fullmatch(r"\d{6}", d["pincode"]):
        return redirect("/account", ("error", "Please fill all address fields. Phone must be 10 digits and PIN code 6 digits."))
    first = not req.conn.execute("SELECT 1 FROM addresses WHERE user_id=?", (req.user["id"],)).fetchone()
    req.conn.execute("INSERT INTO addresses(user_id,label,full_name,phone,line1,line2,city,state,pincode,is_default) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (req.user["id"], d["label"] or "Home", d["full_name"], d["phone"], d["line1"], d["line2"], d["city"], d["state"], d["pincode"], 1 if first else 0))
    req.conn.commit()
    return redirect("/account", ("ok", "Address saved."))


@route("POST", r"/account/address/delete", auth="user")
def address_delete(req):
    req.conn.execute("DELETE FROM addresses WHERE id=? AND user_id=?", (req.fint("id", 0), req.user["id"]))
    req.conn.commit()
    return redirect("/account", ("info", "Address deleted."))
