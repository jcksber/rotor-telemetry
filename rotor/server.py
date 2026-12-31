"""Local HTTP control plane. A single lock serializes the clock and SQLite access."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import shutil
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit

from . import pipeline, history
from . import simulator as sim

STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/floor.js": ("floor.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
SPEEDS = (1, 5, 10)
UI_VERSION = 4
RELOAD = "Rotor has been updated. Reload this tab to open the current dashboard."


def outdated(query):
    return "motor" in query or ("ui" in query and query["ui"] != [str(UI_VERSION)])


def dashboard(p, asset, view):
    now, db = p.tick, p.db
    result = dict(
        uiVersion=UI_VERSION,
        tick=now,
        sites=sim.SITES,
        perSite=sim.PER_SITE,
        asset=asset,
        rule=pipeline.RULES[sim.equipment(asset)],
        persistence=pipeline.PERSISTENCE,
        faults={},
    )
    result["randomFaults"] = p.random_enabled
    plans = p.incidents.load()
    result["faults"] = {
        a: plan.start for a, plan in plans.items() if not plan.repair and plan.start <= now
    }
    result["autoRepairs"] = {a: plan.due for a, plan in plans.items() if plan.due and not plan.repair}
    result["outageUntil"] = {
        a: plan.grid_until for a, plan in plans.items() if plan.grid_until and now < plan.grid_until
    }
    result["causes"] = {a: plan.cause for a, plan in plans.items()}
    result["recoveries"] = {
        a: ("Restarting" if plan.restart_at else "Inspection and cooling")
        for a, plan in plans.items()
        if plan.repair
    }
    # Keep IDs aligned when a sensor has not sent a valid packet yet.
    result["status"] = ["unknown"] * sim.ASSETS
    for number, status in db.execute("SELECT asset,status FROM current"):
        result["status"][number - 1] = status
    result["events"] = [dict(r) for r in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 100")]
    if view == "floor":
        if asset in result["faults"]:
            first = dict(
                db.execute(
                    """SELECT kind, MIN(tick) FROM events
                                      WHERE asset=? AND tick>=? GROUP BY kind""",
                    (asset, result["faults"][asset]),
                )
            )
            # A grid interruption can predate a later equipment shutdown.
            # Only show lead time for the active plan's own protective trip.
            result.update(warningTick=first.get("warning"), stopTick=plans[asset].stopped)
        result["history"] = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM readings WHERE asset=? AND tick>? ORDER BY tick", (asset, now - 120)
            )
        ]
    if view == "pipeline":
        result["archive"] = history.summary(p)
        result["totals"] = dict(
            db.execute(
                """
            SELECT MIN(tick) AS first, COUNT(*) AS batches, SUM(on_time) AS onTime,
                   SUM(late) AS late, SUM(duplicates) AS duplicates, SUM(invalid) AS invalid
            FROM batches WHERE on_time IS NOT NULL"""
            ).fetchone()
        )
        result["issues"] = [
            dict(r)
            for r in db.execute(
                """
            SELECT b.tick AS received, e.reason, e.detail, e.payload FROM exceptions e
            JOIN batches b ON e.batch=b.id ORDER BY e.rowid DESC LIMIT 50"""
            )
        ]
    return result


class Server(ThreadingHTTPServer):
    def __init__(self, port, store):
        self.lock = threading.Lock()
        self.store = store
        self.paused = False
        self.unattended = bool(store.run["unattended"])
        self.archiver = history.Archiver(store)
        self.storage_error = None
        self.check_at = 0
        self.idle_saved = False
        self.speed = 1
        self.last_seen = time.monotonic()
        self.next_tick = self.last_seen + 1
        super().__init__(("127.0.0.1", port), Handler)

    def check_space(self):
        if self.store.path and shutil.disk_usage(self.store.path.parent).free < 2 * 1024 ** 3:
            raise OSError("Less than 2 GiB free. Free space and press Play to resume.")

    def service_actions(self):
        with self.lock:
            now = time.monotonic()
            if self.paused or (not self.unattended and now - self.last_seen >= 45):
                if not self.idle_saved and not self.archiver.busy and not self.storage_error:
                    self.archiver.request()
                    self.idle_saved = True
                return
            if now < self.next_tick:
                return
            try:
                if now >= self.check_at:
                    self.check_space()
                    self.check_at = now + 15
                self.step()
            except (OSError, sqlite3.Error) as exc:
                self.paused = True
                self.storage_error = str(exc)
            self.next_tick = now + 1 / self.speed

    def step(self):
        self.store.advance()
        self.idle_saved = False
        if self.store.tick - history.progress(self.store.db)[1] >= history.INTERVAL:
            self.archiver.request()

    def command(self, action, asset, value):
        if action == "pause":
            self.paused = True
        elif action == "play":
            self.check_space()
            self.store.recover()
            self.storage_error = None
            self.paused = False
        elif action == "unattended" and type(value) is bool:
            with self.store.db:
                self.store.db.execute("UPDATE run SET unattended=?", (value,))
            self.unattended = value
        elif action == "archive":
            self.check_space()
            self.archiver.request(force=True)
        elif action == "speed" and type(value) is int and value in SPEEDS:
            self.speed = value
        elif action in ("inject", "repair"):
            self.check_space()
            self.store.control(asset, action == "inject")
            self.step()  # Advance until the selected sensor has reported.
            latest = self.store.db.execute("SELECT tick FROM current WHERE asset=?", (asset,)).fetchone()
            if latest[0] < self.store.tick:
                self.step()
        elif action == "random":
            self.store.set_random(value)
        elif action == "replay":
            self.check_space()
            self.store.replay()
            self.idle_saved = False
        else:
            raise ValueError("Unknown command")
        self.next_tick = time.monotonic() + 1 / self.speed


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, mime="application/json", code=200):
        body = data if isinstance(data, bytes) else json.dumps(data, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path in ASSETS:
            filename, mime = ASSETS[path.path]
            return self.reply((STATIC / filename).read_bytes(), mime)
        if path.path != "/api/state":
            return self.reply({"error": "Not found"}, code=404)
        query = parse_qs(path.query, keep_blank_values=True)
        if outdated(query):
            return self.reply({"error": RELOAD}, code=409)
        try:
            asset = int(query.get("asset", ["42"])[0])
            if not 1 <= asset <= sim.ASSETS:
                raise ValueError
        except ValueError:
            return self.reply({"error": "Unknown asset"}, code=400)
        server = self.server
        with server.lock:
            server.last_seen = time.monotonic()
            data = dashboard(server.store, asset, query.get("view", ["floor"])[0])
            data.update(
                speed=server.speed,
                paused=server.paused,
                unattended=server.unattended,
                archiving=server.archiver.busy,
                archiveError=server.archiver.error,
                storageError=server.storage_error,
            )
        self.reply(data)

    def do_POST(self):
        if self.path != "/api/control" or self.headers.get_content_type() != "application/json":
            return self.reply({"error": "Expected a JSON control request"}, code=400)
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed or self.headers.get("Origin") not in (
            None,
            *(f"http://{host}" for host in allowed),
        ):
            return self.reply({"error": "Only local controls are allowed"}, code=403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 1024:
                raise ValueError("Invalid payload length")
            body = json.loads(self.rfile.read(length))
            if isinstance(body, dict) and ("motor" in body or body.get("ui", UI_VERSION) != UI_VERSION):
                return self.reply({"error": RELOAD}, code=409)
            asset = body["asset"]
            if type(asset) is not int or not 1 <= asset <= sim.ASSETS:
                raise ValueError("Unknown asset")
            with self.server.lock:
                self.server.command(body["action"], asset, body.get("value"))
        except (OSError, sqlite3.Error, KeyError, TypeError, ValueError) as exc:
            return self.reply({"error": str(exc)}, code=400)
        self.reply({"ok": True})


def serve(store, port, unattended=None, *, paused=False):
    with Server(port, store) as server:
        server.paused = paused
        server.check_space()
        if store.archive:
            while history.flush(store.db, store.archive):
                pass
        while store.tick < 120:
            store.advance()
        store.start_live()
        if unattended is not None:
            server.command("unattended", 1, unattended)
        print(f"Rotor is running at http://localhost:{server.server_port} · Ctrl+C to stop", flush=True)
        try:
            server.serve_forever(poll_interval=0.025)
        except KeyboardInterrupt:
            pass
        finally:
            server.archiver.finish()
