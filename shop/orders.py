"""E-commerce business rules: cart totals, checkout, order status and cancellation. All data comes from the database."""
import random
import sqlite3
from datetime import datetime, timedelta

from .db import now, IST

STATUSES = ["Placed", "Confirmed", "Processing", "Shipped", "Out for Delivery", "Delivered", "Cancelled"]
FLOW = STATUSES[:6]
FINAL = {"Delivered", "Cancelled"}
FREE_SHIPPING_AT = 999
SHIPPING_FEE = 49
DELIVERY_DAYS = 5
PAYMENT_METHODS = {
    "COD": "Cash on Delivery",
    "UPI": "UPI (GPay, PhonePe, Paytm — simulated)",
    "CARD": "Credit / Debit Card (Visa, Mastercard, RuPay — simulated)",
    "NETBANKING": "Net Banking (HDFC, ICICI, SBI, Axis — simulated)",
    "WALLET": "Digital Wallets (Amazon Pay, Paytm — simulated)",
    "SIMULATED": "Online payment (SIMULATED - demo only, no real money is charged)",
}


class OrderError(Exception):
    pass


def final_price(price: int, discount_pct: int) -> int:
    return round(price * (100 - discount_pct) / 100)


def shipping_for(subtotal: int) -> int:
    return 0 if subtotal == 0 or subtotal >= FREE_SHIPPING_AT else SHIPPING_FEE


def get_cart_id(conn, user_id: int) -> int:
    row = conn.execute("SELECT id FROM carts WHERE user_id=?", (user_id,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO carts(user_id) VALUES(?)", (user_id,)).lastrowid


def cart_items(conn, user_id: int):
    return conn.execute(
        """SELECT p.id, p.name, p.price, p.discount_pct, p.stock, p.image, c.icon, ci.quantity
           FROM carts ca JOIN cart_items ci ON ci.cart_id=ca.id JOIN products p ON p.id=ci.product_id
           LEFT JOIN categories c ON c.id=p.category_id WHERE ca.user_id=? ORDER BY p.name""", (user_id,)).fetchall()


def cart_totals(items):
    subtotal = sum(final_price(i["price"], i["discount_pct"]) * i["quantity"] for i in items)
    ship = shipping_for(subtotal)
    return {"subtotal": subtotal, "shipping": ship, "total": subtotal + ship}


def add_to_cart(conn, user_id: int, product_id: int, qty: int):
    p = conn.execute("SELECT id, stock, name FROM products WHERE id=?", (product_id,)).fetchone()
    if not p:
        raise OrderError("That product does not exist.")
    if p["stock"] <= 0:
        raise OrderError(f"{p['name']} is out of stock.")
    cart = get_cart_id(conn, user_id)
    cur = conn.execute("SELECT quantity FROM cart_items WHERE cart_id=? AND product_id=?", (cart, product_id)).fetchone()
    new_qty = min(max(1, qty) + (cur["quantity"] if cur else 0), 10)
    if new_qty > p["stock"]:
        new_qty = p["stock"]
    conn.execute("INSERT INTO cart_items(cart_id, product_id, quantity) VALUES(?,?,?) "
                 "ON CONFLICT(cart_id, product_id) DO UPDATE SET quantity=excluded.quantity", (cart, product_id, new_qty))


def set_cart_qty(conn, user_id: int, product_id: int, qty: int):
    cart = get_cart_id(conn, user_id)
    if qty <= 0:
        conn.execute("DELETE FROM cart_items WHERE cart_id=? AND product_id=?", (cart, product_id))
        return
    p = conn.execute("SELECT stock FROM products WHERE id=?", (product_id,)).fetchone()
    if p:
        conn.execute("UPDATE cart_items SET quantity=? WHERE cart_id=? AND product_id=?",
                     (min(qty, 10, p["stock"]), cart, product_id))


def _new_code(conn) -> str:
    for _ in range(20):
        code = "ORD" + datetime.now(IST).strftime("%y%m%d") + "-" + str(random.randint(1000, 9999))
        if not conn.execute("SELECT 1 FROM orders WHERE order_code=?", (code,)).fetchone():
            return code
    raise OrderError("Could not generate an order ID. Please try again.")


def eta_text() -> str:
    return (datetime.now(IST) + timedelta(days=DELIVERY_DAYS)).strftime("%Y-%m-%d")


def place_order(conn, user, address: dict, payment_method: str, token: str, payment_note: str = ""):
    """Create an order from the user's cart. Safe against double submits (same token returns the same order)."""
    if payment_method not in PAYMENT_METHODS:
        raise OrderError("Please choose a payment method.")
    if token:
        old = conn.execute("SELECT * FROM orders WHERE checkout_token=?", (token,)).fetchone()
        if old:
            if old["user_id"] != user["id"]:
                raise OrderError("Invalid checkout session.")
            return old, False
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        items = cart_items(conn, user["id"])
        if not items:
            raise OrderError("Your cart is empty.")
        for it in items:
            if it["stock"] < it["quantity"]:
                raise OrderError(f"Sorry, only {it['stock']} left in stock for '{it['name']}'. Please update your cart.")
        totals = cart_totals(items)
        code, ts = _new_code(conn), now()
        if payment_method == "COD":
            pay_status = "Pending (pay on delivery)"
        else:
            pay_status = "Paid (simulated - no real payment)" + (f" ({payment_note})" if payment_note else "")
        addr_text = ", ".join(x for x in [address["line1"], address.get("line2", ""), address["city"], address["state"], address["pincode"]] if x)
        oid = conn.execute(
            """INSERT INTO orders(order_code,user_id,subtotal,shipping,total,payment_method,payment_status,status,customer_name,phone,
               address_text,estimated_delivery,checkout_token,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (code, user["id"], totals["subtotal"], totals["shipping"], totals["total"], payment_method, pay_status, "Placed",
             address["full_name"], address["phone"], addr_text, eta_text(), token or None, ts, ts)).lastrowid
        for it in items:
            conn.execute("INSERT INTO order_items(order_id,product_id,name,unit_price,discount_pct,quantity) VALUES(?,?,?,?,?,?)",
                         (oid, it["id"], it["name"], final_price(it["price"], it["discount_pct"]), it["discount_pct"], it["quantity"]))
            n = conn.execute("UPDATE products SET stock=stock-?, sold_count=sold_count+? WHERE id=? AND stock>=?",
                             (it["quantity"], it["quantity"], it["id"], it["quantity"])).rowcount
            if n != 1:
                raise OrderError(f"'{it['name']}' just went out of stock. Please update your cart.")
        conn.execute("DELETE FROM cart_items WHERE cart_id=(SELECT id FROM carts WHERE user_id=?)", (user["id"],))
        conn.execute("INSERT INTO order_status_history(order_id,status,note,created_at) VALUES(?,?,?,?)", (oid, "Placed", "Order placed by customer", ts))
        conn.commit()
    except sqlite3.IntegrityError:                      # two submits with the same token at the same moment
        conn.rollback()
        old = conn.execute("SELECT * FROM orders WHERE checkout_token=?", (token,)).fetchone()
        if old and old["user_id"] == user["id"]:
            return old, False
        raise OrderError("Could not place the order. Please try again.")
    except Exception:
        conn.rollback()
        raise
    return conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), True


def cancel_policy(order) -> dict:
    """How this order may be cancelled, by status. mode: instant | request | pending | blocked | done."""
    s = order["status"]
    if s == "Cancelled":
        return {"mode": "done", "message": "This order has already been cancelled."}
    if order["cancellation_requested"]:
        return {"mode": "pending", "message": "A cancellation request for this order is waiting for review by our team."}
    if s in ("Placed", "Confirmed"):
        return {"mode": "instant", "message": "This order has not been processed yet, so you can cancel it right now."}
    if s == "Processing":
        return {"mode": "request", "message": "This order is being processed. You can send a cancellation request, which our team will review."}
    if s in ("Shipped", "Out for Delivery"):
        return {"mode": "blocked", "message": "This order has already been shipped, so it can no longer be cancelled. You can refuse delivery or raise a return/refund request after it arrives."}
    return {"mode": "blocked", "message": "This order has been delivered and cannot be cancelled."}


def _restock(conn, order_id: int):
    for it in conn.execute("SELECT product_id, quantity FROM order_items WHERE order_id=?", (order_id,)).fetchall():
        if it["product_id"]:
            conn.execute("UPDATE products SET stock=stock+?, sold_count=MAX(0, sold_count-?) WHERE id=?",
                         (it["quantity"], it["quantity"], it["product_id"]))


def _set_status(conn, order_id: int, status: str, note: str):
    ts = now()
    conn.execute("UPDATE orders SET status=?, updated_at=? WHERE id=?", (status, ts, order_id))
    conn.execute("INSERT INTO order_status_history(order_id,status,note,created_at) VALUES(?,?,?,?)", (order_id, status, note, ts))


def do_cancel(conn, order, note: str):
    if order["status"] == "Cancelled":
        raise OrderError("This order is already cancelled.")
    if order["status"] in FINAL:
        raise OrderError("A delivered order cannot be cancelled.")
    _restock(conn, order["id"])
    conn.execute("UPDATE orders SET cancellation_requested=0, payment_status=? WHERE id=?",
                 ("Cancelled - refund (if any) is handled by the billing team" if order["payment_status"].startswith("Paid") else "Cancelled", order["id"]))
    _set_status(conn, order["id"], "Cancelled", note)


def customer_cancel(conn, order, reason: str) -> str:
    """Apply the cancellation policy for a customer. Returns a message for the customer."""
    pol = cancel_policy(order)
    if pol["mode"] == "instant":
        do_cancel(conn, order, "Cancelled by customer" + (f": {reason}" if reason else ""))
        return "Your order has been cancelled."
    if pol["mode"] == "request":
        conn.execute("UPDATE orders SET cancellation_requested=1, cancellation_reason=?, updated_at=? WHERE id=?", (reason or "Not given", now(), order["id"]))
        return "Your cancellation request has been sent to our team for review."
    raise OrderError(pol["message"])


def admin_set_status(conn, order, new_status: str):
    if new_status not in STATUSES:
        raise OrderError("Unknown status.")
    if order["status"] in FINAL:
        raise OrderError(f"The order is already {order['status']} and cannot be changed.")
    if new_status == order["status"]:
        raise OrderError("The order already has that status.")
    if new_status == "Cancelled":
        do_cancel(conn, order, "Cancelled by admin")
    else:
        conn.execute("UPDATE orders SET cancellation_requested=0 WHERE id=?", (order["id"],)) if new_status in ("Shipped", "Out for Delivery", "Delivered") else None
        _set_status(conn, order["id"], new_status, "Status updated by admin")
        if new_status == "Delivered" and order["payment_method"] == "COD":
            conn.execute("UPDATE orders SET payment_status='Paid (cash collected on delivery)' WHERE id=?", (order["id"],))


def next_status(order):
    s = order["status"]
    return FLOW[FLOW.index(s) + 1] if s in FLOW[:-1] else None


def review_cancellation(conn, order, approve: bool):
    if not order["cancellation_requested"]:
        raise OrderError("There is no pending cancellation request for this order.")
    if approve:
        do_cancel(conn, order, "Cancellation request approved by admin")
    else:
        conn.execute("UPDATE orders SET cancellation_requested=0, updated_at=? WHERE id=?", (now(), order["id"]))
        conn.execute("INSERT INTO order_status_history(order_id,status,note,created_at) VALUES(?,?,?,?)",
                     (order["id"], order["status"], "Cancellation request declined by admin", now()))
