"""Permanent storage in MongoDB Atlas for the deployed site.

The shop keeps using SQLite for its queries. Atlas holds the permanent copy:
  state    one document: the gzipped SQLite database plus a version number
  uploads  one document per product image uploaded from the admin panel
  locks    a short lock so that only one request at a time can change the database
Before a request the local copy in /tmp is refreshed if Atlas has a newer version.
After a change (POST) the new copy is written back. Used only when MONGODB_URI is set.
"""
import gzip
import hashlib
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import security
from .config import DB_PATH, UPLOAD_DIR, ADMIN_EMAIL, DEMO_EMAIL
from .db import connect

URI = os.environ.get("MONGODB_URI", "").strip()
ENABLED = bool(URI)
MAX_SNAPSHOT = 15 * 1024 * 1024          # MongoDB's document limit is 16 MB
UPLOAD_NAME = re.compile(r"^[a-f0-9]{20}\.(png|jpg|webp)$")

_mutex = threading.RLock()
_database = None
_version = None                          # version of the local SQLite file
_saved = set()                           # image names known to be in Atlas already


class Busy(Exception):
    pass


def _db():
    global _database
    if _database is None:
        from pymongo import MongoClient
        client = MongoClient(URI, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000)
        _database = client[os.environ.get("MONGODB_DB", "shopsphere")]
    return _database


@contextmanager
def _lock():
    """Lock shared by all Vercel instances. It expires by itself if a function crashes."""
    from pymongo.errors import DuplicateKeyError
    locks, owner = _db()["locks"], secrets.token_hex(8)
    deadline = time.time() + 10
    while True:
        now = datetime.now(timezone.utc)
        try:
            locks.update_one({"_id": "write", "expires": {"$lt": now}},
                             {"$set": {"owner": owner, "expires": now + timedelta(seconds=45)}}, upsert=True)
            break
        except DuplicateKeyError:        # someone else holds it
            if time.time() > deadline:
                raise Busy()
            time.sleep(0.15)
    try:
        yield
    finally:
        locks.delete_one({"_id": "write", "owner": owner})


def _pull():
    """Replace the local database if Atlas has a different version. False if Atlas is still empty."""
    global _version
    state = _db()["state"]
    head = state.find_one({"_id": "db"}, {"version": 1})
    if not head:
        return False
    if head["version"] != _version:
        doc = state.find_one({"_id": "db"})
        if doc is None:                  # deleted between the two reads
            return False
        tmp = DB_PATH.with_suffix(".new")
        tmp.write_bytes(gzip.decompress(doc["data"]))
        os.replace(tmp, DB_PATH)
        _version = doc["version"]
    return True


def _snapshot() -> bytes:
    data = gzip.compress(DB_PATH.read_bytes())
    if len(data) > MAX_SNAPSHOT:
        raise RuntimeError("The database is too large for one MongoDB document.")
    return data


def _first_upload():
    """Atlas is empty: set the real passwords, drop old logins, then upload the bundled database."""
    global _version
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    if security.password_problem(admin_password):
        raise RuntimeError("Set ADMIN_PASSWORD (8+ characters, letters and numbers) in Vercel before the first visit.")
    conn = connect()
    conn.execute("UPDATE users SET email=?, password_hash=? WHERE id=(SELECT MIN(id) FROM users WHERE role='admin')",
                 (ADMIN_EMAIL.lower(), security.hash_password(admin_password)))
    if os.environ.get("DEMO_PASSWORD"):
        conn.execute("UPDATE users SET password_hash=? WHERE email=?",
                     (security.hash_password(os.environ["DEMO_PASSWORD"]), DEMO_EMAIL))
    conn.execute("DELETE FROM sessions")
    conn.commit()
    conn.close()
    _db()["state"].insert_one({"_id": "db", "version": 1, "data": _snapshot()})
    _version = 1


def refresh():
    """Call before a read-only request."""
    with _mutex:
        if not _pull():
            with _lock():
                if not _pull():
                    _first_upload()


@contextmanager
def write():
    """Wrap a request that may change data: lock, refresh, run, save."""
    global _version
    with _mutex:
        refresh()
        with _lock():
            _pull()
            version = _version
            if version is None:
                raise RuntimeError("The database is missing in Atlas.")
            before = hashlib.sha256(DB_PATH.read_bytes()).digest()
            try:
                yield
                _save_new_uploads()
                if hashlib.sha256(DB_PATH.read_bytes()).digest() != before:
                    result = _db()["state"].update_one(
                        {"_id": "db", "version": version},
                        {"$set": {"version": version + 1, "data": _snapshot()}})
                    if result.matched_count != 1:
                        raise RuntimeError("The database changed while saving.")
                    _version = version + 1
            except BaseException:
                _version = None          # local copy may differ from Atlas: download again next time
                raise


def _save_new_uploads():
    if not UPLOAD_DIR.is_dir():
        return
    names = {f.name for f in UPLOAD_DIR.iterdir() if UPLOAD_NAME.match(f.name)} - _saved
    if not names:
        return
    uploads = _db()["uploads"]
    # One query for all names, instead of one round trip per image.
    _saved.update(d["_id"] for d in uploads.find({"_id": {"$in": list(names)}}, {"_id": 1}))
    for name in names - _saved:
        uploads.insert_one({"_id": name, "data": (UPLOAD_DIR / name).read_bytes()})
        _saved.add(name)


def fetch_upload(name: str):
    """Download an admin-uploaded image that this instance does not have yet."""
    if UPLOAD_NAME.match(name) and not (UPLOAD_DIR / name).exists():
        doc = _db()["uploads"].find_one({"_id": name})
        if doc:
            (UPLOAD_DIR / name).write_bytes(doc["data"])