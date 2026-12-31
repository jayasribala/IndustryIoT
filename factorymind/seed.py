"""Load starting data: product profiles, cold rooms and sample batches.

The storage values are typical figures and are NOT yet checked against FAO,
USDA or APEDA, so every profile is saved with verified = 0.

The app starts with an empty database. To fill it with sample batches, run:

    python -m factorymind.seed
"""

from datetime import date, timedelta

from . import db, operations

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

# room, kind, temp min, temp max, RH min, RH max, products it takes
ROOMS = [
    ("G1", "good", 0, 2, 95, 100, ("spinach", "coriander", "carrot")),
    ("G2", "good", 0, 2, 65, 70, ("onion",)),
    ("G3", "good", 7, 10, 90, 95, ("potato",)),
    ("G4", "good", 10, 13, 85, 90, ("tomato", "mango")),
    ("G5", "good", 13, 14, 90, 95, ("banana",)),
    # Three moderate rooms. Stock stays 3 days at most, so humidity is a compromise.
    ("M1", "moderate", 0, 2, 65, 100, ("spinach", "coriander", "carrot", "onion")),
    ("M2", "moderate", 9.5, 10.5, 85, 95, ("tomato", "mango", "potato")),
    ("M3", "moderate", 13, 14, 90, 95, ("banana",)),
]

# product, grade, kg, days ago
SAMPLE_DELIVERIES = [
    ("tomato", "good", 120, 0), ("tomato", "moderate", 70, 0), ("tomato", "bad", 15, 0),
    ("mango", "good", 100, 1), ("mango", "moderate", 60, 1), ("mango", "bad", 10, 1),
    ("potato", "good", 150, 2), ("potato", "moderate", 40, 2),
    ("banana", "good", 130, 3), ("banana", "moderate", 45, 1), ("banana", "bad", 12, 1),
    ("carrot", "good", 90, 1), ("coriander", "good", 40, 0), ("coriander", "bad", 8, 0),
    ("onion", "good", 200, 6),       # over 5 days: moves to a moderate room
    ("spinach", "moderate", 40, 4),  # over 3 days: goes to the garbage room
]


def seed(conn, samples=True) -> None:
    """Safe to run more than once: existing rows are left as they are."""
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO products (name, category, temp_min_c, temp_max_c,"
            " rh_min, rh_max, shelf_life_days) VALUES (?, ?, ?, ?, ?, ?, ?)",
            PRODUCTS,
        )
        conn.execute("INSERT OR IGNORE INTO rooms (room_id, kind) VALUES (?, 'garbage')",
                     (db.GARBAGE,))
        for room_id, kind, low, high, rh_low, rh_high, products in ROOMS:
            conn.execute(
                "INSERT OR IGNORE INTO rooms VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (room_id, kind, (low + high) / 2, (rh_low + rh_high) / 2,
                 low, high, rh_low, rh_high))
            conn.executemany("INSERT OR IGNORE INTO allocation VALUES (?, ?, ?)",
                             [(p, kind, room_id) for p in products])
    if not samples or conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]:
        return
    for product, grade, kg, days_ago in SAMPLE_DELIVERIES:
        day = (date.today() - timedelta(days=days_ago)).isoformat()
        for pack in operations.receive_lot(conn, product, day, {grade: kg}):
            if pack["room_id"] is None:  # samples go to the suggested room
                age = conn.execute("SELECT grade FROM batches WHERE batch_id = ?",
                                   (pack["batch_id"],)).fetchone()["grade"]
                operations.allot(conn, pack["batch_id"], db.room_for(conn, product, age))


if __name__ == "__main__":
    conn = db.connect()
    seed(conn)
    for table in ("products", "rooms", "batches"):
        print(f"{table}: {conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]}")
    conn.close()
