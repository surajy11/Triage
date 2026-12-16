"""Vercel entry point. Adapts the existing standard-library web app (shop/core.py) to WSGI.
Local development is unchanged:  python -m shop.run
"""
import shutil
import sys
import traceback
from email.message import Message
from http import HTTPStatus
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shop import atlas, core, customer, help_center, api as _api, admin   # noqa: F401,E402  (importing registers the routes)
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


def _original_path(url):
    """Vercel may pass the rewrite target (/api/index) instead of the visitor's address,
    so vercel.json sends the real path in ?__path= and it is restored here."""
    query = urlparse(url).query
    pairs = parse_qsl(query, keep_blank_values=True)
    real = [v for k, v in pairs if k == "__path"]
    if not real:
        return url
    rest = urlencode([(k, v) for k, v in pairs if k != "__path"])
    return "/" + quote(real[0].lstrip("/")) + ("?" + rest if rest else "")


class _Handler:
    """Looks like http.server's handler to core.dispatch(): .path, .headers, .rfile."""

    def __init__(self, environ):
        self.path = environ.get("RAW_URI") or (environ.get("PATH_INFO", "/") + ("?" + environ["QUERY_STRING"] if environ.get("QUERY_STRING") else ""))
        if "?" not in self.path and environ.get("QUERY_STRING"):
            self.path += "?" + environ["QUERY_STRING"]
        self.path = _original_path(self.path)
        self.headers = Message()
        for k, v in environ.items():
            if k.startswith("HTTP_"):
                self.headers[k[5:].replace("_", "-").title()] = v
        if environ.get("CONTENT_TYPE"):
            self.headers["Content-Type"] = environ["CONTENT_TYPE"]
        if environ.get("CONTENT_LENGTH"):
            self.headers["Content-Length"] = environ["CONTENT_LENGTH"]
        self.rfile = environ.get("wsgi.input") or BytesIO()


def _plain(start_response, status, text):
    body = text.encode()
    start_response(status, [("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body)))])
    return [body]


def _dispatch(handler, method):
    """Run one request, keeping the local database in step with MongoDB Atlas."""
    path = unquote(urlparse(handler.path).path)
    if not atlas.ENABLED or path.startswith(("/static/", "/reports/fig/")):
        return core.dispatch(handler, method)
    if path.startswith("/uploads/"):
        atlas.fetch_upload(path[9:])
        return core.dispatch(handler, method)
    if method == "GET":
        atlas.refresh()
        return core.dispatch(handler, method)
    with atlas.write():
        return core.dispatch(handler, method)


def app(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET").upper()
    if method == "HEAD":
        method = "GET"
    if method not in ("GET", "POST"):
        body = b"Method not allowed"
        start_response("405 Method Not Allowed", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
        return [body]
    try:
        resp = _dispatch(_Handler(environ), method)
    except atlas.Busy:
        return _plain(start_response, "503 Service Unavailable", "The store is busy. Please try again in a few seconds.")
    except Exception:
        traceback.print_exc(file=sys.stderr)              # details appear in Vercel -> Logs
        return _plain(start_response, "503 Service Unavailable",
                      "Database is not reachable or not set up. Check the Vercel logs, MONGODB_URI, ADMIN_PASSWORD and Atlas Network Access.")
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