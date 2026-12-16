"""Step 6: compare models on the English test set and the Hinglish test set.
Run:  python -m src.compare                 (TF-IDF + Logistic Regression vs Random Forest)
      python -m src.compare --embeddings    (also adds sentence embeddings; needs sentence-transformers)
Output: reports/model_comparison.csv"""
import sys
import time
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.pipeline import make_pipeline
from src.config import PROCESSED, FIGURES, CATEGORY_COL, RANDOM_STATE
from src.features import build_tfidf, embed_texts
from src.calibrate import ece


def load(name):
    df = pd.read_csv(PROCESSED / name)
    return df["clean_text"].tolist(), df[CATEGORY_COL].astype(str).to_numpy()


def score(model_name, proba_fn, classes, sets, seconds, rows):
    idx = {c: i for i, c in enumerate(classes)}
    for ds, (X, y) in sets.items():
        keep = np.array([c in idx for c in y])
        p = proba_fn(X)[keep]
        yi = np.array([idx[c] for c in y[keep]])
        pred = p.argmax(1)
        rows.append({"model": model_name, "dataset": ds, "accuracy": accuracy_score(yi, pred),
                     "macro_f1": f1_score(yi, pred, average="macro"), "ece_uncalibrated": ece(p, yi),
                     "train_seconds": round(seconds, 1)})


def main():
    tr = pd.read_csv(PROCESSED / "train.csv")
    Xtr, ytr = tr["clean_text"].tolist(), tr[CATEGORY_COL].astype(str).to_numpy()
    sets = {"english_test": load("test.csv")}
    if (PROCESSED / "hinglish_clean.csv").exists():
        sets["hinglish_test"] = load("hinglish_clean.csv")
    rows = []

    models = {
        "TF-IDF + Logistic Regression": make_pipeline(
            build_tfidf(), LogisticRegression(max_iter=2000, class_weight="balanced")),
        "TF-IDF + Random Forest": make_pipeline(
            build_tfidf(), RandomForestClassifier(n_estimators=200, n_jobs=-1, class_weight="balanced",
                                                  random_state=RANDOM_STATE)),
    }
    for name, model in models.items():
        print(f"Training {name} ...")
        t0 = time.time(); model.fit(Xtr, ytr); secs = time.time() - t0
        score(name, model.predict_proba, model.classes_, sets, secs, rows)

    if "--embeddings" in sys.argv:
        print("Embedding texts (first run downloads the model) ...")
        t0 = time.time()
        clf = LogisticRegression(max_iter=2000, class_weight="balanced").fit(embed_texts(Xtr), ytr)
        secs = time.time() - t0
        score("Sentence embeddings + Logistic Regression", lambda X: clf.predict_proba(embed_texts(X)),
              clf.classes_, sets, secs, rows)

    out = pd.DataFrame(rows).round(4)
    FIGURES.parent.mkdir(exist_ok=True)
    try:
        out.to_csv(FIGURES.parent / "model_comparison.csv", index=False)
    except PermissionError:
        out.to_csv(FIGURES.parent / "model_comparison_new.csv", index=False)
        print("model_comparison.csv is open in another program; saved as model_comparison_new.csv")
    print(out.to_string(index=False))
    print("\nNote: ece_uncalibrated uses each model's raw probabilities. The temperature-scaled "
          "Logistic Regression result is in reports/results.csv.")


if __name__ == "__main__":
    main()
