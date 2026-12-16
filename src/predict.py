"""Triage one ticket using the trained, calibrated model."""
import json
from functools import lru_cache
import joblib
from src.config import MODELS
from src.clean import clean_text
from src.calibrate import get_logits, apply_temperature
from src.priority import derive_urgency, priority_score
from src.team_map import get_team


@lru_cache(maxsize=1)
def _load():
    model = joblib.load(MODELS / "category_model.joblib")
    T = json.load(open(MODELS / "temperature.json"))["T"]
    thresholds = json.load(open(MODELS / "thresholds.json"))
    up = MODELS / "urgency_model.joblib"
    return model, T, thresholds, (joblib.load(up) if up.exists() else None)


def predict_ticket(text: str) -> dict:
    model, T, thresholds, urgency_model = _load()
    cleaned = clean_text(text)
    probs = apply_temperature(get_logits(model, [cleaned]), T)[0]
    i = int(probs.argmax())
    category, confidence = str(model.classes_[i]), float(probs[i])
    urgency = str(urgency_model.predict([cleaned])[0]) if urgency_model else derive_urgency(category)
    route = "Auto-route" if confidence >= thresholds.get(category, 1.01) else "Human review"
    top3 = sorted(zip(map(str, model.classes_), probs), key=lambda x: -x[1])[:3]
    return {"category": category, "confidence": confidence, "urgency": urgency,
            "team": get_team(category), "priority_score": priority_score(urgency, text),
            "route": route, "threshold": thresholds.get(category, 1.01),
            "top3": [(c, float(p)) for c, p in top3]}


if __name__ == "__main__":
    print(predict_ticket("Mera payment deduct ho gaya par order show nahi kar raha"))
