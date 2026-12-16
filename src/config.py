"""Paths and column names. Edit the column names to match YOUR dataset."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
MODELS = ROOT / "models"
FIGURES = ROOT / "reports" / "figures"

RAW_FILE = RAW / "tickets.csv"              # your main English dataset
HINGLISH_FILE = RAW / "hinglish_test.csv"   # your Hinglish test set (never used for training)

TEXT_COL = "instruction"          # column with the ticket text
CATEGORY_COL = "category"  # column with the category label
URGENCY_COL = "urgency"    # optional: if your data has no urgency column, the rule table in priority.py is used

RANDOM_STATE = 42
