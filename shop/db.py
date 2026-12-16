"""SQLite database: schema, connection helper, timestamps and audit log."""
import sqlite3
from datetime import datetime, timezone, timedelta
from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'customer' CHECK(role IN ('customer','admin')), phone TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, slug TEXT NOT NULL UNIQUE, icon TEXT NOT NULL DEFAULT '🛍️');
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, category_id INTEGER REFERENCES categories(id),
  description TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL CHECK(price >= 0),
  discount_pct INTEGER NOT NULL DEFAULT 0 CHECK(discount_pct BETWEEN 0 AND 90),
  stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0), rating REAL NOT NULL DEFAULT 0, review_count INTEGER NOT NULL DEFAULT 0,
  sold_count INTEGER NOT NULL DEFAULT 0, image TEXT, specs TEXT NOT NULL DEFAULT '{}', featured INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  author TEXT NOT NULL, rating INTEGER NOT NULL, comment TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS carts(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS cart_items(
  cart_id INTEGER NOT NULL REFERENCES carts(id) ON DELETE CASCADE, product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  quantity INTEGER NOT NULL CHECK(quantity > 0), PRIMARY KEY(cart_id, product_id));
CREATE TABLE IF NOT EXISTS addresses(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, label TEXT NOT NULL DEFAULT 'Home',
  full_name TEXT NOT NULL, phone TEXT NOT NULL, line1 TEXT NOT NULL, line2 TEXT NOT NULL DEFAULT '', city TEXT NOT NULL,
  state TEXT NOT NULL, pincode TEXT NOT NULL, is_default INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY, order_code TEXT NOT NULL UNIQUE, user_id INTEGER NOT NULL REFERENCES users(id),
  subtotal INTEGER NOT NULL, shipping INTEGER NOT NULL, total INTEGER NOT NULL,
  payment_method TEXT NOT NULL, payment_status TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Placed',
  customer_name TEXT NOT NULL, phone TEXT NOT NULL, address_text TEXT NOT NULL, estimated_delivery TEXT,
  checkout_token TEXT UNIQUE, cancellation_requested INTEGER NOT NULL DEFAULT 0, cancellation_reason TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_items(
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL, name TEXT NOT NULL,
  unit_price INTEGER NOT NULL, discount_pct INTEGER NOT NULL DEFAULT 0, quantity INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS order_status_history(
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS support_tickets(
  id INTEGER PRIMARY KEY, ticket_code TEXT NOT NULL UNIQUE, user_id INTEGER NOT NULL REFERENCES users(id),
  order_id INTEGER REFERENCES orders(id) ON DELETE SET NULL, original_query TEXT NOT NULL,
  predicted_category TEXT, predicted_team TEXT, urgency TEXT, priority_score INTEGER, model_priority_score INTEGER,
  calibrated_confidence REAL, applicable_threshold REAL, top3 TEXT,
  routing_decision TEXT NOT NULL CHECK(routing_decision IN ('auto','human_review')),
  ml_status TEXT NOT NULL DEFAULT 'ok', assigned_team TEXT NOT NULL,
  ticket_status TEXT NOT NULL DEFAULT 'pending_review'
     CHECK(ticket_status IN ('routed','pending_review','in_progress','escalated','resolved')),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS support_replies(
  id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES support_tickets(id) ON DELETE CASCADE,
  author_id INTEGER REFERENCES users(id), author_role TEXT NOT NULL CHECK(author_role IN ('customer','admin')),
  message TEXT NOT NULL, is_internal INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_logs(
  id INTEGER PRIMARY KEY, actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL, actor_name TEXT NOT NULL,
  action TEXT NOT NULL, entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_products_cat ON products(category_id);
CREATE INDEX IF NOT EXISTS ix_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS ix_tickets_user ON support_tickets(user_id);
CREATE INDEX IF NOT EXISTS ix_tickets_route ON support_tickets(routing_decision, ticket_status);
CREATE INDEX IF NOT EXISTS ix_tickets_created ON support_tickets(created_at);
CREATE INDEX IF NOT EXISTS ix_audit_created ON audit_logs(created_at);
"""

IST = timezone(timedelta(hours=5, minutes=30))


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = connect()
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def audit(conn, actor, action: str, entity_type: str, entity_id, details: str = ""):
    """Record an admin/system action. `actor` is a users row (or None for the system)."""
    conn.execute(
        "INSERT INTO audit_logs(actor_id, actor_name, action, entity_type, entity_id, details, created_at) VALUES(?,?,?,?,?,?,?)",
        (actor["id"] if actor else None, actor["name"] if actor else "system", action, entity_type, str(entity_id), details[:500], now()))
