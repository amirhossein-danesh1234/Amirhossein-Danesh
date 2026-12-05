import json
import sqlite3
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from performance import FORM_FIELDS, KINDS, PARENTS, Performance, checked_backup
from reporting import csv_zip, export_data, markdown_report, metrics, select, timeline
from server import Handler


ASSETS = {"index.html": "text/html; charset=utf-8", "dashboard.js": "text/javascript; charset=utf-8",
          "analytics.js": "text/javascript; charset=utf-8", "dashboard.css": "text/css; charset=utf-8", "icon.png": "image/png",
          "center.html": "text/html; charset=utf-8", "center.css": "text/css; charset=utf-8",
          "center.js": "text/javascript; charset=utf-8",
          "shell.html": "text/html; charset=utf-8", "shell.css": "text/css; charset=utf-8",
          "shell.js": "text/javascript; charset=utf-8"}
SHELL = {"shell.html", "shell.css", "shell.js"}
PRIVATE = {"center.html", "center.css", "center.js"} | SHELL
FONTS = {"fonts/Peyda-Regular.ttf", "fonts/Peyda-SemiBold.ttf", "fonts/Peyda-Bold.ttf"}
LOCAL = "/focus/api/local"
CENTER = "/focus/api/performance"
DESKTOP = "/focus/api/desktop"


class LocalHandler(Handler):
    def authorized(self):
        return self.headers.get("Authorization") == "Bearer " + self.server.token

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in (LOCAL, CENTER, DESKTOP):
            if not self.authorized():
                self.send(401, {"error": "دسترسی نامعتبر است."})
            elif path == LOCAL:
                self.send(200, {"rows": self.server.store.rows(), "categories": self.server.store.category_list(),
                                "goal": self.server.store.setting("goal", 0)})
            elif path == DESKTOP:
                if self.server.desktop:
                    self.send(200, self.server.desktop.state())
                else:
                    self.send(404, {"error": "Not found"})
            else:
                self.send(200, {"data": self.server.performance.snapshot(), "fields": FORM_FIELDS,
                                "kinds": KINDS, "parents": PARENTS})
            return
        name = path.removeprefix("/focus/") or "index.html"
        if path.startswith("/focus/") and name in FONTS:
            font = self.server.fonts / Path(name).name if self.server.fonts else None
            if font and font.is_file():
                self.send(200, font.read_bytes(), "font/ttf")
            else:
                self.send(404, {"error": "Not found"})
            return
        if not path.startswith("/focus/") or name not in ASSETS or (name in SHELL and not self.server.desktop):
            self.send(404, {"error": "Not found"})
            return
        folder = self.server.ui if name in PRIVATE else self.server.assets
        self.send(200, (folder / name).read_bytes(), ASSETS[name])

    def original(self, body):
        store = self.server.store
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
        self.send(200, {"ok": True})

    def center(self, body):
        performance = self.server.performance
        action = body["action"]
        if action == "save":
            self.send(200, {"id": performance.save(body["form"], body)})
            return
        if action == "delete":
            performance.delete(body["form"], body["id"])
            self.send(200, {"ok": True})
            return
        if action == "backup":
            with tempfile.TemporaryDirectory() as working:
                artifact = checked_backup(self.server.store, Path(working) / "focus.sqlite")
                self.send(200, artifact.read_bytes(), "application/vnd.sqlite3")
            return
        snapshot = performance.snapshot()
        first, last = body.get("first"), body.get("last")
        all_data = body.get("all") is True
        if action == "analyze":
            view = select(snapshot, first, last, all_data)
            self.send(200, {"analytics": metrics(view), "timeline": timeline(view)})
        elif action == "export":
            private = body.get("private") is True
            kind = body["format"]
            if kind == "markdown":
                from reporting import redacted
                view = select(snapshot, first, last, all_data)
                if private:
                    view = redacted(view)
                period = body.get("period", "custom")
                if period not in ("daily", "weekly", "monthly", "custom", "all"):
                    raise ValueError("بازهٔ گزارش معتبر نیست.")
                self.send(200, markdown_report(view, metrics(view, private), period).encode(), "text/markdown; charset=utf-8")
                return
            bundle, _, _ = export_data(snapshot, first, last, all_data, private)
            if kind == "json":
                self.send(200, json.dumps(bundle, indent=2, ensure_ascii=False).encode(), "application/json; charset=utf-8")
            elif kind == "csv":
                selected = body.get("selected")
                if selected is not None and (not isinstance(selected, list) or not selected):
                    raise ValueError("حداقل یک دسته برای خروجی انتخاب کنید.")
                self.send(200, csv_zip(bundle, selected), "application/zip")
            else:
                raise ValueError("قالب خروجی معتبر نیست.")
        else:
            raise ValueError("درخواست نامعتبر است.")

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in (LOCAL, CENTER, DESKTOP) or not self.authorized():
            self.send(401, {"error": "دسترسی نامعتبر است."})
            return
        try:
            body = json.loads(self.body())
            if not isinstance(body, dict):
                raise ValueError("درخواست نامعتبر است.")
            if path == DESKTOP:
                if self.server.desktop:
                    self.send(200, self.server.desktop.command(body))
                else:
                    self.send(404, {"error": "Not found"})
            else:
                (self.original if path == LOCAL else self.center)(body)
        except (KeyError, ValueError, TypeError, OverflowError, sqlite3.Error) as exc:
            self.send(400, {"error": str(exc)})


def start_local(store, token, assets: Path, desktop=None, fonts=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler)
    server.store, server.token, server.assets = store, token, assets
    folder = Path(__file__).resolve().parent
    server.ui = folder / "ui" if (folder / "ui").exists() else assets
    server.performance = Performance(store)
    server.desktop, server.fonts = desktop, fonts
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
