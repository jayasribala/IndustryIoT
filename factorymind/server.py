"""The live web app: screens, JSON API, and the sensor simulator running beside them.

Run:  python -m factorymind.server      then open http://localhost:8000

It listens on this computer only and has no sign-in.
"""

import argparse
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import chat, db, models, operations, qr, seed, simulator, sorter, vision

WEB = Path(__file__).resolve().parent.parent / "web"
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}
PORT = 8000
TICK_SECONDS = 2

write_lock = threading.Lock()
faulty_rooms = set()


def run_sensors(stop):
    """Write one reading per room each tick, then check the alerts."""
    conn = db.connect()
    sims = {s.room_id: s for s in simulator.make_simulators(conn)}
    for sim in sims.values():  # carry on from the last reading
        last = conn.execute("SELECT temp_c, rh FROM readings WHERE room_id = ?"
                            " ORDER BY ts DESC LIMIT 1", (sim.room_id,)).fetchone()
        if last:
            sim.temp_c, sim.rh = last["temp_c"], last["rh"]
    while not stop.wait(TICK_SECONDS):
        try:
            with write_lock:
                now = datetime.now(timezone.utc)
                with conn:
                    for room in conn.execute("SELECT * FROM rooms").fetchall():
                        sim = sims[room["room_id"]]
                        sim.setpoint_c, sim.setpoint_rh = room["setpoint_c"], room["setpoint_rh"]
                        sim.faulty = room["room_id"] in faulty_rooms
                        simulator.save_reading(conn, sim.room_id, now,
                                               sim.step(1, TICK_SECONDS / 60))
                    conn.execute("DELETE FROM readings WHERE ts < ?",
                                 ((now - timedelta(hours=48)).isoformat(timespec="seconds"),))
                operations.auto_store(conn)
                operations.check_alerts(conn)
        except sqlite3.Error as error:
            print(f"sensor write failed: {error}")


def check_and_store(conn, data):
    result = operations.check_package(conn, data["batch_id"], data["photo"])
    operations.auto_store(conn)
    row = conn.execute("SELECT room_id FROM batches WHERE batch_id = ?", (data["batch_id"],)).fetchone()
    return {**result, "room_id": row["room_id"]}


def decide(conn, data):
    operations.decide_proposal(conn, int(data["id"]), data["approve"] is True)
    operations.auto_store(conn)


def set_fault(conn, room_id, on):
    if not conn.execute("SELECT 1 FROM rooms WHERE room_id = ?", (room_id,)).fetchone():
        raise ValueError(f"room {room_id} not found")
    (faulty_rooms.add if on else faulty_rooms.discard)(room_id)


ACTIONS = {
    "/api/receive": lambda c, d: {"batches": sorter.record(c, d) if "sorter_id" in d
                                  else operations.receive_lot(
                                      c, d["product"], d["received_on"], d["kg"])},
    "/api/sorter": sorter.submit,
    "/api/model/add": lambda c, d: {"name": models.add(c, d["product"], d["image"])},
    "/api/model/remove": lambda c, d: models.remove(c, d["product"], d["name"]),
    "/api/check": check_and_store,
    "/api/damaged": lambda c, d: operations.resolve_damaged(c, d["batch_id"], d["action"]),
    "/api/dispatch": lambda c, d: {"sent": operations.dispatch(
        c, d["product"], d["destination"], d["vehicle"], float(d["hours"]), float(d["kg"]))},
    "/api/assign": lambda c, d: operations.assign_room(c, d["room_id"], d["product"]),
    "/api/proposal": decide,
    "/api/fault": lambda c, d: set_fault(c, d["room_id"], d["on"] is True),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, kind="application/json"):
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body)
        body = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local_request(self):
        """Refuse requests that reach us under another site's name."""
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        return host in ("localhost", "127.0.0.1")

    def do_GET(self):
        if not self.local_request():
            return self.reply(403, {"error": "forbidden"})
        url = urlparse(self.path)
        if url.path in PAGES:
            name, kind = PAGES[url.path]
            return self.reply(200, (WEB / name).read_bytes(), kind)
        if url.path == "/api/state":
            conn = db.connect()
            try:
                return self.reply(200, {**operations.snapshot(conn), "faults": sorted(faulty_rooms)})
            finally:
                conn.close()
        if url.path in ("/api/models", "/api/model/image"):
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            conn = db.connect()
            try:
                if url.path == "/api/models":
                    return self.reply(200, {"names": models.names(conn, query["product"])})
                return self.reply(200, *models.read(conn, query["product"], query["name"]))
            except (KeyError, ValueError):
                return self.reply(404, {"error": "not found"})
            finally:
                conn.close()
        if url.path == "/api/sorter":
            product = parse_qs(url.query).get("product", [""])[0]
            return self.reply(200, {"result": sorter.latest(product)})
        if url.path == "/api/qr":
            try:
                return self.reply(200, qr.svg(parse_qs(url.query)["batch"][0]), "image/svg+xml")
            except (KeyError, ValueError):
                return self.reply(400, {"error": "bad batch id"})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        # Requiring JSON stops other web pages from posting here through the browser.
        if not self.local_request() or self.headers.get("Content-Type") != "application/json":
            return self.reply(403, {"error": "forbidden"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            limit = {"/api/model/add": 1_000_000, "/api/analyze": 6_000_000, "/api/analyze-package": 3_000_000}.get(self.path, 10000)
            if not 0 < length <= limit:
                raise ValueError("request is empty or too large")
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/analyze":
                # Slow, and changes nothing, so it runs without the write lock.
                conn = db.connect()
                try:
                    return self.reply(200, vision.analyze(conn, data["images"]))
                finally:
                    conn.close()
            if self.path == "/api/analyze-package":
                return self.reply(200, vision.analyze_package(data["image"]))
            if self.path == "/api/chat":
                # The assistant gets a read-only connection, so it cannot change anything.
                conn = sqlite3.connect(f"{db.DEFAULT_DB.as_uri()}?mode=ro", uri=True)
                conn.row_factory = sqlite3.Row
                try:
                    return self.reply(200, {"answer": chat.answer(conn, str(data["question"])[:300])})
                finally:
                    conn.close()
            action = ACTIONS.get(self.path)
            if action is None:
                return self.reply(404, {"error": "not found"})
            with write_lock:
                conn = db.connect()
                try:
                    return self.reply(200, action(conn, data) or {"ok": True})
                finally:
                    conn.close()
        except (KeyError, TypeError, AttributeError):
            self.reply(400, {"error": "missing or wrong field"})
        except ValueError as error:
            self.reply(400, {"error": str(error)})


class Server(ThreadingHTTPServer):
    # On Windows, address reuse would let a second copy share the port unnoticed.
    allow_reuse_address = os.name != "nt"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--db", help="use another database file, for example for a demo")
    args = parser.parse_args()
    if args.db:
        db.DEFAULT_DB = Path(args.db).resolve()
    server = Server(("127.0.0.1", args.port), Handler)  # fails here if already running
    conn = db.connect()
    conn.execute("PRAGMA journal_mode = WAL")
    seed.seed(conn)
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    if not conn.execute("SELECT 1 FROM readings WHERE ts >= ?", (day_ago,)).fetchone():
        simulator.backfill(conn)
    conn.close()
    stop = threading.Event()
    threading.Thread(target=run_sensors, args=(stop,), daemon=True).start()
    print(f"FactoryMind is running at http://localhost:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
