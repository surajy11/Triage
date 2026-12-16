"""Read-only JSON API (session cookie auth). Documented in docs/API.md."""
from . import atlas, ml_client
from .core import route, json_response, HTTPError


def _rows(cur):
    return [dict(r) for r in cur]


@route("GET", r"/api/health")
def health(req):
    ml = ml_client.health()
    return json_response({"web": "ok", "ml_service": "ok" if ml and ml.get("status") == "ok" else "unavailable",
                          "storage": "mongodb-atlas" if atlas.ENABLED else "local"})


@route("GET", r"/api/products")
def products(req):
    q, limit = req.query.get("q", ""), min(max(req.qint("limit", 20) or 20, 1), 100)
    cur = req.conn.execute("SELECT id,name,price,discount_pct,stock,rating,category_id FROM products WHERE name LIKE ? ORDER BY id LIMIT ?", (f"%{q}%", limit))
    return json_response({"products": _rows(cur)})


@route("GET", r"/api/products/(?P<id>\d+)")
def product(req):
    r = req.conn.execute("SELECT id,name,description,price,discount_pct,stock,rating,review_count,specs FROM products WHERE id=?", (int(req.params["id"]),)).fetchone()
    if not r:
        raise HTTPError(404, "product not found")
    return json_response(dict(r))


@route("GET", r"/api/orders/my-orders", auth="user")
def my_orders(req):
    return json_response({"orders": _rows(req.conn.execute(
        "SELECT order_code,status,total,payment_method,payment_status,estimated_delivery,created_at FROM orders WHERE user_id=? ORDER BY id DESC", (req.user["id"],)))})


@route("GET", r"/api/support/tickets/my-tickets", auth="user")
def my_tickets(req):
    return json_response({"tickets": _rows(req.conn.execute(
        "SELECT ticket_code,original_query,predicted_category,assigned_team,urgency,priority_score,routing_decision,ticket_status,created_at FROM support_tickets WHERE user_id=? ORDER BY id DESC", (req.user["id"],)))})


@route("GET", r"/api/admin/dashboard", auth="admin")
def admin_dashboard(req):
    from .admin import dashboard_stats
    return json_response(dashboard_stats(req.conn))


@route("GET", r"/api/admin/ml-analytics", auth="admin")
def admin_ml(req):
    from .admin import ml_data
    return json_response(ml_data(req.conn))
