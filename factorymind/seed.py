"""Load starting data: product profiles, cold rooms and sample batches.

The storage values are typical figures and are NOT yet checked against FAO,
USDA or APEDA, so every profile is saved with verified = 0.

Run:  python -m factorymind.seed
"""

from datetime import datetime, timedelta, timezone

from . import db

# name, category, temp min, temp max, RH min, RH max, shelf life (days)
PRODUCTS = [
    ("tomato", "vegetable", 10, 13, 85, 95, 14),
    ("onion", "vegetable", 0, 2, 65, 70, 180),
    ("potato", "vegetable", 7, 10, 90, 95, 150),
    ("carrot", "vegetable", 0, 2, 95, 100, 120),
    ("banana", "fruit", 13, 14, 90, 95, 21),
    ("mango", "fruit", 10, 13, 85, 90, 21),
    ("spinach", "leaf", 0, 2, 95, 100, 12),
    ("coriander", "leaf", 0, 2, 95, 100, 14),
]

ROOMS = {"R1": "tomato", "R2": "banana", "R3": "spinach", "R4": "onion",
         "R5": "potato", "R6": "mango"}

# product, kg, grade, days ago, room
SAMPLE_BATCHES = [
    ("tomato", 500, "good", 5, "R1"),
    ("tomato", 320, "good", 2, "R1"),
    ("tomato", 40, "bad", 2, None),
    ("banana", 800, "good", 4, "R2"),
    ("spinach", 120, "good", 1, "R3"),
    ("onion", 1500, "good", 20, "R4"),
]


def seed(conn) -> None:
    """Safe to run more than once: existing rows are left as they are."""
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO products (name, category, temp_min_c, temp_max_c,"
            " rh_min, rh_max, shelf_life_days) VALUES (?, ?, ?, ?, ?, ?, ?)",
            PRODUCTS,
        )
        for room_id, product in ROOMS.items():
            conn.execute(
                "INSERT OR IGNORE INTO rooms (room_id, product, setpoint_c, setpoint_rh)"
                " SELECT ?, name, (temp_min_c + temp_max_c) / 2, (rh_min + rh_max) / 2"
                " FROM products WHERE name = ?",
                (room_id, product),
            )
    if conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]:
        return
    now = datetime.now(timezone.utc)
    for product, kg, grade, days_ago, room_id in SAMPLE_BATCHES:
        received = (now - timedelta(days=days_ago)).isoformat(timespec="seconds")
        batch_id = db.add_batch(conn, product, kg, grade, received)
        if room_id:
            with conn:
                conn.execute("UPDATE batches SET package_status = 'good' WHERE batch_id = ?",
                             (batch_id,))
            db.store_batch(conn, batch_id, room_id)


if __name__ == "__main__":
    conn = db.connect()
    seed(conn)
    for table in ("products", "rooms", "batches"):
        print(f"{table}: {conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]}")
    conn.close()
