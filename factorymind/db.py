"""Shared data layer: product profiles, rooms, batch records and sensor readings.

SQLite for now (no server to install). The tables are plain SQL so they can
move to PostgreSQL later.
"""

import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "factorymind.db"

PACK_KG = 50
EXPIRY_DAYS = {"good": 8, "moderate": 3}
GOOD_DAYS = 5  # a good pack not dispatched by then becomes moderate
GARBAGE = "GARBAGE"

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

-- Good and moderate rooms are temperature zones. The garbage room has no sensors.
CREATE TABLE IF NOT EXISTS rooms (
    room_id     TEXT PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('good', 'moderate', 'garbage')),
    setpoint_c  REAL,
    setpoint_rh REAL,
    temp_min_c  REAL,
    temp_max_c  REAL,
    rh_min      REAL,
    rh_max      REAL
);

-- Which room takes each product, for each grade.
CREATE TABLE IF NOT EXISTS allocation (
    product TEXT NOT NULL REFERENCES products(name),
    grade   TEXT NOT NULL CHECK (grade IN ('good', 'moderate')),
    room_id TEXT NOT NULL REFERENCES rooms(room_id),
    PRIMARY KEY (product, grade)
);

-- One row per pack of at most 50 kg. Bad produce is one unpacked row.
CREATE TABLE IF NOT EXISTS batches (
    batch_id       TEXT PRIMARY KEY,
    product        TEXT NOT NULL REFERENCES products(name),
    quantity_kg    REAL NOT NULL CHECK (quantity_kg > 0),
    grade          TEXT NOT NULL CHECK (grade IN ('good', 'moderate', 'bad')),
    received_grade TEXT NOT NULL CHECK (received_grade IN ('good', 'moderate', 'bad')),
    room_id        TEXT REFERENCES rooms(room_id),
    received_at    TEXT NOT NULL,
    expires_on     TEXT,      -- no date for bad produce
    moved_on       TEXT,      -- when a good pack became moderate
    discard_reason TEXT,      -- why it went to the garbage room
    disposed_at    TEXT,      -- when the garbage room was emptied
    dispatched_at  TEXT,
    destination    TEXT,
    vehicle        TEXT,
    eta            TEXT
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
    columns = [r[1] for r in conn.execute("PRAGMA table_info(rooms)")]
    if columns and "kind" not in columns:
        conn.close()
        raise SystemExit(f"{path or DEFAULT_DB} is from an older version. Move it away and start again.")
    conn.executescript(SCHEMA)
    return conn


def next_batch_id(conn, received_at: str) -> str:
    """Batch IDs look like FM-20261230-001. This is what the QR label will hold."""
    prefix = f"FM-{received_at[:10].replace('-', '')}-"
    last = conn.execute(
        "SELECT MAX(CAST(substr(batch_id, ?) AS INTEGER)) FROM batches WHERE batch_id LIKE ?",
        (len(prefix) + 1, prefix + "%"),
    ).fetchone()[0]
    return f"{prefix}{(last or 0) + 1:03d}"


def add_batch(conn, product: str, quantity_kg: float, grade: str, received_at: str = None) -> str:
    """Insert one row. It has no room yet."""
    received_at = received_at or utc_now()
    expires_on = None
    if grade in EXPIRY_DAYS:
        day = date.fromisoformat(received_at[:10]) + timedelta(days=EXPIRY_DAYS[grade])
        expires_on = day.isoformat()
    batch_id = next_batch_id(conn, received_at)
    with conn:
        conn.execute(
            "INSERT INTO batches (batch_id, product, quantity_kg, grade, received_grade,"
            " received_at, expires_on) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (batch_id, product, quantity_kg, grade, grade, received_at, expires_on),
        )
    return batch_id


def room_for(conn, product: str, grade: str) -> str:
    if grade == "bad":
        return GARBAGE
    row = conn.execute("SELECT room_id FROM allocation WHERE product = ? AND grade = ?",
                       (product, grade)).fetchone()
    if row is None:
        raise ValueError(f"no {grade} room takes {product}")
    return row["room_id"]


def stock(conn, product: str) -> list:
    """Packs that can be dispatched: moderate first, then soonest expiry."""
    return conn.execute(
        "SELECT * FROM batches WHERE product = ? AND room_id IS NOT NULL AND room_id <> ?"
        " AND dispatched_at IS NULL ORDER BY grade <> 'moderate', expires_on, batch_id",
        (product, GARBAGE),
    ).fetchall()
