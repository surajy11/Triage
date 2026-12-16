"""Vercel entry point. Adapts the existing standard-library web app (shop/core.py) to WSGI.
Local development is unchanged:  python -m shop.run
"""
import shutil
import sys
from email.message import Message
from http import HTTPStatus
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shop import core, customer, help_center, api as _api, admin   # noqa: F401,E402  (importing registers the routes)
from shop.config import DB_PATH, UPLOAD_DIR, SHOP_DIR              # noqa: E402
from shop.db import init_db, connect                               # noqa: E402
from shop.seed import seed, seed_demo_orders                       # noqa: E402


def _bootstrap():
    """Vercel only lets us write to /tmp: copy the bundled database and uploaded images there once per cold start."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    bundled_db = SHOP_DIR / "data" / "shop.db"
    if not DB_PATH.exists() and bundled_db.exists():
        shutil.copyfile(bundled_db, DB_PATH)
    bundled_uploads = SHOP_DIR / "uploads"
    if bundled_uploads.is_dir():
        for f in bundled_uploads.iterdir():
            if f.is_file() and not (UPLOAD_DIR / f.name).exists():
                shutil.copyfile(f, UPLOAD_DIR / f.name)
    init_db()
    conn = connect()
    if seed(conn):                                   # empty database -> sample products, admin and demo customer
        seed_demo_orders(conn)
    conn.close()


_bootstrap()


class _Handler:
    """Looks like http.server's handler to core.dispatch(): .path, .headers, .rfile."""

    def __init__(self, environ):
        self.path = environ.get("RAW_URI") or (environ.get("PATH_INFO", "/") + ("?" + environ["QUERY_STRING"] if environ.get("QUERY_STRING") else ""))
        if "?" not in self.path and environ.get("QUERY_STRING"):
            self.path += "?" + environ["QUERY_STRING"]
        self.headers = Message()
        for k, v in environ.items():
            if k.startswith("HTTP_"):
                self.headers[k[5:].replace("_", "-").title()] = v
        if environ.get("CONTENT_TYPE"):
            self.headers["Content-Type"] = environ["CONTENT_TYPE"]
        if environ.get("CONTENT_LENGTH"):
            self.headers["Content-Length"] = environ["CONTENT_LENGTH"]
        self.rfile = environ.get("wsgi.input") or BytesIO()


def app(environ, start_response):
    from urllib.parse import quote
    method = environ.get("REQUEST_METHOD", "GET").upper()
    if method == "HEAD":
        method = "GET"
    if method not in ("GET", "POST"):
        body = b"Method not allowed"
        start_response("405 Method Not Allowed", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
        return [body]
    resp = core.dispatch(_Handler(environ), method)
    secure = "; Secure" if environ.get("HTTP_X_FORWARDED_PROTO", "https") == "https" else ""
    headers = list(resp.headers) + list(core.SECURITY_HEADERS)
    for name, value, max_age, httponly in getattr(resp, "cookies", []):
        c = f"{name}={quote(value)}; Path=/; SameSite=Lax{secure}"
        if max_age is not None:
            c += f"; Max-Age={max_age}"
        if httponly:
            c += "; HttpOnly"
        headers.append(("Set-Cookie", c))
    headers.append(("Content-Length", str(len(resp.body))))
    start_response(f"{resp.status} {HTTPStatus(resp.status).phrase}", headers)
    return [resp.body]
