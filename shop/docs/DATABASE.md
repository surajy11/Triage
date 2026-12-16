# Database structure (SQLite, file `shop/data/shop.db`)

Your brief listed MongoDB collections. The equivalent tables are:

| Collection | Table(s) | Notes |
|---|---|---|
| Users | `users`, `sessions` | role is `customer` or `admin`; passwords are scrypt hashes; sessions are server-side tokens |
| Products | `products`, `reviews` | stock, price, discount, specs (JSON text), image file name; reviews are sample data |
| Categories | `categories` | name, slug, icon |
| Carts | `carts`, `cart_items` | one cart per user |
| Orders | `orders`, `order_items`, `order_status_history` | item prices are stored as a snapshot; the history table feeds the tracking timeline |
| SupportTickets | `support_tickets` | see fields below |
| SupportReplies | `support_replies` | `is_internal=1` marks admin notes hidden from customers |
| Addresses | `addresses` | saved delivery addresses |
| AuditLogs | `audit_logs` | actor, action, entity, details, time |

## support_tickets
`ticket_code` (TKT-123456), `user_id`, `order_id` (optional), `original_query`, `predicted_category`, `predicted_team`, `urgency`,
`priority_score` (current, admin can change), `model_priority_score` (original), `calibrated_confidence`, `applicable_threshold`, `top3` (JSON),
`routing_decision` (`auto` or `human_review`), `ml_status` (`ok`, `unavailable`, `invalid`), `assigned_team`,
`ticket_status` (`routed`, `pending_review`, `in_progress`, `escalated`, `resolved`), `created_at`, `updated_at`.
Prediction fields are empty when the ML service was unavailable.

## Relationships and integrity
Foreign keys are enabled. Deleting a product keeps old orders (item rows keep the name and price). Unique: email, order code, ticket code, checkout token (prevents duplicate orders).
Indexes: products by category, orders and tickets by user, tickets by routing/status/date, audit log by date.
Order status values: Placed, Confirmed, Processing, Shipped, Out for Delivery, Delivered, Cancelled.
