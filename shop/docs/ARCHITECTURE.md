# Architecture report

## 1. What the uploaded ZIP contained (inspected before building)
- **Language and tools:** Python. scikit-learn, pandas, joblib, matplotlib, seaborn, streamlit. No existing web backend, frontend or database.
- **ML pipeline:** `src/clean.py` (cleaning, Hinglish spelling normalisation), `src/features.py` (TF-IDF), `src/train.py`, `src/calibrate.py` (temperature scaling), `src/thresholds.py`, `src/predict.py`, `src/priority.py` (urgency rule table and priority score), `src/team_map.py`.
- **Artifacts:** `models/category_model.joblib` (TF-IDF + Logistic Regression pipeline, 4,638 features), `models/temperature.json` (T = 0.313), `models/thresholds.json`.
- **Exact 11 categories:** ACCOUNT, CANCEL, CONTACT, DELIVERY, FEEDBACK, INVOICE, ORDER, PAYMENT, REFUND, SHIPPING, SUBSCRIPTION.
- **Prediction interface:** `predict_ticket(text)` returns category, confidence (calibrated), urgency, team, priority_score, route ("Auto-route" or "Human review"), threshold, top3.
- **Evaluation files used by the analytics page:** `reports/results.csv`, `threshold_sweep.csv`, `model_comparison.csv`, `hinglish_errors.csv`, `reports/figures/*.png`, `data/processed/train.csv` (class counts only).
- **Existing Streamlit demo (`app/streamlit_app.py`) is untouched.**

## 2. Design
```
Browser ──HTTP──▶ Web application (shop.server, port 8000)
                    ├─ customer.py   pages: shop, cart, checkout, orders, account
                    ├─ help_center.py  Help Center, ticket pages
                    ├─ admin.py      dashboard, tickets, orders, products, ML analytics
                    ├─ api.py        read-only JSON API
                    ├─ orders.py / support.py   business rules
                    └─ SQLite database (shop/data/shop.db)
                                   │ POST /predict (JSON, validated)
                                   ▼
                 ML service (shop.ml_service, port 8001)
                    └─ existing project code: src.predict.predict_ticket
                          └─ models/*.joblib, temperature.json, thresholds.json
Admin ML analytics page ──reads──▶ reports/*.csv, reports/figures/*.png (offline results)
```
See `architecture.svg` for the diagram.

## 3. Key decisions
- **ML as a separate REST service.** The website never contains classification logic. It sends text to `POST /predict`, validates the answer (known category, confidence between 0 and 1, valid route) and stores it. If the service is down or the answer is invalid, the ticket goes to human review without a prediction.
- **Routing uses the existing decision.** `predict_ticket` already compares the calibrated confidence with the category threshold. The website uses its `route` value unchanged.
- **Model versus database.** Order status, cancellation eligibility and payment status come only from the database (`orders.py`, `support.order_context`).
- **Stack change.** Requested: React, Express, FastAPI, MongoDB. Used: Python standard library web server, server-rendered HTML, SQLite. Reason: those packages could not be installed or run where this was built, so they could not be tested. Collections map to SQLite tables (see `DATABASE.md`). Because the ML service speaks REST, a React frontend or a FastAPI/Express layer could be added later without changing the model.
