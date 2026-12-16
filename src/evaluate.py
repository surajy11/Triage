"""Step 5: final results on the English test set and the Hinglish test set.  Run:  python -m src.evaluate"""
import json
import joblib
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.metrics import accuracy_score, f1_score, classification_report, ConfusionMatrixDisplay
from src.config import PROCESSED, MODELS, FIGURES, CATEGORY_COL
from src.calibrate import get_logits, apply_temperature, ece


def route_metrics(probs, y_idx, classes, thresholds):
    """Automation rate, error rate on auto-routed tickets, and human escalation rate."""
    pred, conf = probs.argmax(1), probs.max(1)
    thr = np.array([thresholds.get(str(classes[p]), 1.01) for p in pred])
    auto = conf >= thr
    err = 1 - (pred[auto] == y_idx[auto]).mean() if auto.any() else float("nan")
    return {"automation_rate": auto.mean(), "error_rate_auto": err, "escalation_rate": 1 - auto.mean()}


def main():
    FIGURES.mkdir(parents=True, exist_ok=True)
    model = joblib.load(MODELS / "category_model.joblib")
    T = json.load(open(MODELS / "temperature.json"))["T"]
    thresholds = json.load(open(MODELS / "thresholds.json"))
    classes = list(model.classes_)
    idx = {str(c): i for i, c in enumerate(classes)}
    rows, sweep = [], []
    for name, path in [("english_test", PROCESSED / "test.csv"), ("hinglish_test", PROCESSED / "hinglish_clean.csv")]:
        if not path.exists():
            print(f"Skipping {name}: {path.name} not found"); continue
        df = pd.read_csv(path)
        known = df[CATEGORY_COL].astype(str).isin(idx)
        if (~known).any():
            print(f"  {name}: dropping {(~known).sum()} rows whose category is not in the training data")
        df = df[known]
        y = df[CATEGORY_COL].astype(str).map(idx).to_numpy()
        probs = apply_temperature(get_logits(model, df["clean_text"]), T)
        pred = probs.argmax(1)
        row = {"dataset": name, "n": len(df), "accuracy": accuracy_score(y, pred),
               "macro_f1": f1_score(y, pred, average="macro"), "ece": ece(probs, y)}
        row.update(route_metrics(probs, y, classes, thresholds))
        rows.append(row)
        for level in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95):                # same threshold for every category
            m = route_metrics(probs, y, classes, {str(c): level for c in classes})
            sweep.append({"dataset": name, "threshold": level, **m})
        if name == "english_test":
            print(classification_report(y, pred, labels=list(range(len(classes))),
                                        target_names=[str(c) for c in classes], zero_division=0))
            fig, ax = plt.subplots(figsize=(7, 7))
            ConfusionMatrixDisplay.from_predictions(y, pred, labels=list(range(len(classes))),
                                                    display_labels=[str(c) for c in classes],
                                                    xticks_rotation=45, ax=ax, colorbar=False)
            plt.tight_layout(); plt.savefig(FIGURES / "confusion_matrix.png", dpi=150); plt.close()
    pd.DataFrame(rows).round(4).to_csv(FIGURES.parent / "results.csv", index=False)
    pd.DataFrame(sweep).round(4).to_csv(FIGURES.parent / "threshold_sweep.csv", index=False)
    print(pd.DataFrame(rows).round(3).to_string(index=False))
    print("\nThreshold sweep:\n" + pd.DataFrame(sweep).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
