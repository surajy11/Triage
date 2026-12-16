"""Step 4: one confidence threshold per category.  Run:  python -m src.thresholds"""
import json
import joblib
import numpy as np
import pandas as pd
from src.config import PROCESSED, MODELS, CATEGORY_COL
from src.calibrate import get_logits, apply_temperature

DEFAULT_TARGET = 0.85           # auto-routed tickets of a normal category should be at least this accurate
RISKY_TARGET = 0.95             # stricter target for risky categories
RISKY_CATEGORIES = {"payment", "refund", "cancel"}   # lowercase; categories costly if misrouted (stricter target)
MIN_TICKETS = 20                # a threshold must be backed by at least this many validation tickets
NEVER = 1.01                    # means "never auto-route this category": always send to a human


def find_thresholds(probs, y_idx, classes):
    pred, conf, out = probs.argmax(1), probs.max(1), {}
    for i, c in enumerate(classes):
        target = RISKY_TARGET if str(c).lower() in RISKY_CATEGORIES else DEFAULT_TARGET
        out[str(c)] = NEVER
        for t in np.arange(0.50, 1.00, 0.01):
            m = (pred == i) & (conf >= t)
            if m.sum() >= MIN_TICKETS and (y_idx[m] == i).mean() >= target:
                out[str(c)] = round(float(t), 2)
                break
    return out


def main():
    model = joblib.load(MODELS / "category_model.joblib")
    T = json.load(open(MODELS / "temperature.json"))["T"]
    idx = {c: i for i, c in enumerate(model.classes_)}
    val = pd.read_csv(PROCESSED / "val.csv")                 # thresholds are chosen on VALIDATION data
    y = val[CATEGORY_COL].astype(str).map(idx).to_numpy()
    probs = apply_temperature(get_logits(model, val["clean_text"]), T)
    thr = find_thresholds(probs, y, model.classes_)
    json.dump(thr, open(MODELS / "thresholds.json", "w"), indent=2)
    print("Thresholds (1.01 = always send to a human):")
    for c, t in thr.items():
        print(f"  {c}: {t}")


if __name__ == "__main__":
    main()