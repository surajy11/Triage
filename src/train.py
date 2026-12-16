"""Step 2: split the data and train the baseline models.  Run:  python -m src.train"""
import joblib
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from src.config import PROCESSED, MODELS, CATEGORY_COL, URGENCY_COL, RANDOM_STATE
from src.features import build_tfidf


def make_model():
    return make_pipeline(build_tfidf(), LogisticRegression(max_iter=2000, class_weight="balanced"))


def split(df):
    """70% train / 15% validation / 15% test, keeping class proportions."""
    train, rest = train_test_split(df, test_size=0.30, stratify=df[CATEGORY_COL], random_state=RANDOM_STATE)
    val, test = train_test_split(rest, test_size=0.50, stratify=rest[CATEGORY_COL], random_state=RANDOM_STATE)
    return train, val, test


def main():
    MODELS.mkdir(exist_ok=True)
    df = pd.read_csv(PROCESSED / "clean.csv")
    train, val, test = split(df)
    for name, part in [("train", train), ("val", val), ("test", test)]:
        part.to_csv(PROCESSED / f"{name}.csv", index=False)
    print(f"train={len(train)}  val={len(val)}  test={len(test)}")

    targets = {"category": CATEGORY_COL}
    if URGENCY_COL in df.columns:
        targets["urgency"] = URGENCY_COL
    else:
        print("No urgency column found: urgency will come from the rule table in src/priority.py")
    for name, col in targets.items():
        model = make_model().fit(train["clean_text"], train[col])
        f1 = f1_score(val[col], model.predict(val["clean_text"]), average="macro")
        print(f"{name}: validation macro F1 = {f1:.3f}")
        joblib.dump(model, MODELS / f"{name}_model.joblib")


if __name__ == "__main__":
    main()
