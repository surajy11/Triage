"""Start everything with one command:   python -m shop.run
 - the ML prediction service (your existing model) on ML_SERVICE_URL (default http://127.0.0.1:8001)
 - the web application on http://127.0.0.1:8000"""
import subprocess
import sys
import time

from . import ml_client
from .config import ROOT, WEB_HOST, WEB_PORT, ML_URL


def main():
    ml = subprocess.Popen([sys.executable, "-m", "shop.ml_service"], cwd=str(ROOT))
    try:
        print("Starting the ML service (loading the model)...", flush=True)
        for _ in range(60):
            if ml.poll() is not None:
                print("The ML service stopped. Check that models/category_model.joblib, temperature.json and thresholds.json exist.")
                return
            if ml_client.health():
                break
            time.sleep(1)
        else:
            print("The ML service did not become ready in 60 seconds. The website will still start; support tickets will go to human review.")
        print(f"\n  Store:  http://{WEB_HOST}:{WEB_PORT}\n  Admin:  http://{WEB_HOST}:{WEB_PORT}/admin\n  ML:     {ML_URL}/health\n  Press Ctrl+C to stop.\n", flush=True)
        from .server import main as web_main
        web_main()
    finally:
        ml.terminate()


if __name__ == "__main__":
    main()
