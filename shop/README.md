# ShopSphere: E-commerce store with AI support triage

A complete demo e-commerce website whose **Help & Support** is powered by your existing
**Confidence-Aware Support Ticket Triage** model (TF-IDF + Logistic Regression, temperature scaling T = 0.313,
category thresholds, team mapping). Your ML code in `src/` and the trained files in `models/` are **not modified or retrained**.

## What is inside
| Customer website | Admin dashboard |
|---|---|
| Home, Shop (search, category, price filters, sorting, pagination), product details, cart, checkout (Cash on Delivery or **simulated** online payment), accounts and saved addresses, My Orders, tracking, cancellation rules, Help Center with FAQs, ticket submission (English or Hinglish), My Support Tickets | Overview with charts, products (add, edit, delete, image upload, stock, prices), categories, orders (status updates, cancellation requests), **AI ticket management** (filters, reassign, priority, internal notes, replies, resolve, escalate), **ML analytics**, audit log |

## Quick start (Windows PowerShell, from your project folder, the one that contains `src`, `models` and `shop`)
```
python -m shop.run
```
Then open **http://127.0.0.1:8000** (use this exact address). This starts the ML service (port 8001) and the website (port 8000).
The database is created automatically on the first run.

| Role | Email | Password |
|---|---|---|
| Admin 
| customer

Change the admin password: copy `shop/.env.example` to `shop/.env`, edit `ADMIN_PASSWORD`, delete `shop/data/shop.db`, and start again.

**Optional: fill the admin dashboard with demo tickets** (these go through your real model). Start the app once, stop it, then:
```
python -m shop.ml_service        (in a second terminal, leave it running)
python -m shop.seed --demo-tickets
```
`python -m shop.seed --reset` deletes and rebuilds the database.

## Requirements
Nothing new to install. The website uses only the Python standard library plus the packages your ML project already needs (scikit-learn, joblib, numpy, scipy). Python 3.12 was used.

## Run the tests
```
python -m shop.tests.e2e
```
This starts the real ML service and web server on test ports with a temporary database and runs 138 checks (customer flow, admin flow, security, failures). Last result: **138 passed, 0 failed**.

## The main workflow (acceptance test)
1. Log in as the customer (or register) → browse → add to cart → checkout → note the order ID.
2. **Help & Support** → choose the order → write a query, e.g. "Where is my order?" or "Mera order abhi tak deliver nahi hua." → Submit.
3. The ticket page shows category, team, urgency, priority and the routing message. Order facts come from the database.
4. Log in as admin → **Support tickets** → open the ticket → see prediction, confidence, threshold → reassign, reply, resolve.
5. The customer opens **My Support Tickets** and sees the reply.
Try `Kisi se directly baat karne me help kar sakte ho kya?`: its confidence (about 34%) is below the threshold, so it goes to **human review**.

## Important notes and honest limits
- **Technology choice.** You asked for React, Express, FastAPI and MongoDB. I could not install or run those in the environment I built this in, so I could not test them. I built the application with the Python standard library, SQLite and server-rendered pages instead, so everything is tested and runs with one command. The ML service is still a separate process with a REST `POST /predict`, and the website talks to it over HTTP. See `docs/ARCHITECTURE.md`.
- **Not viewed in a browser.** I tested every page through HTTP and checked the HTML structure, but I could not look at the pages in a real browser. Please check the layout visually and tell me what to adjust.
- **The model classifies, the database decides.** The model only predicts the category of the text. Order status, cancellation eligibility and payment information come from the database. Nothing says a refund or cancellation is confirmed because of a prediction.
- **Model behaviour you may be asked about.** "I want to cancel my order" is classified ORDER, because in the Bitext data the `cancel_order` intent belongs to the ORDER category (the CANCEL category only covers cancellation fees). "I received a damaged product" has no matching category in the model, so it is sent to ORDER with high confidence. Some Hinglish DELIVERY tickets are predicted as ORDER, sometimes with high confidence.
- **Thresholds.** All 11 category thresholds in `models/thresholds.json` are 0.50, so only very uncertain tickets go to human review.
- **If the ML service is down or returns an invalid answer,** the ticket is still saved and goes to the human review queue with no prediction.
- **Demo content.** Products, prices, ratings and reviews are sample data; product pictures are generated illustrations; payment and courier tracking are simulated and clearly labelled.
- **Security.** Passwords are hashed with scrypt; sessions, CSRF tokens, ownership checks, role checks, input validation, upload validation and security headers are implemented. This is a college demo server: for real use, put it behind HTTPS with a production web server.
- **Evaluation numbers** on the ML analytics page are read from `reports/*.csv` and are labelled offline results, not live performance.

## Files
`run.py` starts everything · `ml_service.py` ML REST service · `ml_client.py` validated client · `support.py` ticket and routing logic · `orders.py` cart, checkout, cancellation rules ·
`customer.py`, `help_center.py`, `admin.py`, `api.py` pages and API · `core.py` mini web framework · `views.py` HTML and charts · `db.py` schema · `seed.py` demo data · `tests/e2e.py` tests.
