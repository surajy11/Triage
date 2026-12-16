"""ML prediction service (separate process).  POST /predict  and  GET /health.
It wraps the EXISTING project code (src.predict.predict_ticket): same preprocessing, TF-IDF + Logistic Regression,
temperature scaling and category thresholds. Nothing is retrained or re-implemented here.
Run:  python -m shop.ml_service"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import ROOT, ML_HOST, ML_PORT

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.predict import predict_ticket, _load          # existing project code, unchanged

MAX_TEXT = 2000


def model_info() -> dict:
    model, T, thresholds, _ = _load()
    return {"status": "ok", "model_loaded": True, "categories": [str(c) for c in model.classes_],
            "temperature": T, "n_features": len(model.steps[0][1].vocabulary_), "thresholds": thresholds}


class Handler(BaseHTTPRequestHandler):
    server_version = "TriageML/1.0"

    def _send(self, status, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            try:
                self._send(200, model_info())
            except Exception as e:                       # model files missing, etc.
                self._send(503, {"status": "error", "detail": str(e)[:200]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/predict":
            return self._send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n <= 0 or n > 20000:
                return self._send(400, {"error": "invalid body size"})
            data = json.loads(self.rfile.read(n).decode("utf-8"))
            text = data.get("text") if isinstance(data, dict) else None
            if not isinstance(text, str) or not text.strip():
                return self._send(400, {"error": "'text' must be a non-empty string"})
            if len(text) > MAX_TEXT:
                return self._send(400, {"error": f"text longer than {MAX_TEXT} characters"})
            self._send(200, predict_ticket(text.strip()))
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid JSON"})
        except Exception as e:
            self._send(500, {"error": "prediction failed", "detail": str(e)[:200]})

    def log_message(self, fmt, *args):
        pass


def main():
    model_info()                                        # load the model once at start-up (fails early if files are missing)
    srv = ThreadingHTTPServer((ML_HOST, ML_PORT), Handler)
    print(f"[ML service] ready on http://{ML_HOST}:{ML_PORT}  (POST /predict, GET /health)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
