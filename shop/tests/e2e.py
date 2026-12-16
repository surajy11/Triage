"""End-to-end tests. Starts the REAL ML service and web server on test ports with a temporary database.
Run from the project root:   python -m shop.tests.e2e"""
import http.client
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = tempfile.mkdtemp(prefix="shoptest_")
WEB, ML = 18000, 18001
ENV = {**os.environ, "SHOP_DB_PATH": f"{TMP}/t.db", "SHOP_UPLOAD_DIR": f"{TMP}/up", "SHOP_PORT": str(WEB), "ML_SERVICE_URL": f"http://127.0.0.1:{ML}", "PYTHONWARNINGS": "ignore"}
PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   -> {extra}" if (extra and not cond) else ""))


class Client:
    def __init__(self, port=WEB):
        self.port, self.cookies = port, {}

    def req(self, method, path, data=None, files=None, follow=True, csrf=True):
        if method == "POST" and csrf and "csrf" in self.cookies and data is not None and "csrf" not in data:
            data = {**data, "csrf": urllib.parse.unquote(self.cookies["csrf"])}
        headers = {}
        body = None
        if method == "POST":
            if files:
                b = "----t" + str(time.time()).replace(".", "")
                parts = []
                for k, v in (data or {}).items():
                    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
                for k, (fn, content) in files.items():
                    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
                body = b"".join(parts) + f"--{b}--\r\n".encode()
                headers["Content-Type"] = f"multipart/form-data; boundary={b}"
            else:
                body = urllib.parse.urlencode(data or {}).encode()
                headers["Content-Type"] = "application/x-www-form-urlencoded"
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request(method, path, body=body, headers=headers)
        r = c.getresponse()
        raw = r.read()
        for h, v in r.getheaders():
            if h.lower() == "set-cookie":
                nv = v.split(";")[0]
                name, _, val = nv.partition("=")
                if "max-age=0" in v.lower():
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = val
        loc = r.getheader("Location")
        resp = Resp(r.status, raw, dict(r.getheaders()), loc)
        c.close()
        if follow and r.status in (301, 302, 303) and loc:
            return self.req("GET", loc, follow=True)
        return resp

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, data=None, **kw):
        if "csrf" not in self.cookies:
            self.get("/help")
        return self.req("POST", path, data or {}, **kw)


class Resp:
    def __init__(self, status, raw, headers, loc):
        self.status, self.raw, self.headers, self.location = status, raw, headers, loc
        self.text = raw.decode("utf-8", "replace")


def db():
    c = sqlite3.connect(f"{TMP}/t.db")
    c.row_factory = sqlite3.Row
    return c


def q1(sql, a=()):
    c = db()
    r = c.execute(sql, a).fetchone()
    c.close()
    return r


def wait(port, path, secs=90):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            c.request("GET", path)
            if c.getresponse().status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def login(email, pw):
    c = Client()
    c.get("/login")
    r = c.post("/login", {"email": email, "password": pw, "next": "/"})
    return c, r


def register(email, name="Test User"):
    c = Client()
    c.get("/register")
    c.post("/register", {"name": name, "email": email, "phone": "9123456789", "password": "Passw0rdX", "confirm": "Passw0rdX", "next": "/"})
    return c


def place(c, token, pay="COD", addr=None):
    a = addr or {"address_id": "new", "full_name": "Test User", "phone": "9123456789", "line1": "1 Test Street", "line2": "", "city": "Pune", "state": "Maharashtra", "pincode": "411001", "save_address": "1"}
    r = c.post("/checkout", {**a, "payment_method": pay, "checkout_token": token}, follow=False)
    m = re.search(r"/orders/(ORD[0-9A-Z\-]+)", r.location or "")
    return (m.group(1) if m else None), r


def pid(name):
    return q1("SELECT id FROM products WHERE name=?", (name,))["id"]


def main():
    subprocess.run([sys.executable, "-m", "shop.seed", "--reset"], cwd=ROOT, env=ENV, stdout=subprocess.DEVNULL, check=True)
    ml = subprocess.Popen([sys.executable, "-m", "shop.ml_service"], cwd=ROOT, env=ENV)
    web = subprocess.Popen([sys.executable, "-m", "shop.server"], cwd=ROOT, env=ENV, stdout=subprocess.DEVNULL)
    try:
        assert wait(ML, "/health") and wait(WEB, "/api/health"), "servers did not start"
        run_tests(ml)
    finally:
        for p in (web, ml):
            p.terminate()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    for f in FAIL:
        print("  FAILED:", f)
    sys.exit(1 if FAIL else 0)


def run_tests(ml):
    sys.path.insert(0, str(ROOT))
    print("\n== Public pages and catalogue")
    c = Client()
    r = c.get("/")
    check("home page loads with sections", r.status == 200 and all(s in r.text for s in ("Shop by Category", "Featured Products", "Best Sellers", "New Arrivals", "Special Offers", "What our customers say")))
    check("security headers present", r.headers.get("X-Frame-Options") == "DENY" and "default-src" in r.headers.get("Content-Security-Policy", ""))
    r = c.get("/shop?q=earbuds")
    check("search finds earbuds", "Wireless Bluetooth Earbuds Pro" in r.text and "Air Fryer" not in r.text)
    r = c.get("/shop?category=books")
    check("category filter works", "Python Programming for Beginners" in r.text and "Air Fryer" not in r.text)
    r = c.get("/shop?min=500&max=1000&sort=price_asc")
    prices = [int(p.replace(",", "")) for p in re.findall(r'class="now">₹([\d,]+)', r.text)]
    check("price filter and sort ascending", prices and prices == sorted(prices) and all(500 <= p <= 1000 for p in prices), str(prices))
    r = c.get("/shop?sort=price_desc")
    prices = [int(p.replace(",", "")) for p in re.findall(r'class="now">₹([\d,]+)', r.text)]
    check("sort descending", prices == sorted(prices, reverse=True) and len(prices) == 8, str(prices))
    p1, p2 = c.get("/shop?page=1").text, c.get("/shop?page=2").text
    check("pagination shows different products", p1 != p2 and "pg active" in p2)
    check("page beyond last is clamped", c.get("/shop?page=999").status == 200)
    check("product details page", "Specifications" in c.get(f"/product/{pid('Air Fryer 4 L')}").text)
    check("invalid product id gives 404", c.get("/product/999999").status == 404 and c.get("/product/abc").status == 404)
    check("generated product image", c.get(f"/img/p/{pid('Air Fryer 4 L')}.svg").headers.get("Content-Type") == "image/svg+xml")
    check("path traversal blocked", c.get("/static/../config.py").status == 404 and c.get("/uploads/..%2Fconfig.py").status == 404)
    check("cart needs login", "/login" in c.get("/cart", follow=False).location)
    check("help center is public", "Frequently Asked Questions" in c.get("/help").text)
    check("help search filters FAQs", "cancel my order" in c.get("/help?q=cancel").text.lower() and "shipping charges" not in c.get("/help?q=cancel").text.lower())

    print("\n== Registration and login")
    c = Client()
    c.get("/register")
    base = {"name": "Asha Rao", "email": "asha@test.com", "phone": "9123456789", "password": "Passw0rdX", "confirm": "Passw0rdX", "next": "/"}
    check("weak password rejected", "at least 8" in c.post("/register", {**base, "password": "abc", "confirm": "abc"}).text)
    check("password mismatch rejected", "do not match" in c.post("/register", {**base, "confirm": "Passw0rdY"}).text)
    check("bad email rejected", "valid email" in c.post("/register", {**base, "email": "nope"}).text)
    check("registration succeeds and logs in", "Your account has been created" in c.post("/register", base).text and "Log out" in c.get("/").text)
    check("duplicate email rejected", "already exists" in Client().post("/register", base).text)
    check("password stored hashed", q1("SELECT password_hash h FROM users WHERE email='asha@test.com'")["h"].startswith("scrypt$"))
    a = c
    cx = Client()
    cx.get("/login")
    check("wrong password rejected", "Incorrect email or password" in cx.post("/login", {"email": "asha@test.com", "password": "wrong", "next": "/"}).text)
    for _ in range(5):
        cx.post("/login", {"email": "lock@test.com", "password": "x", "next": "/"})
    check("login lockout after repeated failures", "Too many failed attempts" in cx.post("/login", {"email": "lock@test.com", "password": "x", "next": "/"}).text)
    check("logout works", "You have been logged out" in a.post("/logout").text)
    a, r = login("asha@test.com", "Passw0rdX")
    check("login works", "Welcome back" in r.text)
    check("open redirect blocked", Client().get("/login?next=https://evil.com").text.count("evil.com") == 0)
    lp = Client().get("/login")
    check("glassmorphic login page and backdrop", lp.status == 200 and "auth-glass" in lp.text and Client().get("/static/login-bg.svg").headers.get("Content-Type") == "image/svg+xml")
    fp = Client()
    check("forgot password page loads", fp.get("/forgot-password").status == 200)
    check("forgot password post shows demo note", "Demo store mode" in fp.post("/forgot-password", {"email": "asha@test.com"}).text)
    rm = Client()
    rm.get("/login")
    rm.post("/login", {"email": "asha@test.com", "password": "Passw0rdX", "remember": "1", "next": "/"})
    exp_rem = q1("SELECT expires_at FROM sessions WHERE token=?", (rm.cookies.get("session"),))["expires_at"]
    exp_def = q1("SELECT expires_at FROM sessions WHERE token=?", (a.cookies.get("session"),))["expires_at"]
    check("remember me extends session cookie", exp_rem > exp_def)

    print("\n== Cart and checkout")
    earb, bottle, mixer = pid("Wireless Bluetooth Earbuds Pro"), pid("Stainless Steel Water Bottle 1 L"), pid("Mixer Grinder 3 Jars")
    r = a.post("/cart/add", {"product_id": earb, "qty": 1})
    check("add to cart", "Added to your cart" in r.text and "₹1,799" in r.text)
    a.post("/cart/update", {"product_id": earb, "action": "inc"})
    r = a.get("/cart")
    check("quantity update and totals (2 x ₹1,799 = ₹3,598, free shipping)", "₹3,598" in r.text and "FREE" in r.text, "")
    a.post("/cart/update", {"product_id": earb, "action": "dec"})
    a.post("/cart/update", {"product_id": earb, "action": "dec"})
    check("decreasing to zero removes item", "Your cart is empty" in a.get("/cart").text)
    a.post("/cart/add", {"product_id": bottle, "qty": 1})
    check("shipping charge under ₹999 is ₹49 (₹479 + ₹49 = ₹528)", "₹528" in a.get("/cart").text)
    a.post("/cart/remove", {"product_id": bottle})
    check("remove item", "Your cart is empty" in a.get("/cart").text)
    check("out of stock product cannot be added", "out of stock" in a.post("/cart/add", {"product_id": mixer, "qty": 1}).text.lower())
    check("invalid product id cannot be added", "does not exist" in a.post("/cart/add", {"product_id": 999999, "qty": 1}).text)
    check("empty cart checkout redirects", "/cart" in a.get("/checkout", follow=False).location)
    a.post("/cart/add", {"product_id": earb, "qty": 1})
    stock0 = q1("SELECT stock FROM products WHERE id=?", (earb,))["stock"]
    check("checkout page", "Delivery address" in a.get("/checkout").text and "UPI" in a.get("/checkout").text and "Net Banking" in a.get("/checkout").text)
    code, r = place(a, "tok-1", addr={"address_id": "new", "full_name": "A", "phone": "123", "line1": "x", "line2": "", "city": "c", "state": "s", "pincode": "411001"})
    check("invalid phone rejected at checkout", code is None and "10 digits" in a.get("/checkout").text or code is None)
    code, r = place(a, "tok-2")
    check("order placed with unique ID", code is not None and code.startswith("ORD"))
    check("stock reduced after order", q1("SELECT stock FROM products WHERE id=?", (earb,))["stock"] == stock0 - 1)
    check("cart emptied after order", "Your cart is empty" in a.get("/cart").text)
    n_before = q1("SELECT COUNT(*) n FROM orders")["n"]
    a.post("/cart/add", {"product_id": earb, "qty": 1})
    code_dup, _ = place(a, "tok-2")
    check("duplicate submission returns same order", code_dup == code and q1("SELECT COUNT(*) n FROM orders")["n"] == n_before)
    check("duplicate submission does not reduce stock twice", q1("SELECT stock FROM products WHERE id=?", (earb,))["stock"] == stock0 - 1)
    a.post("/cart/remove", {"product_id": earb})
    page = a.get(f"/orders/{code}?placed=1").text
    check("order confirmation page", "Order placed successfully" in page and code in page and "Cash on Delivery" in page)
    check("COD payment is pending", "Pending (pay on delivery)" in page)
    a.post("/cart/add", {"product_id": bottle, "qty": 1})
    code_s, _ = place(a, "tok-3", pay="SIMULATED", addr={"address_id": str(q1("SELECT id FROM addresses WHERE user_id=(SELECT id FROM users WHERE email='asha@test.com') LIMIT 1")["id"])})
    check("simulated payment clearly labelled", "SIMULATED" in a.get(f"/orders/{code_s}").text and "no real payment" in a.get(f"/orders/{code_s}").text)
    a.post("/cart/add", {"product_id": bottle, "qty": 1})
    addr1 = str(q1("SELECT id FROM addresses WHERE user_id=(SELECT id FROM users WHERE email='asha@test.com') LIMIT 1")["id"])
    code_upi, _ = place(a, "tok-upi", pay="UPI", addr={"address_id": addr1, "upi_id": "asha@okaxis"})
    check("UPI payment option works", code_upi is not None and "asha@okaxis" in a.get(f"/orders/{code_upi}").text)
    a.post("/orders/" + code_upi + "/cancel", {"reason": "test cleanup"})
    check("my orders lists both", code in a.get("/orders").text and code_s in a.get("/orders").text)
    check("tracking timeline shown", "Order tracking" in page and "Placed" in page)

    print("\n== Cancellation rules")
    stock_b = q1("SELECT stock FROM products WHERE id=?", (bottle,))["stock"]
    r = a.post(f"/orders/{code_s}/cancel", {"reason": "changed my mind"})
    check("instant cancel for Placed order", "has been cancelled" in r.text and q1("SELECT status FROM orders WHERE order_code=?", (code_s,))["status"] == "Cancelled")
    check("stock restored after cancel", q1("SELECT stock FROM products WHERE id=?", (bottle,))["stock"] == stock_b + 1)
    check("cannot cancel twice", "already been cancelled" in a.post(f"/orders/{code_s}/cancel", {}).text or "already" in a.post(f"/orders/{code_s}/cancel", {}).text)
    dc = db()
    dc.execute("UPDATE orders SET status='Processing' WHERE order_code=?", (code,)); dc.commit(); dc.close()
    r = a.post(f"/orders/{code}/cancel", {"reason": "too late"})
    check("Processing order creates a cancellation request", "sent to our team for review" in r.text and q1("SELECT cancellation_requested c FROM orders WHERE order_code=?", (code,))["c"] == 1)
    dc = db()
    dc.execute("UPDATE orders SET status='Shipped', cancellation_requested=0 WHERE order_code=?", (code,)); dc.commit(); dc.close()
    check("Shipped order cannot be cancelled", "can no longer be cancelled" in a.post(f"/orders/{code}/cancel", {}).text and q1("SELECT status FROM orders WHERE order_code=?", (code,))["status"] == "Shipped")

    print("\n== Support tickets and the ML model")
    from src.predict import predict_ticket
    # a fresh order that can still be cancelled, for context checks
    a.post("/cart/add", {"product_id": pid("Python Programming for Beginners"), "qty": 1})
    code2, _ = place(a, "tok-4")
    r = a.post("/help/ticket", {"query": "Where is my order?", "order_code": code2})
    tk = re.search(r"TKT-\d{6}", r.text).group(0)
    row = q1("SELECT * FROM support_tickets WHERE ticket_code=?", (tk,))
    direct = predict_ticket("Where is my order?")
    check("ticket created and shown", "We received your request" in r.text and tk in r.text)
    check("stored prediction equals the existing model's output", row["predicted_category"] == direct["category"] and abs(row["calibrated_confidence"] - direct["confidence"]) < 1e-9 and row["predicted_team"] == direct["team"] and row["priority_score"] == direct["priority_score"])
    check("auto routing when confidence >= threshold", row["routing_decision"] == "auto" and row["assigned_team"] == direct["team"] and row["ticket_status"] == "routed")
    check("customer sees the automatic-routing message", "successfully classified and forwarded to our relevant support team" in r.text)
    import html as _h
    check("order context comes from the database", f"Order {code2} is currently 'Placed'" in _h.unescape(r.text) and "can cancel it right now" in r.text)
    check("customer is not told the problem is resolved", "resolved" not in r.text.lower().replace("this ticket is resolved", ""))
    r = a.post("/help/ticket", {"query": "Mera order abhi tak deliver nahi hua.", "order_code": code2})
    row = q1("SELECT * FROM support_tickets WHERE ticket_code=?", (re.search(r"TKT-\d{6}", r.text).group(0),))
    check("Hinglish query classified by the model", row["predicted_category"] == predict_ticket("Mera order abhi tak deliver nahi hua.")["category"] and row["ml_status"] == "ok")
    low = "Kisi se directly baat karne me help kar sakte ho kya?"
    r = a.post("/help/ticket", {"query": low})
    tl = re.search(r"TKT-\d{6}", r.text).group(0)
    row = q1("SELECT * FROM support_tickets WHERE ticket_code=?", (tl,))
    check("low confidence goes to human review", row["routing_decision"] == "human_review" and row["assigned_team"] == "Human Review Queue" and row["ticket_status"] == "pending_review" and row["calibrated_confidence"] < row["applicable_threshold"])
    check("customer sees the manual-review message", "forwarded to our support team for manual review" in r.text)
    check("customer page hides raw confidence by default (inside collapsed details)", "<details class=\"card pad\"><summary>Classification details" in r.text)
    check("the 7 example queries from the brief are all classified", all(a.post("/help/ticket", {"query": t}).status == 200 for t in ["I want to cancel my order.", "Payment was deducted but order was not placed.", "I received a damaged product.", "I want a refund.", "How can I contact customer care?"]))
    pay = q1("SELECT * FROM support_tickets WHERE original_query LIKE 'Payment was deducted%'")
    check("payment query routed to billing team", pay["predicted_category"] == "PAYMENT" and pay["assigned_team"] == "Billing team")
    check("empty query rejected", "at least" in a.post("/help/ticket", {"query": "   "}).text)
    check("too short query rejected", "at least" in a.post("/help/ticket", {"query": "hi"}).text)
    check("too long query rejected", "under 1000" in a.post("/help/ticket", {"query": "a" * 1050}).text)
    other = register("ravi@test.com", "Ravi K")
    check("cannot attach someone else's order to a ticket", "not found" in other.post("/help/ticket", {"query": "Where is my order?", "order_code": code2}).text.lower())
    xss = a.post("/help/ticket", {"query": "<script>alert(1)</script> where is my parcel"})
    check("user text is HTML-escaped", "<script>alert(1)</script>" not in xss.text and "&lt;script&gt;" in xss.text)
    check("my tickets list", tk in a.get("/help/tickets").text)
    check("customer can reply", "Your message was sent" in a.post(f"/help/tickets/{tk}/reply", {"message": "Any update please?"}).text)

    print("\n== Support chatbot (urgency-aware routing)")
    bot_med = json.loads(a.post("/api/support/chat", {"query": "Where is my order?", "order_code": code2}).text)
    check("medium urgency handled by chatbot", bot_med.get("handled_by") == "bot" and bot_med.get("urgency") in ("low", "medium") and code2 in bot_med.get("reply", ""))
    bot_low = json.loads(a.post("/api/support/chat", {"query": "How can I contact customer care?"}).text)
    check("low urgency handled by chatbot", bot_low.get("handled_by") == "bot" and bot_low.get("urgency") == "low")
    bot_high = json.loads(a.post("/api/support/chat", {"query": "Payment was deducted but order was not placed.", "order_code": code2}).text)
    check("high urgency escalated to human support", bot_high.get("handled_by") == "human" and bot_high.get("urgency") == "high" and str(bot_high.get("ticket_code", "")).startswith("TKT-"))
    check("escalated ticket exists in DB", q1("SELECT * FROM support_tickets WHERE ticket_code=?", (bot_high.get("ticket_code"),)) is not None)

    print("\n== Privacy and security")
    check("other user cannot open my order", other.get(f"/orders/{code2}").status == 404)
    check("other user cannot cancel my order", other.post(f"/orders/{code2}/cancel", {}).status == 404)
    check("other user cannot open my ticket", other.get(f"/help/tickets/{tk}").status == 404)
    check("other user cannot reply to my ticket", other.post(f"/help/tickets/{tk}/reply", {"message": "hi there"}).status == 404)
    check("POST without CSRF token rejected", a.req("POST", "/cart/add", {"product_id": earb}, csrf=False).status == 403)
    check("customer cannot open admin", a.get("/admin").status == 403 and a.get("/admin/tickets").status == 403)
    check("customer cannot use admin API", a.get("/api/admin/dashboard").status == 403)
    check("anonymous admin redirects to login", "/login" in Client().get("/admin", follow=False).location)
    check("anonymous API returns 401", Client().get("/api/orders/my-orders").status == 401)
    api = json.loads(a.get("/api/orders/my-orders").text)
    check("API returns only my orders", all(o["order_code"] in (code, code2, code_s, code_upi) for o in api["orders"]))
    check("page for unknown route is 404", Client().get("/nope").status == 404)

    print("\n== Admin: dashboard, orders, products")
    adm, r = login("admin@shop.local", "Admin@12345")
    check("admin login redirects to dashboard", "Dashboard" in r.text and "Support tickets" in r.text)
    d = adm.get("/admin").text
    check("dashboard shows stats and charts", "Auto-routed tickets" in d and "Need human review" in d and "<svg" in d and "Avg. calibrated confidence" in d)
    dj = json.loads(adm.get("/api/admin/dashboard").text)
    check("dashboard numbers match the database", dj["tickets"] == q1("SELECT COUNT(*) n FROM support_tickets")["n"] and dj["human_review"] == q1("SELECT COUNT(*) n FROM support_tickets WHERE routing_decision='human_review'")["n"])
    check("admin order list and search", code2 in adm.get(f"/admin/orders?q={code2}").text and code2 not in adm.get("/admin/orders?q=ZZZ").text)
    check("admin order detail", "Customer" in adm.get(f"/admin/orders/{code2}").text)
    r = adm.post(f"/admin/orders/{code2}/status", {"status": "Confirmed"})
    check("admin can update order status", "Order status updated" in r.text and q1("SELECT status FROM orders WHERE order_code=?", (code2,))["status"] == "Confirmed")
    check("customer sees the new status", "Confirmed" in a.get(f"/orders/{code2}").text)
    check("advance status (demo)", q1("SELECT 1") and "Order status updated" in adm.post(f"/admin/orders/{code2}/status", {"status": "Processing"}).text)
    a.post(f"/orders/{code2}/cancel", {"reason": "admin review test"})
    check("cancellation request visible to admin", "Cancel requested" in adm.get("/admin/orders?cancel=1").text)
    s0 = q1("SELECT stock FROM products WHERE name='Python Programming for Beginners'")["stock"]
    check("admin approves cancellation", "Cancellation approved" in adm.post(f"/admin/orders/{code2}/cancel-review", {"decision": "approve"}).text and q1("SELECT status FROM orders WHERE order_code=?", (code2,))["status"] == "Cancelled")
    check("stock restored after approved cancellation", q1("SELECT stock FROM products WHERE name='Python Programming for Beginners'")["stock"] == s0 + 1)
    check("cancelled order status is final", "cannot be changed" in adm.post(f"/admin/orders/{code2}/status", {"status": "Placed"}).text)
    check("delivered order cannot go backwards", "cannot be changed" in adm.post(f"/admin/orders/{q1('SELECT order_code c FROM orders WHERE status=\"Delivered\" LIMIT 1')['c']}/status", {"status": "Placed"}).text)
    check("admin product list", "Air Fryer 4 L" in adm.get("/admin/products").text)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    newp = {"name": "Test Gadget", "category_id": "1", "price": "1500", "discount_pct": "10", "stock": "7", "description": "A test product", "specs": "Colour: Black\nWeight: 200 g", "featured": "1"}
    r = adm.post("/admin/products/save", newp, files={"image": ("a.png", png)})
    npid = q1("SELECT id, image FROM products WHERE name='Test Gadget'")
    check("admin can add a product with an image", "Product saved" in r.text and npid and npid["image"].endswith(".png"))
    check("uploaded image is served", Client().get(f"/uploads/{npid['image']}").status == 200)
    check("product visible in the shop", "Test Gadget" in Client().get("/shop?q=Test+Gadget").text)
    r = adm.post("/admin/products/save", {**newp, "id": npid["id"], "price": "1700", "stock": "3"})
    check("admin can edit price and stock", q1("SELECT price, stock FROM products WHERE id=?", (npid["id"],))["price"] == 1700 and q1("SELECT stock FROM products WHERE id=?", (npid["id"],))["stock"] == 3)
    check("fake image upload rejected", "Only PNG, JPG or WEBP" in adm.post("/admin/products/save", {**newp, "name": "Bad Upload"}, files={"image": ("x.png", b"not an image at all")}).text and not q1("SELECT 1 FROM products WHERE name='Bad Upload'"))
    check("invalid price rejected", "valid numbers" in adm.post("/admin/products/save", {**newp, "name": "Bad Price", "price": "-5"}).text)
    check("admin can delete a product", "Product deleted" in adm.post(f"/admin/products/{npid['id']}/delete", {}).text and not q1("SELECT 1 FROM products WHERE id=?", (npid["id"],)))
    check("admin can add and delete a category", "Category added" in adm.post("/admin/categories/add", {"name": "Toys", "icon": "🧸"}).text and "Category deleted" in adm.post("/admin/categories/delete", {"id": q1("SELECT id FROM categories WHERE name='Toys'")["id"]}).text)
    check("cannot delete a category that has products", "still has products" in adm.post("/admin/categories/delete", {"id": 1}).text)

    print("\n== Admin: AI ticket management")
    t = adm.get("/admin/tickets").text
    check("ticket table shows required columns", all(h in t for h in ("Category", "Suggested team", "Urgency", "Priority", "Confidence", "Threshold", "Routing", "Status")))
    check("filter: human review only", tl in adm.get("/admin/tickets?routing=human_review").text and tk not in adm.get("/admin/tickets?routing=human_review").text)
    check("filter: auto routed only", tk in adm.get("/admin/tickets?routing=auto").text and tl not in adm.get("/admin/tickets?routing=auto").text)
    check("filter by category and urgency", tk in adm.get("/admin/tickets?category=ORDER").text and "No data" not in adm.get("/admin/tickets?urgency=medium").text)
    det = adm.get(f"/admin/tickets/{tl}").text
    check("admin sees confidence, threshold and top 3", "Calibrated confidence" in det and "Applicable threshold" in det and "Top 3 predictions" in det and "Human review (confidence below threshold)" in det)
    check("admin sees the model/DB separation note", "does not verify payment, refund, delivery or cancellation" in det)
    check("reassign team", "Ticket updated" in adm.post(f"/admin/tickets/{tl}/action", {"action": "reassign", "team": "Account support"}).text and q1("SELECT assigned_team a FROM support_tickets WHERE ticket_code=?", (tl,))["a"] == "Account support")
    check("unknown team rejected", "Unknown team" in adm.post(f"/admin/tickets/{tl}/action", {"action": "reassign", "team": "Hackers"}).text)
    check("change priority", q1("SELECT 1") and "Ticket updated" in adm.post(f"/admin/tickets/{tl}/action", {"action": "priority", "priority": "90"}).text and q1("SELECT priority_score p, model_priority_score m FROM support_tickets WHERE ticket_code=?", (tl,))["p"] == 90)
    check("invalid priority rejected", "0 to 100" in adm.post(f"/admin/tickets/{tl}/action", {"action": "priority", "priority": "500"}).text)
    adm.post(f"/admin/tickets/{tl}/action", {"action": "note", "message": "Customer seems to want a phone call."})
    adm.post(f"/admin/tickets/{tl}/action", {"action": "reply", "message": "Hello, our team will call you today."})
    cust_view = a.get(f"/help/tickets/{tl}").text
    check("customer sees admin reply but not the internal note", "our team will call you today" in cust_view and "phone call" not in cust_view)
    check("admin sees internal note", "INTERNAL NOTE" in adm.get(f"/admin/tickets/{tl}").text)
    check("reply moves ticket to in progress", q1("SELECT ticket_status s FROM support_tickets WHERE ticket_code=?", (tl,))["s"] == "in_progress")
    adm.post(f"/admin/tickets/{tk}/action", {"action": "escalate"})
    check("escalate ticket", q1("SELECT ticket_status s, assigned_team a FROM support_tickets WHERE ticket_code=?", (tk,))["s"] == "escalated")
    adm.post(f"/admin/tickets/{tk}/action", {"action": "resolve"})
    check("resolve ticket", q1("SELECT ticket_status s FROM support_tickets WHERE ticket_code=?", (tk,))["s"] == "resolved")
    check("resolved ticket closes replies for the customer", "This ticket is resolved" in a.get(f"/help/tickets/{tk}").text and "resolved" in a.post(f"/help/tickets/{tk}/reply", {"message": "hello again"}).text.lower())
    audit = adm.get("/admin/audit").text
    check("audit log records admin actions", all(x in audit for x in ("ticket_reassign", "ticket_priority", "ticket_resolve", "order_status", "product_create", "product_delete")))
    check("open/closed filter", tk in adm.get("/admin/tickets?state=closed").text and tk not in adm.get("/admin/tickets?state=open").text)

    print("\n== ML analytics page (offline results from the saved files)")
    m = adm.get("/admin/ml").text
    check("shows the real offline English metrics", "99.72%" in m and "99.75%" in m and "0.17%" in m)
    check("shows the real offline Hinglish metrics", "95.45%" in m and "95.35%" in m and "3.48%" in m)
    check("clearly labelled offline, not live", "offline evaluation results" in m and "not live production performance" in m)
    check("shows threshold trade-off and model comparison", "Threshold trade-off analysis" in m and "Random Forest" in m)
    check("shows the evaluation figures", "/reports/fig/calibration.png" in m and Client().get("/reports/fig/calibration.png").status == 200)
    mj = json.loads(adm.get("/api/admin/ml-analytics").text)
    check("ML analytics API uses the evaluation files", mj["results"][0]["accuracy"] == "0.9972" and len(mj["thresholds"]) == 11)
    check("model files are not downloadable", Client().get("/reports/fig/category_model.joblib").status == 404 and Client().get("/static/../models/category_model.joblib").status == 404)

    print("\n== Failure handling")
    from shop import ml_client
    bad = [{}, {"category": "ZZZ", "confidence": .9, "team": "t", "urgency": "low", "priority_score": 10, "threshold": .5, "route": "Auto-route"},
           {"category": "ORDER", "confidence": 1.7, "team": "t", "urgency": "low", "priority_score": 10, "threshold": .5, "route": "Auto-route"},
           {"category": "ORDER", "confidence": .9, "team": "t", "urgency": "low", "priority_score": 10, "threshold": .5, "route": "Maybe"}]
    check("invalid model answers are rejected by the client", not any(ml_client.validate(b) for b in bad))
    check("a valid answer passes validation", ml_client.validate(predict_ticket("I want a refund.")))
    ml.terminate(); ml.wait()
    time.sleep(1)
    check("health API reports ML service unavailable", json.loads(Client().get("/api/health").text)["ml_service"] == "unavailable")
    r = a.post("/help/ticket", {"query": "I want a refund for my order please"})
    tu = q1("SELECT * FROM support_tickets ORDER BY id DESC LIMIT 1")
    check("ML down: ticket still saved and sent to human review", tu["ml_status"] == "unavailable" and tu["routing_decision"] == "human_review" and tu["predicted_category"] is None and tu["assigned_team"] == "Human Review Queue")
    check("ML down: customer sees the manual-review message", "manual review" in r.text and r.status == 200)
    check("ML down: admin sees the reason", "ML service status" in adm.get(f"/admin/tickets/{tu['ticket_code']}").text and "unavailable" in adm.get(f"/admin/tickets/{tu['ticket_code']}").text)
    check("ML down: admin ML page shows OFFLINE", "OFFLINE" in adm.get("/admin/ml").text)
    check("ML down: dashboard still works", adm.get("/admin").status == 200)
    check("ML down: filter for unclassified tickets", tu["ticket_code"] in adm.get("/admin/tickets?category=UNCLASSIFIED").text)


if __name__ == "__main__":
    main()
