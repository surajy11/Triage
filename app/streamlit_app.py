"""Demo + dashboard.  Run from the project root:  streamlit run app/streamlit_app.py"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st
from src.predict import predict_ticket

st.set_page_config(page_title="Ticket Triage", layout="wide")
st.title("Confidence-Aware Support Ticket Triage")
tab1, tab2 = st.tabs(["Triage a ticket", "Results"])

with tab1:
    text = st.text_area("Paste a support ticket (English or Hinglish)", height=120,
                        placeholder="Mera payment deduct ho gaya par order show nahi kar raha")
    if st.button("Triage") and text.strip():
        try:
            r = predict_ticket(text)
        except FileNotFoundError:
            st.error("Model files not found. Run the steps in the README first (clean, train, calibrate, thresholds).")
        else:
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Category", r["category"]); c2.metric("Urgency", r["urgency"].title())
            c3.metric("Team", r["team"]); c4.metric("Priority score", r["priority_score"])
            st.metric("Calibrated confidence", f"{r['confidence']:.0%}")
            msg = (f"{r['route']} (threshold {r['threshold']:.2f})" if r["threshold"] <= 1
                   else f"{r['route']} (this category is always reviewed)")
            (st.success if r["route"] == "Auto-route" else st.warning)(msg)
            st.caption("Top 3: " + ", ".join(f"{c} {p:.0%}" for c, p in r["top3"]))

with tab2:
    for name, label in [("results.csv", "Test results"), ("threshold_sweep.csv", "Threshold trade-off")]:
        p = ROOT / "reports" / name
        if p.exists():
            st.subheader(label); st.dataframe(pd.read_csv(p), width="stretch")
    for name in ("calibration.png", "confusion_matrix.png"):
        p = ROOT / "reports" / "figures" / name
        if p.exists():
            st.image(str(p), width=700)
