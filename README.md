# Confidence-Aware Customer Support Ticket Triage (English + Hinglish)

Predicts the category of a customer support ticket, calibrates the confidence score
(temperature scaling), and sends uncertain tickets to a human using one threshold per category.
Tested on English tickets and on a 154-ticket Hinglish pilot set.

## Project structure
    app/            Streamlit demo + results dashboard
    data/raw/       tickets.csv (Bitext dataset), hinglish_test.csv (Hinglish test set)
    data/processed/ cleaned data and train / val / test splits (created by the scripts)
    models/         trained model, temperature, thresholds (created by the scripts)
    notebooks/      01_explore.ipynb (EDA + cleansing), 02_model.ipynb (features, selection, SVD)
    reports/        results tables and figures
    src/            all pipeline code

## Setup
    python -m venv .venv
    .venv\Scripts\activate          # Windows  (Mac/Linux: source .venv/bin/activate)
    pip install -r requirements.txt

## Data
- `data/raw/tickets.csv`: Bitext customer support dataset (columns flags, instruction, category, intent, response).
  Ticket text = `instruction`, label = `category` (set in `src/config.py`).
- `data/raw/hinglish_test.csv`: 154 Hinglish tickets (14 per category), columns instruction, category.
  Used ONLY for testing, never for training.

## Run (from the project root, in this order)
    python -m src.clean
    python -m src.train
    python -m src.calibrate
    python -m src.thresholds
    python -m src.evaluate
    python -m src.compare
    python -m src.hinglish_report
    python -m streamlit run app/streamlit_app.py

Then open the notebooks in `notebooks/` and use Run All.

## Results (from reports/results.csv)
| | English test (3,611 tickets) | Hinglish pilot (154 tickets) |
|---|---|---|
| Accuracy | 99.72% | 95.45% |
| Macro F1 | 0.9975 | 0.9535 |
| ECE after temperature scaling (T = 0.313) | 0.0017 | 0.0348 |
| Error rate on auto-routed tickets | 0.19% | 3.92% |

Model comparison, feature selection and SVD results are in `reports/model_comparison.csv` and `notebooks/02_model.ipynb`.

## Limitations
- Bitext is template-generated, so English scores are inflated by near-duplicate wording.
- The Hinglish set is small (a pilot test) and was written with an LLM, then checked by hand.
- Urgency and team mapping come from rule tables in `src/priority.py` and `src/team_map.py`, not from the dataset.
- Most Hinglish mistakes (DELIVERY predicted as ORDER) were made with high confidence, so thresholds cannot catch them.

## Rules that keep results honest
- Fit every transformer and the model on the training split only.
- Choose the temperature and thresholds on validation data only; report on test data only.

## Deploy on Vercel
The repo is ready to deploy as is (entry point `api/index.py`, config `vercel.json`, slim `requirements.txt`).

    npm i -g vercel
    vercel            # run inside this folder, accept the defaults (Framework: Other)
    vercel --prod

Or push the folder to GitHub and import it at vercel.com/new.

Notes
- The ML model runs inside the web function (no separate ML service). Local run is unchanged: `python -m shop.run`.
- Vercel's disk is read-only except `/tmp`, so the SQLite database (`shop/data/shop.db`) and uploaded images are copied
  to `/tmp` on each cold start. Orders, tickets, sign-ups and admin uploads made on the live site are NOT permanent
  and can reset. For real use, move the database to a hosted one (Postgres / Turso).
- Optional environment variables (Project Settings -> Environment Variables): `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `DEMO_EMAIL`, `DEMO_PASSWORD`.
- Training / notebooks / Streamlit need `pip install -r requirements-dev.txt`.
