"""Network allowlist, sessions, CSRF, login throttling, TOTP, response headers."""

import base64
import hashlib
import hmac
import ipaddress
import secrets
import struct
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from flask import Flask, abort, request

from .db import Database

CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self';"
    " connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
FAILURE_WINDOW_SECONDS = 15 * 60
MAX_FAILURES_PER_IP = 5
MAX_FAILURES_TOTAL = 30
TOTP_STEP_SECONDS = 30


class PrefixMiddleware:
    """Serve the whole app under BASE_PATH, e.g. domain.com/example."""

    def __init__(self, wsgi_app, prefix: str):
        self.wsgi_app = wsgi_app
        self.prefix = prefix

    def __call__(self, environ, start_response):
        if self.prefix:
            path = environ.get("PATH_INFO", "")
            if path != self.prefix and not path.startswith(self.prefix + "/"):
                start_response("404 Not Found", [("Content-Type", "text/plain"), ("Content-Length", "9")])
                return [b"Not Found"]
            environ["SCRIPT_NAME"] = self.prefix
            environ["PATH_INFO"] = path[len(self.prefix):] or "/"
        return self.wsgi_app(environ, start_response)


def apply_security_headers(app: Flask) -> None:
    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.blueprint == "admin":
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response


def client_ip(trust_proxy: bool):
    """The visitor's address, or None. Behind nginx only X-Real-IP counts.

    A missing header is refused rather than replaced by the Docker gateway
    address, which is private and would let everyone in.
    """
    raw = request.headers.get("X-Real-IP", "") if trust_proxy else (request.remote_addr or "")
    try:
        address = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def require_same_origin() -> None:
    if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
        abort(403, "Cross-site request refused.")
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).hostname != urlsplit("//" + request.host).hostname:
        abort(403, "Cross-site request refused.")


def tokens_match(given: str, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Session:
    csrf: str


class Sessions:
    """Server-side sessions, so signing out really ends them."""

    def __init__(self, db: Database, password_hash: str, idle: int, maximum: int):
        self.db = db
        self.fingerprint = _digest(password_hash)  # new hash at each start: restarts sign out
        self.idle = idle
        self.maximum = maximum

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.db.transaction(write=True) as db:
            db.execute("DELETE FROM sessions WHERE created_at < ? OR last_seen < ?",
                       (now - self.maximum, now - self.idle))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                       (_digest(token), secrets.token_urlsafe(32), self.fingerprint, now, now))
        return token

    def load(self, token: str | None) -> Session | None:
        if not token:
            return None
        now = int(time.time())
        with self.db.transaction(write=True) as db:
            row = db.execute(
                "SELECT csrf FROM sessions WHERE token_hash = ? AND password_fingerprint = ?"
                " AND created_at >= ? AND last_seen >= ?",
                (_digest(token), self.fingerprint, now - self.maximum, now - self.idle),
            ).fetchone()
            if row:
                db.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, _digest(token)))
        return Session(csrf=row[0]) if row else None

    def delete(self, token: str | None) -> None:
        if token:
            with self.db.transaction(write=True) as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))


def reserve_login_attempt(db_: Database, ip: str) -> bool:
    """Count the attempt before checking the password, so parallel guesses cannot slip past."""
    now = int(time.time())
    with db_.transaction(write=True) as db:
        db.execute("DELETE FROM login_failures WHERE at < ?", (now - FAILURE_WINDOW_SECONDS,))
        mine = db.execute("SELECT COUNT(*) FROM login_failures WHERE ip = ?", (ip,)).fetchone()[0]
        total = db.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0]
        if mine >= MAX_FAILURES_PER_IP or total >= MAX_FAILURES_TOTAL:
            return False
        db.execute("INSERT INTO login_failures VALUES (?, ?)", (ip, now))
    return True


def clear_login_attempts(db_: Database, ip: str) -> None:
    with db_.transaction(write=True) as db:
        db.execute("DELETE FROM login_failures WHERE ip = ?", (ip,))


def totp_code(secret: str, counter: int) -> str:
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    number = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def use_totp_code(db_: Database, secret: str, code: str) -> bool:
    """Accept a current code once; a code seen on the wire cannot be replayed."""
    now = int(time.time()) // TOTP_STEP_SECONDS
    for counter in (now - 1, now, now + 1):
        if tokens_match(code, totp_code(secret, counter)):
            with db_.transaction(write=True) as db:
                db.execute("DELETE FROM totp_used WHERE counter < ?", (now - 2,))
                return db.execute("INSERT OR IGNORE INTO totp_used VALUES (?)", (counter,)).rowcount == 1
    return False
