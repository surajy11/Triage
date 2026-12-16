"""Client used by the web app to call the ML service. Validates every answer before it is trusted."""
import json
import urllib.error
import urllib.request

import sys

from .config import ML_URL, ML_TIMEOUT, ROOT, ML_INPROCESS

MAX_TEXT = 2000

ROUTES = {"Auto-route", "Human review"}


def _known_categories():
    try:
        return set(json.load(open(ROOT / "models" / "thresholds.json")).keys())
    except Exception:
        return set()


KNOWN = _known_categories()


def _inproc():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from src import predict as sp                       # existing project code, unchanged
    return sp


def health():
    if ML_INPROCESS:
        try:
            model, T, thresholds, _ = _inproc()._load()
            return {"status": "ok", "model_loaded": True, "categories": [str(c) for c in model.classes_], "temperature": T,
                    "n_features": len(model.steps[0][1].vocabulary_), "thresholds": thresholds}
        except Exception:
            return None
    try:
        with urllib.request.urlopen(ML_URL + "/health", timeout=3) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def validate(res) -> bool:
    try:
        return (isinstance(res, dict) and isinstance(res["category"], str) and (not KNOWN or res["category"] in KNOWN)
                and isinstance(res["confidence"], (int, float)) and 0.0 <= float(res["confidence"]) <= 1.0
                and isinstance(res["team"], str) and isinstance(res["urgency"], str)
                and isinstance(res["priority_score"], (int, float)) and 0 <= res["priority_score"] <= 100
                and isinstance(res["threshold"], (int, float)) and res["route"] in ROUTES)
    except (KeyError, TypeError):
        return False


def predict(text: str):
    """Return (result_dict, 'ok') or (None, 'unavailable' | 'invalid')."""
    if ML_INPROCESS:
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            return None, "invalid"
        try:
            res = json.loads(json.dumps(_inproc().predict_ticket(text.strip())))     # same JSON shape as the ML service
        except (FileNotFoundError, ImportError, OSError):
            return None, "unavailable"
        except Exception:
            return None, "invalid"
        return (res, "ok") if validate(res) else (None, "invalid")
    req = urllib.request.Request(ML_URL + "/predict", data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=ML_TIMEOUT) as r:
            res = json.loads(r.read().decode())
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        return None, "unavailable"
    except Exception:
        return None, "invalid"
    return (res, "ok") if validate(res) else (None, "invalid")
