"""Settings. Values come from environment variables or shop/.env (copy .env.example to .env)."""
import os
from pathlib import Path
from urllib.parse import urlparse

SHOP_DIR = Path(__file__).resolve().parent
ROOT = SHOP_DIR.parent                      # the existing ML project (src/, models/, reports/)


def _load_env():
    p = SHOP_DIR / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()
ON_VERCEL = bool(os.environ.get("VERCEL"))
# Vercel's file system is read-only except /tmp, so the database and uploads live there (see api/index.py).
_TMP = Path("/tmp/shopsphere")
DB_PATH = Path(os.environ.get("SHOP_DB_PATH", (_TMP / "shop.db") if ON_VERCEL else SHOP_DIR / "data" / "shop.db"))
UPLOAD_DIR = Path(os.environ.get("SHOP_UPLOAD_DIR", (_TMP / "uploads") if ON_VERCEL else SHOP_DIR / "uploads"))
STATIC_DIR = SHOP_DIR / "static"
REPORTS_DIR = ROOT / "reports"
WEB_HOST = os.environ.get("SHOP_HOST", "127.0.0.1")
WEB_PORT = int(os.environ.get("SHOP_PORT", "8000"))
ML_URL = os.environ.get("ML_SERVICE_URL", "http://127.0.0.1:8001")
_u = urlparse(ML_URL)
ML_HOST, ML_PORT = _u.hostname or "127.0.0.1", _u.port or 8001
# On Vercel there is no second process, so the model runs inside the web function.
ML_INPROCESS = ON_VERCEL or os.environ.get("ML_INPROCESS") == "1"
ML_TIMEOUT = float(os.environ.get("ML_TIMEOUT", "8"))
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@shop.local")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@12345")
DEMO_EMAIL = os.environ.get("DEMO_EMAIL", "demo@shop.local")
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo@12345")
SESSION_HOURS = 12
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_BODY_BYTES = 3 * 1024 * 1024
STORE_NAME = "ShopSphere"
