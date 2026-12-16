"""Tiny web framework on the standard library: routing, sessions, CSRF, flash messages, static files, security headers."""
import json
import mimetypes
import re
import sys
import traceback
from datetime import datetime, timezone, timedelta
from email.parser import BytesParser
from email.policy import default as email_policy
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote, unquote

from . import db, security
from .config import STATIC_DIR, UPLOAD_DIR, REPORTS_DIR, MAX_BODY_BYTES, SESSION_HOURS

ROUTES = []


class HTTPError(Exception):
    def __init__(self, status: int, message: str = ""):
        super().__init__(message)
        self.status, self.message = status, message


class Response:
    def __init__(self, status=200, body=b"", headers=None):
        self.status, self.body, self.headers = status, body, headers or []


def route(method: str, pattern: str, auth=None):
    """auth: None (public) | 'user' (login needed) | 'admin' (admin role needed)."""
    rx = re.compile("^" + pattern + "$")

    def deco(fn):
        ROUTES.append((method, rx, fn, auth))
        return fn
    return deco


def html_response(body: str, status=200):
    return Response(status, body.encode("utf-8"), [("Content-Type", "text/html; charset=utf-8")])


def json_response(obj, status=200):
    return Response(status, json.dumps(obj, default=str).encode("utf-8"), [("Content-Type", "application/json")])


def redirect(url: str, flash=None):
    r = Response(303, b"", [("Location", url)])
    if flash:
        r.flash = flash
    return r


def safe_next(url: str) -> str:
    """Only allow redirects to paths on this site."""
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url and "\n" not in url and "\r" not in url:
        return url
    return "/"


class Request:
    def __init__(self, handler, method: str):
        self.handler, self.method = handler, method
        u = urlparse(handler.path)
        self.path = unquote(u.path)
        self.query = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        self.headers = handler.headers
        self.cookies = {}
        for part in (handler.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                self.cookies[k] = unquote(v)
        self.form, self.files, self.params = {}, {}, {}
        self.out_cookies = []
        self._conn = None
        self._user = False
        self.csrf_cookie = self.cookies.get("csrf", "")
        self.csrf = self.csrf_cookie or security.new_token(16)
        if not self.csrf_cookie:
            self.out_cookies.append(("csrf", self.csrf, None, False))
        self.flash = None
        if self.cookies.get("flash") and "|" in self.cookies["flash"]:
            kind, msg = self.cookies["flash"].split("|", 1)
            self.flash = (kind if kind in ("ok", "error", "info") else "info", msg[:300])
            self.out_cookies.append(("flash", "", 0, True))
        self._cart_count = None

    # ---- database / user ----
    @property
    def conn(self):
        if self._conn is None:
            self._conn = db.connect()
        return self._conn

    @property
    def user(self):
        if self._user is False:
            self._user = None
            tok = self.cookies.get("session")
            if tok:
                self._user = self.conn.execute(
                    "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires_at>?", (tok, db.now())).fetchone()
        return self._user

    @property
    def cart_count(self) -> int:
        if self._cart_count is None:
            self._cart_count = 0
            if self.user:
                r = self.conn.execute("SELECT COALESCE(SUM(ci.quantity),0) n FROM carts c JOIN cart_items ci ON ci.cart_id=c.id WHERE c.user_id=?", (self.user["id"],)).fetchone()
                self._cart_count = r["n"]
        return self._cart_count

    def login(self, user, remember: bool = False) -> Response:
        tok = security.new_token()
        hours = 24 * 30 if remember else SESSION_HOURS
        exp = (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute("DELETE FROM sessions WHERE expires_at<?", (db.now(),))
        self.conn.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES(?,?,?)", (tok, user["id"], exp))
        self.conn.commit()
        self.out_cookies.append(("session", tok, hours * 3600, True))

    def logout(self):
        tok = self.cookies.get("session")
        if tok:
            self.conn.execute("DELETE FROM sessions WHERE token=?", (tok,))
            self.conn.commit()
        self.out_cookies.append(("session", "", 0, True))

    # ---- body parsing ----
    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY_BYTES:
            raise HTTPError(413, "The request is too large.")
        raw = self.handler.rfile.read(n) if n else b""
        ctype = self.headers.get("Content-Type", "")
        if ctype.startswith("application/x-www-form-urlencoded"):
            self.form = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True).items()}
        elif ctype.startswith("multipart/form-data"):
            msg = BytesParser(policy=email_policy).parsebytes(b"Content-Type: " + ctype.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + raw)
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                fn = part.get_filename()
                data = part.get_payload(decode=True) or b""
                if not name:
                    continue
                if fn is not None:
                    self.files[name] = (fn, data)
                else:
                    self.form[name] = data.decode("utf-8", "replace")

    def f(self, name: str, default: str = "", maxlen: int = 2000) -> str:
        return str(self.form.get(name, default)).strip()[:maxlen]

    def fint(self, name: str, default=None):
        try:
            return int(str(self.form.get(name, "")).strip())
        except ValueError:
            return default

    def qint(self, name: str, default=None):
        try:
            return int(str(self.query.get(name, "")).strip())
        except ValueError:
            return default


SECURITY_HEADERS = [
    ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"),
    ("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'"),
]
SAFE_NAME = re.compile(r"^[A-Za-z0-9_\-]{1,80}\.(png|jpg|jpeg|webp|css|js|svg)$")


def serve_file(base, name: str):
    if not SAFE_NAME.match(name):
        raise HTTPError(404, "File not found")
    p = (base / name).resolve()
    if not str(p).startswith(str(base.resolve())) or not p.is_file():
        raise HTTPError(404, "File not found")
    ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    return Response(200, p.read_bytes(), [("Content-Type", ctype), ("Cache-Control", "public, max-age=300")])


def error_response(req, status: int, message: str = ""):
    from . import views
    titles = {400: "Bad request", 403: "Access denied", 404: "Page not found", 413: "Request too large", 500: "Something went wrong"}
    msg = message or {403: "You do not have permission to open this page.", 404: "The page you are looking for does not exist.",
                      500: "An unexpected error occurred. Please try again."}.get(status, "")
    body = (f'<div class="empty"><div class="empty-icon">{"🔒" if status == 403 else "🔎" if status == 404 else "⚠️"}</div>'
            f'<h1>{status} - {titles.get(status, "Error")}</h1><p>{views.esc(msg)}</p><a class="btn" href="/">Back to home</a></div>')
    return html_response(views.layout(req, titles.get(status, "Error"), body), status)


def _handle(req: "Request") -> Response:
    path, method = req.path, req.method
    if method == "GET":
        if path.startswith("/static/"):
            return serve_file(STATIC_DIR, path[8:])
        if path.startswith("/uploads/"):
            return serve_file(UPLOAD_DIR, path[9:])
        if path.startswith("/reports/fig/"):
            return serve_file(REPORTS_DIR / "figures", path[13:])
    if method == "POST":
        req.read_body()
        if not security.safe_equal(req.form.get("csrf", ""), req.csrf_cookie):
            raise HTTPError(403, "Your session expired or the form was invalid. Please go back, refresh the page and try again.")
    matched_path = False
    for m, rx, fn, auth in ROUTES:
        mo = rx.match(path)
        if not mo:
            continue
        matched_path = True
        if m != method:
            continue
        req.params = mo.groupdict()
        if auth and not req.user:
            if path.startswith("/api/"):
                return json_response({"error": "login required"}, 401)
            return redirect("/login?next=" + quote(path if method == "GET" else "/"), ("info", "Please log in to continue."))
        if auth == "admin" and req.user["role"] != "admin":
            raise HTTPError(403)
        return fn(req)
    raise HTTPError(405 if matched_path else 404, "Method not allowed" if matched_path else "")


def dispatch(handler, method: str) -> Response:
    req = Request(handler, method)
    try:
        resp = _handle(req)
    except HTTPError as e:
        if req.path.startswith("/api/"):
            resp = json_response({"error": e.message or "error"}, e.status)
        else:
            resp = error_response(req, e.status, e.message)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        resp = json_response({"error": "server error"}, 500) if req.path.startswith("/api/") else error_response(req, 500)
    finally:
        if req._conn is not None:
            req._conn.close()
    cookies = list(req.out_cookies)
    if getattr(resp, "flash", None):
        cookies.append(("flash", f"{resp.flash[0]}|{resp.flash[1]}", 60, True))
    resp.cookies = cookies
    return resp


class Handler(BaseHTTPRequestHandler):
    server_version = "ShopSphere/1.0"

    def _run(self, method):
        try:
            resp = dispatch(self, method)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            resp = Response(500, b"Server error", [("Content-Type", "text/plain")])
            resp.cookies = []
        self.send_response(resp.status)
        for k, v in resp.headers + SECURITY_HEADERS:
            self.send_header(k, v)
        for name, value, max_age, httponly in getattr(resp, "cookies", []):
            c = f"{name}={quote(value)}; Path=/; SameSite=Lax"
            if max_age is not None:
                c += f"; Max-Age={max_age}"
            if httponly:
                c += "; HttpOnly"
            self.send_header("Set-Cookie", c)
        self.send_header("Content-Length", str(len(resp.body)))
        self.end_headers()
        self.wfile.write(resp.body)

    def do_GET(self):
        self._run("GET")

    def do_POST(self):
        self._run("POST")

    def log_message(self, fmt, *args):
        pass


def run(host: str, port: int):
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"[Web] ShopSphere running on http://{host}:{port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
