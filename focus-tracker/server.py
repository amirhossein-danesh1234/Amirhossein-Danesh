import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MAX_BODY = 768 * 1024
ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
CIPHER = re.compile(r"[A-Za-z0-9_-]{40,48000}")


def signature(key, stamp, method, target, body):
    digest = hashlib.sha256(body).hexdigest()
    message = f"{stamp}\n{method}\n{target}\n{digest}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


class EncryptedStore:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS encrypted_sessions (
                id TEXT PRIMARY KEY, revision INTEGER NOT NULL, cipher TEXT
            )""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    def upload(self, changes):
        if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
            raise ValueError("Invalid batch")
        for change in changes:
            if not isinstance(change, dict) or set(change) != {"id", "revision", "cipher"}:
                raise ValueError("Invalid change")
            row_id, revision, cipher = change["id"], change["revision"], change["cipher"]
            if not isinstance(row_id, str) or not ID.fullmatch(row_id) or type(revision) is not int or not 0 < revision < 2**53:
                raise ValueError("Invalid revision")
            if cipher is not None and (not isinstance(cipher, str) or not CIPHER.fullmatch(cipher)):
                raise ValueError("Invalid ciphertext")
        with self.connect() as db:
            db.executemany("""INSERT INTO encrypted_sessions VALUES (:id,:revision,:cipher)
                ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,cipher=excluded.cipher
                WHERE excluded.revision > encrypted_sessions.revision""", changes)

    def download(self, after):
        with self.connect() as db:
            rows = db.execute("""SELECT id,revision,cipher FROM encrypted_sessions
                WHERE id>? AND cipher IS NOT NULL ORDER BY id LIMIT 101""", (after,)).fetchall()
        return {"rows": [dict(id=a, revision=b, cipher=c) for a, b, c in rows[:100]],
                "next": rows[99][0] if len(rows) > 100 else None}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, payload, mime="application/json"):
        encoded = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(encoded)

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 <= length <= MAX_BODY:
            raise ValueError("Invalid size")
        return self.rfile.read(length)

    def setup(self):
        super().setup()
        self.connection.settimeout(12)


class RemoteHandler(Handler):
    def authorized(self, body):
        stamp = self.headers.get("X-Focus-Time", "")
        supplied = self.headers.get("X-Focus-Signature", "")
        return (stamp.isascii() and stamp.isdecimal() and len(stamp) == 10 and abs(time.time() - int(stamp)) <= 120
                and hmac.compare_digest(supplied.encode(), signature(self.server.key, stamp, self.command, self.path, body).encode()))

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path != "/focus/api/sessions":
            self.send(404, {"error": "Not found"})
        elif not self.authorized(b""):
            self.send(401, {"error": "Unauthorized"})
        else:
            after = parse_qs(path.query).get("after", [""])[0]
            if after and not ID.fullmatch(after):
                self.send(400, {"error": "Invalid cursor"})
                return
            self.send(200, self.server.store.download(after))

    def do_POST(self):
        if self.path != "/focus/api/sync":
            self.send(404, {"error": "Not found"})
            return
        try:
            body = self.body()
            if not self.authorized(body):
                self.send(401, {"error": "Unauthorized"})
                return
            self.server.store.upload(json.loads(body))
            self.send(200, {"ok": True})
        except (ValueError, UnicodeError):
            self.send(400, {"error": "Invalid batch"})


def remote_server(host, port, path, key):
    server = ThreadingHTTPServer((host, port), RemoteHandler)
    server.store = EncryptedStore(path)
    server.key = key
    return server


if __name__ == "__main__":
    key = bytes.fromhex(os.environ["FOCUS_SIGNING_KEY"])
    if len(key) != 32:
        raise ValueError("Invalid signing key")
    with remote_server("127.0.0.1", 3103, Path("/var/lib/focus-tracker/focus.sqlite"), key) as server:
        server.serve_forever()
