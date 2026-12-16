"""Create the database and demo data.   python -m shop.seed [--demo-tickets] [--reset]
Creates: categories, 40 products, SAMPLE reviews, an admin account, a demo customer with demo orders (made through the real order code)."""
import json
import sys

from . import orders, security, support
from .catalog import CATEGORIES, P, SAMPLE_REVIEWS
from .config import ADMIN_EMAIL, ADMIN_PASSWORD, DEMO_EMAIL, DEMO_PASSWORD, DB_PATH
from .db import connect, init_db, now, audit

DEMO_QUERIES = [
    ("Where is my order?", 0), ("Mera order abhi tak deliver nahi hua.", 1), ("I want to cancel my order.", 0),
    ("Payment was deducted but order was not placed.", None), ("I received a damaged product.", 2), ("I want a refund.", 3),
    ("How can I contact customer care?", None), ("Kisi se directly baat karne me help kar sakte ho kya?", None),
    ("Mujhe apna invoice chahiye", 3), ("Delivery me kitna time lagega?", 1), ("How do I change my shipping address?", 0),
    ("I want to reset my account password", None), ("Mera refund kab milega?", 3), ("I want to leave a review about the app", None)]


def seed(conn):
    if conn.execute("SELECT COUNT(*) c FROM categories").fetchone()["c"]:
        return False
    ts = now()
    for name, slug, icon in CATEGORIES:
        conn.execute("INSERT INTO categories(name,slug,icon) VALUES(?,?,?)", (name, slug, icon))
    cat = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM categories")}
    for name, slug, desc, price, disc, stock, rating, rc, sold, feat, specs in P:
        conn.execute("INSERT INTO products(name,category_id,description,price,discount_pct,stock,rating,review_count,sold_count,featured,specs,created_at) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (name, cat[slug], desc, price, disc, stock, rating, rc, sold, feat, json.dumps(specs), ts))
    pid = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM products")}
    for pname, author, rating, comment in SAMPLE_REVIEWS:
        conn.execute("INSERT INTO reviews(product_id,author,rating,comment,created_at) VALUES(?,?,?,?,?)", (pid[pname], author, rating, comment, ts))
    conn.execute("INSERT INTO users(name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)", ("Store Admin", ADMIN_EMAIL, security.hash_password(ADMIN_PASSWORD), "admin", ts))
    conn.execute("INSERT INTO users(name,email,password_hash,role,phone,created_at) VALUES(?,?,?,?,?,?)", ("Demo Customer", DEMO_EMAIL, security.hash_password(DEMO_PASSWORD), "customer", "9876543210", ts))
    conn.commit()
    return True


def seed_demo_orders(conn):
    user = conn.execute("SELECT * FROM users WHERE email=?", (DEMO_EMAIL,)).fetchone()
    admin = conn.execute("SELECT * FROM users WHERE role='admin' LIMIT 1").fetchone()
    if not user or conn.execute("SELECT 1 FROM orders WHERE user_id=?", (user["id"],)).fetchone():
        return
    conn.execute("INSERT INTO addresses(user_id,label,full_name,phone,line1,city,state,pincode,is_default) VALUES(?,?,?,?,?,?,?,?,1)",
                 (user["id"], "Home", "Demo Customer", "9876543210", "12, MG Road", "Bengaluru", "Karnataka", "560001"))
    addr = {"full_name": "Demo Customer", "phone": "9876543210", "line1": "12, MG Road", "line2": "", "city": "Bengaluru", "state": "Karnataka", "pincode": "560001"}
    pid = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM products")}
    plans = [(["Wireless Bluetooth Earbuds Pro", "Shockproof Phone Case"], "COD", 0), (["Stainless Steel Water Bottle 1 L"], "SIMULATED", 2),
             (["Laptop Backpack 15.6 inch", "USB-C Fast Charger 20 W"], "SIMULATED", 3), (["Python Programming for Beginners"], "COD", 5)]
    for i, (names, pay, advance) in enumerate(plans):
        for n in names:
            orders.add_to_cart(conn, user["id"], pid[n], 1)
        order, _ = orders.place_order(conn, user, addr, pay, f"seed-{i}")
        for _ in range(advance):
            order = conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
            orders.admin_set_status(conn, order, orders.next_status(order))
        conn.commit()
    audit(conn, admin, "seed", "orders", "demo", "Demo orders created")
    conn.commit()


def seed_demo_tickets(conn):
    """Send realistic example queries through the REAL ML service so the admin dashboard has data."""
    user = conn.execute("SELECT * FROM users WHERE email=?", (DEMO_EMAIL,)).fetchone()
    my_orders = conn.execute("SELECT id FROM orders WHERE user_id=? ORDER BY id", (user["id"],)).fetchall()
    n = 0
    for text, idx in DEMO_QUERIES:
        oid = my_orders[idx]["id"] if idx is not None and idx < len(my_orders) else None
        t = support.create_ticket(conn, user, text, oid)
        n += 1
        if t["ml_status"] != "ok":
            print("  ML service not reachable - ticket saved for human review without a prediction.")
    conn.commit()
    return n


def main():
    if "--reset" in sys.argv and DB_PATH.exists():
        DB_PATH.unlink()
    init_db()
    conn = connect()
    created = seed(conn)
    seed_demo_orders(conn)
    print("Database ready:", DB_PATH, "(new data created)" if created else "(already had data)")
    if "--demo-tickets" in sys.argv:
        print(f"Created {seed_demo_tickets(conn)} demo tickets through the ML service.")
    conn.close()
    print(f"Admin login: {ADMIN_EMAIL} / {ADMIN_PASSWORD}   |   Demo customer: {DEMO_EMAIL} / {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
