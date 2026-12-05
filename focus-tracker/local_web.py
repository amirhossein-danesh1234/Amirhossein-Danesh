import json
import sqlite3
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from server import Handler


ASSETS = {"index.html": "text/html; charset=utf-8", "dashboard.js": "text/javascript; charset=utf-8",
          "analytics.js": "text/javascript; charset=utf-8", "dashboard.css": "text/css; charset=utf-8", "icon.png": "image/png"}


class LocalHandler(Handler):
    def authorized(self):
        return self.headers.get("Authorization") == "Bearer " + self.server.token

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/focus/api/local":
            if self.authorized():
                self.send(200, {"rows": self.server.store.rows(), "categories": self.server.store.category_list(),
                                "goal": self.server.store.setting("goal", 0)})
            else:
                self.send(401, {"error": "دسترسی نامعتبر است."})
            return
        name = path.removeprefix("/focus/") or "index.html"
        if not path.startswith("/focus/") or name not in ASSETS:
            self.send(404, {"error": "Not found"})
            return
        self.send(200, (self.server.assets / name).read_bytes(), ASSETS[name])

    def do_POST(self):
        if urlsplit(self.path).path != "/focus/api/local" or not self.authorized():
            self.send(401, {"error": "دسترسی نامعتبر است."})
            return
        store = self.server.store
        try:
            body = json.loads(self.body())
            action = body["action"]
            if action == "manual":
                store.manual(body["day"], body["minutes"], body["start"], body["end"], body["context"], body.get("id"))
            elif action == "context":
                store.edit_context(body["id"], body["context"])
            elif action == "delete":
                store.delete(body["id"])
            elif action == "category":
                store.category(body["name"], body["area"], body["enabled"], body.get("previous"))
            else:
                raise ValueError("درخواست نامعتبر است.")
        except (KeyError, ValueError, TypeError, sqlite3.Error) as exc:
            self.send(400, {"error": str(exc)})
        else:
            self.send(200, {"ok": True})


def start_local(store, token, assets: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler)
    server.store, server.token, server.assets = store, token, assets
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
