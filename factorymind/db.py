"""Shared data layer: product profiles, rooms, batch records and sensor readings.

SQLite for now (no server to install). The tables are plain SQL so they can
move to PostgreSQL later.
"""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "factorymind.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    name            TEXT PRIMARY KEY,
    category        TEXT NOT NULL CHECK (category IN ('vegetable', 'fruit', 'leaf')),
    temp_min_c      REAL NOT NULL,
    temp_max_c      REAL NOT NULL,
    rh_min          REAL NOT NULL,
    rh_max          REAL NOT NULL,
    shelf_life_days INTEGER NOT NULL CHECK (shelf_life_days > 0),
    verified        INTEGER NOT NULL DEFAULT 0,  -- checked against FAO/USDA/APEDA
    CHECK (temp_min_c <= temp_max_c),
    CHECK (rh_min <= rh_max)
);

-- One product per room, so products with different temperatures never share one.
CREATE TABLE IF NOT EXISTS rooms (
    room_id     TEXT PRIMARY KEY,
    product     TEXT NOT NULL REFERENCES products(name),
    setpoint_c  REAL NOT NULL,
    setpoint_rh REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS batches (
    batch_id       TEXT PRIMARY KEY,
    product        TEXT NOT NULL REFERENCES products(name),
    quantity_kg    REAL NOT NULL CHECK (quantity_kg > 0),
    grade          TEXT NOT NULL CHECK (grade IN ('good', 'moderate', 'bad')),
    package_status TEXT CHECK (package_status IN ('good', 'damaged')),
    room_id        TEXT REFERENCES rooms(room_id),
    received_at    TEXT NOT NULL,
    dispatched_at  TEXT,
    destination    TEXT,
    vehicle        TEXT,
    eta            TEXT,
    -- Bad produce and damaged packages never go into storage.
    CHECK (room_id IS NULL OR (grade <> 'bad' AND package_status IS NOT 'damaged'))
);

CREATE TABLE IF NOT EXISTS readings (
    room_id   TEXT NOT NULL REFERENCES rooms(room_id),
    ts        TEXT NOT NULL,
    temp_c    REAL NOT NULL,
    rh        REAL NOT NULL,
    door_open INTEGER NOT NULL,
    energy_kwh REAL NOT NULL,  -- used since the previous reading
    PRIMARY KEY (room_id, ts)
);

-- What the transport tracker logged for a packed batch.
CREATE TABLE IF NOT EXISTS tracker (
    batch_id     TEXT PRIMARY KEY REFERENCES batches(batch_id),
    max_shock_g  REAL NOT NULL,
    max_tilt_deg REAL NOT NULL,
    max_temp_c   REAL NOT NULL,
    checked_at   TEXT,
    reason       TEXT,     -- why it was judged damaged
    action       TEXT      -- 'reject' or 'repack'
);

-- Setpoint changes wait here until an operator approves them.
CREATE TABLE IF NOT EXISTS proposals (
    id          INTEGER PRIMARY KEY,
    room_id     TEXT NOT NULL REFERENCES rooms(room_id),
    setpoint_c  REAL NOT NULL,
    setpoint_rh REAL NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected'))
);

CREATE TABLE IF NOT EXISTS alerts (
    id         INTEGER PRIMARY KEY,
    ts         TEXT NOT NULL,
    subject    TEXT NOT NULL,  -- room or batch
    kind       TEXT NOT NULL,
    message    TEXT NOT NULL,
    cleared_at TEXT
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or DEFAULT_DB, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _allow_moderate(conn)
    return conn


def _allow_moderate(conn) -> None:
    """Rebuild a batches table made before the 'moderate' grade, keeping its rows."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'batches'").fetchone()[0]
    if "'moderate'" in sql:
        return
    start = SCHEMA.index("CREATE TABLE IF NOT EXISTS batches")
    create = SCHEMA[start:SCHEMA.index(");", start) + 2].replace(
        "IF NOT EXISTS batches", "batches_new")
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.executescript(
        f"BEGIN; {create} INSERT INTO batches_new SELECT * FROM batches;"
        " DROP TABLE batches; ALTER TABLE batches_new RENAME TO batches; COMMIT;")
    conn.execute("PRAGMA foreign_keys = ON")


def next_batch_id(conn, received_at: str) -> str:
    """Batch IDs look like FM-20261230-001. This is what the QR label will hold."""
    prefix = f"FM-{received_at[:10].replace('-', '')}-"
    last = conn.execute(
        "SELECT MAX(CAST(substr(batch_id, ?) AS INTEGER)) FROM batches WHERE batch_id LIKE ?",
        (len(prefix) + 1, prefix + "%"),
    ).fetchone()[0]
    return f"{prefix}{(last or 0) + 1:03d}"


def add_batch(conn, product: str, quantity_kg: float, grade: str, received_at: str = None) -> str:
    received_at = received_at or utc_now()
    batch_id = next_batch_id(conn, received_at)
    with conn:
        conn.execute(
            "INSERT INTO batches (batch_id, product, quantity_kg, grade, received_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (batch_id, product, quantity_kg, grade, received_at),
        )
    return batch_id


def store_batch(conn, batch_id: str, room_id: str) -> None:
    """Put a batch in a cold room, if the room is set up for that product."""
    batch = conn.execute("SELECT * FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
    room = conn.execute("SELECT * FROM rooms WHERE room_id = ?", (room_id,)).fetchone()
    if batch is None:
        raise ValueError(f"batch {batch_id} not found")
    if room is None:
        raise ValueError(f"room {room_id} not found")
    if batch["grade"] == "bad" or batch["package_status"] == "damaged":
        raise ValueError(f"batch {batch_id} is rejected and cannot be stored")
    if batch["package_status"] != "good":
        raise ValueError(f"batch {batch_id} has not passed the package check")
    if batch["dispatched_at"]:
        raise ValueError(f"batch {batch_id} has already been dispatched")
    if room["product"] != batch["product"]:
        raise ValueError(f"room {room_id} holds {room['product']}, not {batch['product']}")
    with conn:
        conn.execute("UPDATE batches SET room_id = ? WHERE batch_id = ?", (room_id, batch_id))


def fifo_stock(conn, product: str) -> list:
    """Stored, undispatched batches of a product, oldest first."""
    return conn.execute(
        "SELECT * FROM batches WHERE product = ? AND room_id IS NOT NULL"
        " AND dispatched_at IS NULL ORDER BY received_at, batch_id",
        (product,),
    ).fetchall()
