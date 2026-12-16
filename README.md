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

## Deploy on Vercel with MongoDB Atlas

1. **Atlas:** create a free cluster. Under *Database Access* add a database user. Under *Network Access*
   add `0.0.0.0/0` (Vercel has no fixed IP, so use a long password). Under *Connect -> Drivers* copy the connection string.
2. **GitHub:** push this folder to a repository (keep it private; `shop/data/shop.db` contains account data).
3. **Vercel:** import the repository at vercel.com/new (Framework: Other) and add these Environment Variables:

| Name | Value |
|---|---|
| `MONGODB_URI` | `mongodb+srv://USER:PASSWORD@cluster.../?retryWrites=true&w=majority` |
| `ADMIN_PASSWORD` | your own, 8+ characters with letters and numbers |
| `ADMIN_EMAIL` | optional, default `admin@shop.local` |
| `DEMO_PASSWORD` | recommended, replaces the public default |

4. Deploy, then open `/api/health`. It should show `"storage": "mongodb-atlas"`.

**How data is stored.** The app still runs its queries on SQLite. Atlas keeps the permanent copy: the whole database
compressed in `shopsphere.state`, and admin image uploads in `shopsphere.uploads`. You will not see separate
products/orders collections. Changes are saved one at a time, which suits a demo or college project, not heavy traffic.

**Reset the live data:** delete the `shopsphere` database in Atlas and redeploy.
`ADMIN_EMAIL`, `ADMIN_PASSWORD` and `DEMO_PASSWORD` are applied only when Atlas is empty.

Local run is unchanged: `python -m shop.run`. Training, notebooks and Streamlit need `pip install -r requirements-dev.txt`.
