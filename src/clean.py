"""Step 1: clean the raw CSV files.  Run:  python -m src.clean"""
from __future__ import annotations
import re
try:                                   # pandas is only needed by the training pipeline, not by prediction
    import pandas as pd
except ImportError:                    # e.g. on Vercel (slim runtime)
    pd = None
from src.config import (RAW_FILE, HINGLISH_FILE, PROCESSED, TEXT_COL, CATEGORY_COL)

# Spelling variants -> one standard form. Grow this list by reading your Hinglish tickets.
VARIANTS = {"nhi": "nahi", "nahee": "nahi", "nahin": "nahi", "kr": "kar", "hn": "haan",
            "pls": "please", "plz": "please"}
URL_RE = re.compile(r"https?://\S+|www\.\S+")


def clean_text(text) -> str:
    """Lowercase, remove links and symbols, normalise Hinglish spellings."""
    text = URL_RE.sub(" ", str(text).lower())
    text = re.sub(r"[^a-z0-9\u0900-\u097F\s']", " ", text)   # keep letters, digits, Devanagari
    return " ".join(VARIANTS.get(w, w) for w in text.split())


def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    for col in (TEXT_COL, CATEGORY_COL):
        if col not in df.columns:
            raise KeyError(f"Column '{col}' not found. Columns are: {list(df.columns)}. Edit src/config.py.")
    n0 = len(df)
    df = df.dropna(subset=[TEXT_COL, CATEGORY_COL]).copy()
    df[CATEGORY_COL] = df[CATEGORY_COL].astype(str).str.strip()
    df["clean_text"] = df[TEXT_COL].map(clean_text)
    df = df[df["clean_text"].str.len() > 0]
    n1 = len(df)
    df = df.drop_duplicates(subset=["clean_text"]).reset_index(drop=True)
    print(f"  rows: {n0} -> {n1} after dropping empty -> {len(df)} after removing duplicates")
    return df


def main():
    PROCESSED.mkdir(parents=True, exist_ok=True)
    for src, dst in [(RAW_FILE, PROCESSED / "clean.csv"), (HINGLISH_FILE, PROCESSED / "hinglish_clean.csv")]:
        if not src.exists():
            print(f"Skipping {src.name}: file not found in data/raw/")
            continue
        print(f"Cleaning {src.name}")
        df = clean_dataframe(pd.read_csv(src))
        df.to_csv(dst, index=False)
        print("  class counts:\n" + df[CATEGORY_COL].value_counts().to_string())


if __name__ == "__main__":
    main()
