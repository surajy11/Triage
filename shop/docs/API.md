# API reference

All JSON endpoints are on the web app (default http://127.0.0.1:8000). Authenticated endpoints use the session cookie set at login. Errors return `{"error": "..."}` with the HTTP status.
Web forms (POST) additionally require the CSRF token that the pages include.

## Public
| Method | Path | Description |
|---|---|---|
| GET | /api/health | `{"web":"ok","ml_service":"ok"|"unavailable"}` |
| GET | /api/products?q=&limit= | Product list (max 100) |
| GET | /api/products/{id} | One product, 404 if missing |

## Customer (login required, 401 otherwise)
| GET | /api/orders/my-orders | Only the logged-in customer's orders |
| GET | /api/support/tickets/my-tickets | Only the customer's tickets |

## Admin (admin role required, 403 for customers)
| GET | /api/admin/dashboard | Counts, charts data (tickets by category and urgency, routing split, order status, daily and monthly trend) |
| GET | /api/admin/ml-analytics | Offline evaluation tables read from `reports/` plus live ticket statistics |

## Main web routes
Customer: `/`, `/shop`, `/categories`, `/product/{id}`, `/cart`, `/cart/add|update|remove` (POST), `/checkout` (GET, POST), `/orders`, `/orders/{code}`, `/orders/{code}/cancel` (POST), `/account`, `/login`, `/register`, `/logout` (POST), `/help`, `/help/ticket` (POST), `/help/tickets`, `/help/tickets/{code}`, `/help/tickets/{code}/reply` (POST).
Admin: `/admin`, `/admin/tickets`, `/admin/tickets/{code}` and `/action` (POST), `/admin/orders`, `/admin/orders/{code}`, `/status` and `/cancel-review` (POST), `/admin/products` (+ `/new`, `/{id}/edit`, `/save`, `/{id}/delete`), `/admin/categories`, `/admin/ml`, `/admin/audit`.

## ML service (default http://127.0.0.1:8001, local only)
`POST /predict` with `{"text": "Where is my order?"}` returns the output of the existing `predict_ticket`:
```json
{"category": "ORDER", "confidence": 0.93, "urgency": "medium", "team": "Order management team",
 "priority_score": 50, "route": "Auto-route", "threshold": 0.5, "top3": [["ORDER", 0.93], ["DELIVERY", 0.03], ["ACCOUNT", 0.03]]}
```
`GET /health` returns `{"status":"ok","model_loaded":true,"categories":[...],"temperature":0.313,"n_features":4638,"thresholds":{...}}`.
Errors: 400 for empty, too long (over 2000 characters) or invalid input; 500 if prediction fails.
