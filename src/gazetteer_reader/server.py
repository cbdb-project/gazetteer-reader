"""HTTP server: the reader page, three small JSON endpoints, and HTTP Basic access control.

Standard library only. Settings come from the environment (or a ``.env`` file in the working
directory, which never overrides variables that are already set):

    READER_STORE     path to the store SQLite file                      (required)
    READER_USER      user name for HTTP Basic access                    (required unless READER_AUTH=off)
    READER_PASSWORD  password for HTTP Basic access                     (required unless READER_AUTH=off)
    READER_AUTH      "off" to run without access control (local development only)
    READER_HOST      bind address, default 127.0.0.1
    READER_PORT      port, default 8765

Routes (all except /healthz need the credentials):

    GET /?chapter=<id>                     the reader
    GET /static/<file>                     its CSS and JavaScript
    GET /api/chapters/<id>                 chapter, its book, path, page range, previous/next chapter
    GET /api/chapters/<id>/pages           page text; ?offset=0&limit=20 (limit <= 50)
    GET /api/books/<id>/chapters           the book's table of contents
    GET /healthz                           liveness, no credentials
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import re
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .store import MAX_ID, Store

STATIC = Path(__file__).with_name("static")
FILES = {"index.html": "text/html; charset=utf-8", "app.css": "text/css; charset=utf-8",
         "app.js": "text/javascript; charset=utf-8"}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
}
R_CHAPTER = re.compile(r"^/api/chapters/(\d{1,19})$")
R_PAGES = re.compile(r"^/api/chapters/(\d{1,19})/pages$")
R_BOOK = re.compile(r"^/api/books/([0-9A-Za-z_-]{1,64})/chapters$")


def load_dotenv(path: str = ".env") -> None:
    """Minimal KEY=VALUE reader; existing environment variables win."""
    if not os.path.isfile(path):
        return
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        os.environ.setdefault(k.strip(), v)


class Limiter:
    """Per-client token bucket for requests, plus a lock-out after repeated failed logins."""

    def __init__(self, rate: float = 4.0, burst: int = 60, max_failures: int = 10, window: float = 600.0):
        self.rate, self.burst, self.max_failures, self.window = rate, burst, max_failures, window
        self._buckets: dict[str, tuple[float, float]] = {}
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(ip, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            ok = tokens >= 1
            self._buckets[ip] = (tokens - 1 if ok else tokens, now)
            if len(self._buckets) > 10000:
                self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < 300}
            return ok

    def locked(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._failures.get(ip, []) if now - t < self.window]
            self._failures[ip] = recent
            return len(recent) >= self.max_failures

    def failed(self, ip: str) -> None:
        with self._lock:
            self._failures.setdefault(ip, []).append(time.monotonic())


class App:
    def __init__(self, store: Store, user: str | None, password: str | None, limiter: Limiter | None = None):
        if (user is None) != (password is None):
            raise ValueError("set both READER_USER and READER_PASSWORD, or neither with READER_AUTH=off")
        self.store = store
        self.credentials = (user.encode(), password.encode()) if user is not None else None
        self.limiter = limiter or Limiter()

    def authorized(self, header: str | None) -> bool:
        if self.credentials is None:
            return True
        if not header or not header.startswith("Basic "):
            return False
        try:
            user, _, pw = base64.b64decode(header[6:].strip(), validate=True).partition(b":")
        except (binascii.Error, ValueError):
            return False
        ok_user = hmac.compare_digest(user, self.credentials[0])
        ok_pw = hmac.compare_digest(pw, self.credentials[1])
        return ok_user and ok_pw


def _int(params: dict, name: str, default: int, lo: int, hi: int) -> int:
    raw = params.get(name, [str(default)])[0]
    if not raw.isdigit():
        raise ValueError(name)
    return max(lo, min(hi, int(raw)))


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "gazetteer-reader/" + __version__
        sys_version = ""

        def log_message(self, fmt, *args):  # access log without query strings
            pass

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in {**SECURITY_HEADERS, **(extra or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, obj, extra: dict | None = None) -> None:
            body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
            self._send(status, body, "application/json; charset=utf-8",
                       {"Cache-Control": "private, max-age=300", **(extra or {})})

        def _error(self, status: int, code: str, message: str, extra: dict | None = None) -> None:
            self._json(status, {"error": {"code": code, "message": message}}, {"Cache-Control": "no-store", **(extra or {})})

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            url = urlsplit(self.path)
            path, params = url.path, parse_qs(url.query)
            if path == "/healthz":
                return self._json(200, {"status": "ok", "version": __version__}, {"Cache-Control": "no-store"})
            ip = self.client_address[0]
            if app.limiter.locked(ip):
                return self._error(429, "too_many_failures", "Too many failed sign-ins; try again later.",
                                   {"Retry-After": "600"})
            if not app.authorized(self.headers.get("Authorization")):
                if self.headers.get("Authorization"):
                    app.limiter.failed(ip)
                return self._error(401, "unauthorized", "Sign-in required.",
                                   {"WWW-Authenticate": 'Basic realm="Gazetteer Reader", charset="UTF-8"'})
            if not app.limiter.allow(ip):
                return self._error(429, "rate_limited", "Too many requests; slow down.", {"Retry-After": "5"})
            try:
                return self._route(path, params)
            except ValueError as e:
                return self._error(400, "bad_request", f"Invalid parameter: {e}")
            except Exception:  # noqa: BLE001 - never leak internals
                self.log_error("internal error on %s", path)
                return self._error(500, "internal", "Internal error.")

        def _route(self, path: str, params: dict):
            if path in ("/", "/index.html"):
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if m := R_CHAPTER.match(path):
                cid = self._cid(m.group(1))
                ch = app.store.chapter(cid)
                return self._json(200, ch) if ch else self._error(404, "not_found", "No such chapter.")
            if m := R_PAGES.match(path):
                cid = self._cid(m.group(1))
                pages = app.store.chapter_pages(cid, _int(params, "offset", 0, 0, 10**6),
                                                _int(params, "limit", 20, 1, 50))
                return self._json(200, {"pages": pages}) if pages is not None else \
                    self._error(404, "not_found", "No such chapter.")
            if m := R_BOOK.match(path):
                toc = app.store.book_chapters(m.group(1))
                return self._json(200, toc) if toc else self._error(404, "not_found", "No such book.")
            return self._error(404, "not_found", "Not found.")

        @staticmethod
        def _cid(raw: str) -> int:
            cid = int(raw)
            if cid > MAX_ID:
                raise ValueError("chapter")
            return cid

        def _static(self, name: str):
            if name not in FILES:
                return self._error(404, "not_found", "Not found.")
            body = (STATIC / name).read_bytes()
            return self._send(200, body, FILES[name], {"Cache-Control": "no-cache"})

    return Handler


def serve(app: App, host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    return httpd


def main() -> None:
    load_dotenv()
    env = os.environ
    store_path = env.get("READER_STORE")
    if not store_path:
        raise SystemExit("READER_STORE is not set (path to the store SQLite file)")
    auth_off = env.get("READER_AUTH", "").lower() == "off"
    user, pw = env.get("READER_USER") or None, env.get("READER_PASSWORD") or None
    if not auth_off and not (user and pw):
        raise SystemExit("READER_USER and READER_PASSWORD must be set (or READER_AUTH=off for local development)")
    app = App(Store(store_path), None if auth_off else user, None if auth_off else pw)
    host, port = env.get("READER_HOST", "127.0.0.1"), int(env.get("READER_PORT", "8765"))
    httpd = serve(app, host, port)
    print(f"gazetteer-reader {__version__} on http://{host}:{port}/ (access control {'off' if auth_off else 'on'})",
          flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


__all__ = ["App", "Limiter", "load_dotenv", "main", "serve", "HTTPStatus"]
