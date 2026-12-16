"""Step 3: temperature scaling + ECE.  Run:  python -m src.calibrate"""
import json
import joblib
import numpy as np
try:                                   # only needed to produce reports/figures, not for prediction
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:                    # e.g. on Vercel (slim runtime)
    pd = plt = None
from scipy.optimize import minimize_scalar
from scipy.special import softmax, log_softmax
from src.config import PROCESSED, MODELS, FIGURES, CATEGORY_COL


def get_logits(model, texts):
    """Raw scores (logits) from a scikit-learn pipeline."""
    z = model.decision_function(texts)
    if z.ndim == 1:                      # two-class case
        z = np.column_stack([-z / 2, z / 2])
    return z


def fit_temperature(logits, y_idx) -> float:
    """Find T that minimises the negative log-likelihood on validation data."""
    def nll(T):
        return -log_softmax(logits / T, axis=1)[np.arange(len(y_idx)), y_idx].mean()
    return float(minimize_scalar(nll, bounds=(0.05, 10), method="bounded").x)


def apply_temperature(logits, T):
    return softmax(logits / T, axis=1)


def ece(probs, y_idx, bins=10) -> float:
    """Expected Calibration Error: weighted gap between confidence and accuracy per bin."""
    conf, pred = probs.max(1), probs.argmax(1)
    edges, total = np.linspace(0, 1, bins + 1), 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            total += m.mean() * abs((pred[m] == y_idx[m]).mean() - conf[m].mean())
    return float(total)


def _bins(probs, y_idx, bins=10, min_count=20):
    """(mean confidence, accuracy, count) for each confidence bin that has enough tickets."""
    conf, pred = probs.max(1), probs.argmax(1)
    edges, out = np.linspace(0, 1, bins + 1), []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.sum() >= min_count:
            out.append((conf[m].mean(), (pred[m] == y_idx[m]).mean(), int(m.sum())))
    return out


def reliability_plot(datasets, path):
    """datasets: list of (title, probs_before, probs_after, y_idx, min_count_per_bin).
    Left: calibration curve. Right: histogram of confidence scores (log scale)."""
    fig, axes = plt.subplots(len(datasets), 2, figsize=(11, 4.6 * len(datasets)), squeeze=False)
    for row, (title, before, after, y, minc) in enumerate(datasets):
        ax = axes[row, 0]
        ax.plot([0, 1], [0, 1], "k--", label="Perfect calibration")
        for probs, label, color in [(before, "Before", "tab:blue"), (after, "After temperature scaling", "tab:orange")]:
            pts = _bins(probs, y, min_count=minc)
            if pts:
                xs, ys, ns = zip(*pts)
                ax.plot(xs, ys, marker="o", color=color, label=f"{label} ({sum(ns)} of {len(y)} tickets)")
        ax.set_xlim(0, 1.02); ax.set_ylim(0, 1.05)
        ax.set_xlabel("Confidence"); ax.set_ylabel("Accuracy")
        ax.set_title(f"{title}: calibration curve (bins with at least {minc} tickets)", fontsize=10)
        ax.legend(fontsize=8, loc="lower right")
        ax2 = axes[row, 1]
        ax2.hist(before.max(1), bins=20, range=(0, 1), alpha=0.6, label="Before", color="tab:blue")
        ax2.hist(after.max(1), bins=20, range=(0, 1), alpha=0.6, label="After temperature scaling", color="tab:orange")
        ax2.set_yscale("log"); ax2.set_xlabel("Confidence"); ax2.set_ylabel("Tickets (log scale)")
        ax2.set_title(f"{title}: how confident the model is", fontsize=10); ax2.legend(fontsize=8)
    plt.tight_layout(); plt.savefig(path, dpi=150); plt.close()


def main():
    FIGURES.mkdir(parents=True, exist_ok=True)
    model = joblib.load(MODELS / "category_model.joblib")
    idx = {str(c): i for i, c in enumerate(model.classes_)}
    val, test = pd.read_csv(PROCESSED / "val.csv"), pd.read_csv(PROCESSED / "test.csv")
    yv = val[CATEGORY_COL].astype(str).map(idx).to_numpy()
    yt = test[CATEGORY_COL].astype(str).map(idx).to_numpy()

    T = fit_temperature(get_logits(model, val["clean_text"]), yv)          # fit on VALIDATION (English)
    lt = get_logits(model, test["clean_text"])
    before, after = softmax(lt, axis=1), apply_temperature(lt, T)
    e0, e1 = ece(before, yt), ece(after, yt)                                # measure on TEST
    print(f"Temperature T = {T:.3f}\nEnglish test ECE before = {e0:.4f}   after = {e1:.4f}")
    saved = {"T": T, "ece_before": e0, "ece_after": e1}
    datasets = [("English test", before, after, yt, 20)]

    hpath = PROCESSED / "hinglish_clean.csv"
    if hpath.exists():
        h = pd.read_csv(hpath)
        h = h[h[CATEGORY_COL].astype(str).isin(idx)]
        yh = h[CATEGORY_COL].astype(str).map(idx).to_numpy()
        lh = get_logits(model, h["clean_text"])
        hb, ha = softmax(lh, axis=1), apply_temperature(lh, T)
        h0, h1 = ece(hb, yh), ece(ha, yh)
        print(f"Hinglish test ECE before = {h0:.4f}   after = {h1:.4f}   (T fitted on English validation data)")
        saved.update({"ece_hinglish_before": h0, "ece_hinglish_after": h1})
        datasets.append(("Hinglish test", hb, ha, yh, 5))

    json.dump(saved, open(MODELS / "temperature.json", "w"), indent=2)
    reliability_plot(datasets, FIGURES / "calibration.png")


if __name__ == "__main__":
    main()