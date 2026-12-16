"""Per-category results and error list for the Hinglish test set.  Run:  python -m src.hinglish_report
Prints precision/recall per category and saves reports/hinglish_errors.csv (wrong predictions with confidence)."""
import json
import joblib
import pandas as pd
from sklearn.metrics import classification_report
from src.config import PROCESSED, MODELS, FIGURES, CATEGORY_COL, TEXT_COL
from src.calibrate import get_logits, apply_temperature


def main():
    model = joblib.load(MODELS / "category_model.joblib")
    T = json.load(open(MODELS / "temperature.json"))["T"]
    thresholds = json.load(open(MODELS / "thresholds.json"))
    df = pd.read_csv(PROCESSED / "hinglish_clean.csv")
    probs = apply_temperature(get_logits(model, df["clean_text"]), T)
    df["predicted"] = [str(model.classes_[i]) for i in probs.argmax(1)]
    df["confidence"] = probs.max(1).round(3)
    df["routed"] = ["Auto-route" if c >= thresholds.get(p, 1.01) else "Human review"
                    for c, p in zip(df["confidence"], df["predicted"])]
    print(classification_report(df[CATEGORY_COL].astype(str), df["predicted"], zero_division=0))
    wrong = df[df[CATEGORY_COL].astype(str) != df["predicted"]]
    cols = [TEXT_COL, CATEGORY_COL, "predicted", "confidence", "routed"]
    print(f"Wrong predictions: {len(wrong)} of {len(df)}")
    print(wrong[cols].to_string(index=False))
    try:
        wrong[cols].to_csv(FIGURES.parent / "hinglish_errors.csv", index=False)
    except PermissionError:
        wrong[cols].to_csv(FIGURES.parent / "hinglish_errors_new.csv", index=False)
        print("hinglish_errors.csv is locked; saved as hinglish_errors_new.csv")


if __name__ == "__main__":
    main()
