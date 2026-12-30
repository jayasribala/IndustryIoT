"""The work of the three modules, plus alerts and the setpoint approvals."""

import random
from datetime import date, datetime, timedelta, timezone

from . import db

GRADES = ("good", "moderate", "bad")
SHOCK_LIMIT_G = 2.5
TILT_LIMIT_DEG = 45
TRANSPORT_WARM_LIMIT_C = 5  # degrees above the product's storage maximum
TEMP_MARGIN_C = 1.0
RH_MARGIN = 5.0


def _batch(conn, batch_id):
    row = conn.execute("SELECT * FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
    if row is None:
        raise ValueError(f"batch {batch_id} not found")
    return row


def raise_alert(conn, subject, kind, message):
    """One open alert per subject and kind."""
    with conn:
        conn.execute(
            "INSERT INTO alerts (ts, subject, kind, message) SELECT ?, ?, ?, ? WHERE NOT EXISTS"
            " (SELECT 1 FROM alerts WHERE subject = ? AND kind = ? AND cleared_at IS NULL)",
            (db.utc_now(), subject, kind, message, subject, kind),
        )
        conn.execute(  # an open alert shows the latest figures
            "UPDATE alerts SET message = ? WHERE subject = ? AND kind = ? AND cleared_at IS NULL",
            (message, subject, kind),
        )


def clear_alert(conn, subject, kind):
    with conn:
        conn.execute(
            "UPDATE alerts SET cleared_at = ? WHERE subject = ? AND kind = ? AND cleared_at IS NULL",
            (db.utc_now(), subject, kind),
        )


# Module 1: receive, separate, pack

def receive(conn, product, quantity_kg, grade, rng=random, received_at=None):
    """Record one graded batch. Good and moderate are packed and sent to the package check."""
    if not conn.execute("SELECT 1 FROM products WHERE name = ?", (product,)).fetchone():
        raise ValueError(f"product {product!r} not found")
    if grade not in GRADES:
        raise ValueError("grade must be good, moderate or bad")
    if not 0 < quantity_kg <= 100000:
        raise ValueError("weight must be between 0 and 100000 kg")
    batch_id = db.add_batch(conn, product, quantity_kg, grade, received_at)
    if grade != "bad":
        # Simulated transport tracker: about one trip in five has a rough knock.
        rough = rng.random() < 0.2
        warm = rng.random() < 0.1
        low, high = conn.execute("SELECT temp_min_c, temp_max_c FROM products WHERE name = ?",
                                 (product,)).fetchone()
        with conn:
            conn.execute(
                "INSERT INTO tracker (batch_id, max_shock_g, max_tilt_deg, max_temp_c)"
                " VALUES (?, ?, ?, ?)",
                (batch_id,
                 round(rng.uniform(2.8, 4.5) if rough else rng.uniform(0.4, 2.0), 2),
                 round(rng.uniform(3, 30), 1),
                 round(rng.uniform(high + 6, high + 12) if warm else rng.uniform(low, high + 3), 1)),
            )
    return batch_id


def receive_lot(conn, product, received_on, kg_by_grade, rng=random):
    """Record a delivery as one batch per grade that has any weight."""
    day = date.fromisoformat(received_on)
    if day > date.today():
        raise ValueError("the received date cannot be in the future")
    amounts = {g: float(kg_by_grade.get(g) or 0) for g in GRADES}
    if any(not 0 <= kg <= 100000 for kg in amounts.values()) or not sum(amounts.values()):
        raise ValueError("enter a weight between 0 and 100000 kg, with at least one above 0")
    received_at = f"{day.isoformat()}T{db.utc_now()[11:]}"
    return [{"grade": g, "kg": kg,
             "batch_id": receive(conn, product, kg, g, rng, received_at)}
            for g, kg in amounts.items() if kg]


# Module 2: package check

def sensor_faults(log, temp_max_c):
    """What the tracker log alone says is wrong."""
    if log is None or log["max_shock_g"] is None:
        return []
    faults = []
    if log["max_shock_g"] > SHOCK_LIMIT_G:
        faults.append(f"shock {log['max_shock_g']} g is over {SHOCK_LIMIT_G} g")
    if log["max_tilt_deg"] > TILT_LIMIT_DEG:
        faults.append(f"tilt {log['max_tilt_deg']} deg is over {TILT_LIMIT_DEG} deg")
    limit = temp_max_c + TRANSPORT_WARM_LIMIT_C
    if log["max_temp_c"] > limit:
        faults.append(f"temperature {log['max_temp_c']} C is over {limit:g} C")
    return faults


def check_package(conn, batch_id, photo):
    """Either the tracker log or the picture can mark a package damaged."""
    batch = _batch(conn, batch_id)
    if batch["grade"] == "bad":
        raise ValueError(f"batch {batch_id} was rejected at receiving")
    if batch["package_status"]:
        raise ValueError(f"batch {batch_id} was already checked")
    log = conn.execute("SELECT * FROM tracker WHERE batch_id = ?", (batch_id,)).fetchone()
    temp_max = conn.execute("SELECT temp_max_c FROM products WHERE name = ?",
                            (batch["product"],)).fetchone()[0]
    reasons = sensor_faults(log, temp_max)
    # A package can fail on sensors alone, but it can never pass without being looked at.
    if photo not in ("good", "damaged") and not (photo == "not checked" and reasons):
        raise ValueError("say whether the picture shows the package as good or damaged")
    if photo == "damaged":
        reasons.append("picture shows damage")
    verdict = "damaged" if reasons else "good"
    reason = "; ".join(reasons)
    with conn:
        conn.execute("UPDATE batches SET package_status = ? WHERE batch_id = ?", (verdict, batch_id))
        conn.execute("UPDATE tracker SET checked_at = ?, reason = ? WHERE batch_id = ?",
                     (db.utc_now(), reason, batch_id))
    if verdict == "damaged":
        raise_alert(conn, batch_id, "damaged", f"{batch_id} damaged: {reason}. Raise a claim.")
    return {"verdict": verdict, "reason": reason}


def resolve_damaged(conn, batch_id, action):
    """Reject the batch, or repack it so that it can be checked again."""
    if _batch(conn, batch_id)["package_status"] != "damaged":
        raise ValueError(f"batch {batch_id} is not marked damaged")
    if action not in ("reject", "repack"):
        raise ValueError("action must be reject or repack")
    with conn:
        conn.execute("UPDATE tracker SET action = ? WHERE batch_id = ?", (action, batch_id))
        if action == "repack":
            conn.execute("UPDATE batches SET package_status = NULL WHERE batch_id = ?", (batch_id,))
            conn.execute(  # a new pack starts a clean log, at storage temperature
                "UPDATE tracker SET max_shock_g = 0, max_tilt_deg = 0, max_temp_c ="
                " (SELECT p.temp_max_c FROM batches b JOIN products p ON p.name = b.product"
                "  WHERE b.batch_id = ?) WHERE batch_id = ?", (batch_id, batch_id))
    clear_alert(conn, batch_id, "damaged")


# Module 3: smart storage and energy

def use_by(received_at, shelf_life_days, grade):
    """Moderate produce is given half the shelf life of good produce."""
    days = shelf_life_days / 2 if grade == "moderate" else shelf_life_days
    return datetime.fromisoformat(received_at) + timedelta(days=days)


def ready_room(conn, product):
    """A room for this product whose approved setpoint is safe for it, or None."""
    row = conn.execute(
        "SELECT r.room_id FROM rooms r JOIN products p ON p.name = r.product"
        " WHERE r.product = ? AND r.setpoint_c BETWEEN p.temp_min_c AND p.temp_max_c"
        " ORDER BY r.room_id", (product,)).fetchone()
    return row and row["room_id"]


def store(conn, batch_id):
    """Put a passed batch in the room set up for its product."""
    batch = _batch(conn, batch_id)
    if batch["room_id"]:
        raise ValueError(f"batch {batch_id} is already in room {batch['room_id']}")
    room_id = ready_room(conn, batch["product"])
    if room_id is None:
        raise ValueError(f"no room is ready for {batch['product']}")
    db.store_batch(conn, batch_id, room_id)
    return room_id


def auto_store(conn):
    """Store every passed batch that has a ready room."""
    for b in conn.execute(
        "SELECT batch_id, product FROM batches WHERE package_status = 'good'"
        " AND room_id IS NULL AND dispatched_at IS NULL AND grade <> 'bad'"
    ).fetchall():
        if ready_room(conn, b["product"]):
            store(conn, b["batch_id"])


def dispatch(conn, product, destination, vehicle, hours, kg):
    """Send out `kg` of a product, soonest use-by first, splitting a batch if needed."""
    destination, vehicle = destination.strip(), vehicle.strip()
    if not destination or not vehicle:
        raise ValueError("destination and vehicle are needed")
    if not 0 < hours <= 2000:
        raise ValueError("travel time must be between 0 and 2000 hours")
    if not 0 < kg <= 1000000:
        raise ValueError("enter how many kg to send")
    now = datetime.now(timezone.utc)
    life = conn.execute("SELECT shelf_life_days FROM products WHERE name = ?", (product,)).fetchone()
    stock = [(use_by(b["received_at"], life[0], b["grade"]), b["batch_id"], b)
             for b in db.fifo_stock(conn, product)] if life else []
    fresh = [b for expires, _, b in sorted(stock, key=lambda x: x[:2]) if expires > now]
    available = round(sum(b["quantity_kg"] for b in fresh), 2)
    if kg > available:
        raise ValueError(f"only {available:g} kg of {product} is in date and in storage")
    order = (now.isoformat(timespec="seconds"), destination[:80], vehicle[:40],
             (now + timedelta(hours=hours)).isoformat(timespec="seconds"))
    sent, left = [], round(kg, 2)
    for b in fresh:
        if left <= 0:
            break
        take = min(left, b["quantity_kg"])
        batch_id = b["batch_id"]
        with conn:
            if take < b["quantity_kg"]:  # the rest stays in the room
                batch_id = db.next_batch_id(conn, b["received_at"])
                conn.execute("UPDATE batches SET quantity_kg = ? WHERE batch_id = ?",
                             (round(b["quantity_kg"] - take, 2), b["batch_id"]))
                conn.execute(
                    "INSERT INTO batches (batch_id, product, quantity_kg, grade, package_status,"
                    " room_id, received_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (batch_id, product, take, b["grade"], b["package_status"],
                     b["room_id"], b["received_at"]))
            conn.execute("UPDATE batches SET dispatched_at = ?, destination = ?, vehicle = ?,"
                         " eta = ? WHERE batch_id = ?", (*order, batch_id))
        clear_alert(conn, b["batch_id"], "shelf_life")
        sent.append({"batch_id": batch_id, "kg": take})
        left = round(left - take, 2)
    return sent


def assign_room(conn, room_id, product):
    """Give an empty room to another product. The new setpoint still needs approval."""
    room = conn.execute("SELECT * FROM rooms WHERE room_id = ?", (room_id,)).fetchone()
    item = conn.execute("SELECT * FROM products WHERE name = ?", (product,)).fetchone()
    if room is None or item is None:
        raise ValueError("room or product not found")
    if conn.execute("SELECT 1 FROM batches WHERE room_id = ? AND dispatched_at IS NULL",
                    (room_id,)).fetchone():
        raise ValueError(f"room {room_id} still has stock")
    with conn:
        conn.execute("UPDATE rooms SET product = ? WHERE room_id = ?", (product, room_id))
        conn.execute("UPDATE proposals SET status = 'rejected'"
                     " WHERE room_id = ? AND status = 'pending'", (room_id,))
        conn.execute(
            "INSERT INTO proposals (room_id, setpoint_c, setpoint_rh, reason) VALUES (?, ?, ?, ?)",
            (room_id, (item["temp_min_c"] + item["temp_max_c"]) / 2,
             (item["rh_min"] + item["rh_max"]) / 2, f"room now holds {product}"),
        )


def decide_proposal(conn, proposal_id, approve):
    p = conn.execute(
        "SELECT p.*, pr.temp_min_c, pr.temp_max_c FROM proposals p JOIN rooms r USING (room_id)"
        " JOIN products pr ON pr.name = r.product WHERE p.id = ? AND p.status = 'pending'",
        (proposal_id,),
    ).fetchone()
    if p is None:
        raise ValueError("no pending proposal with that number")
    # Stands in for the hard limit inside the cold-room controller.
    if approve and not p["temp_min_c"] <= p["setpoint_c"] <= p["temp_max_c"]:
        raise ValueError("setpoint is outside the safe range for this product")
    with conn:
        if approve:
            conn.execute("UPDATE rooms SET setpoint_c = ?, setpoint_rh = ? WHERE room_id = ?",
                         (p["setpoint_c"], p["setpoint_rh"], p["room_id"]))
        conn.execute("UPDATE proposals SET status = ? WHERE id = ?",
                     ("approved" if approve else "rejected", proposal_id))


# Alerts

def check_alerts(conn):
    """Raise or clear room and shelf-life alerts. An alert needs three bad readings in a row."""
    rooms = conn.execute(
        "SELECT r.room_id, p.* FROM rooms r JOIN products p ON p.name = r.product").fetchall()
    for room in rooms:
        last = conn.execute("SELECT temp_c, rh FROM readings WHERE room_id = ?"
                            " ORDER BY ts DESC LIMIT 3", (room["room_id"],)).fetchall()
        if len(last) < 3:
            continue
        checks = (
            ("temperature", "temp_c", room["temp_min_c"], room["temp_max_c"], TEMP_MARGIN_C, "C"),
            ("humidity", "rh", room["rh_min"], room["rh_max"], RH_MARGIN, "%"),
        )
        for kind, column, low, high, margin, unit in checks:
            values = [r[column] for r in last]
            if all(v > high + margin or v < low - margin for v in values):
                raise_alert(conn, room["room_id"], kind,
                            f"{room['room_id']} {kind} {values[0]:.1f} {unit} is outside"
                            f" {low:g} to {high:g} {unit} for {room['name']}")
            elif all(low - margin <= v <= high + margin for v in values):
                clear_alert(conn, room["room_id"], kind)
    now = datetime.now(timezone.utc)
    for b in conn.execute(
        "SELECT b.batch_id, b.received_at, b.grade, p.shelf_life_days FROM batches b JOIN products p"
        " ON p.name = b.product WHERE b.room_id IS NOT NULL AND b.dispatched_at IS NULL"
    ).fetchall():
        if now > use_by(b["received_at"], b["shelf_life_days"], b["grade"]):
            raise_alert(conn, b["batch_id"], "shelf_life", f"{b['batch_id']} is past its shelf life")


# Everything the screens show

def snapshot(conn):
    def rows(sql, *args):
        return [dict(r) for r in conn.execute(sql, args).fetchall()]

    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    rooms = rows(
        "SELECT r.*, p.temp_min_c, p.temp_max_c, p.rh_min, p.rh_max FROM rooms r"
        " JOIN products p ON p.name = r.product ORDER BY r.room_id")
    for room in rooms:
        rid = room["room_id"]
        history = rows("SELECT temp_c, rh, door_open FROM readings WHERE room_id = ?"
                       " ORDER BY ts DESC LIMIT 60", rid)
        room["now"] = history[0] if history else None
        room["history"] = [h["temp_c"] for h in reversed(history)]
        room["stock_kg"] = conn.execute(
            "SELECT COALESCE(SUM(quantity_kg), 0) FROM batches"
            " WHERE room_id = ? AND dispatched_at IS NULL", (rid,)).fetchone()[0]
        room["energy_24h"] = round(conn.execute(
            "SELECT COALESCE(SUM(energy_kwh), 0) FROM readings WHERE room_id = ? AND ts >= ?",
            (rid, since)).fetchone()[0], 1)
        room["kwh_per_tonne"] = (round(room["energy_24h"] / (room["stock_kg"] / 1000), 1)
                                 if room["stock_kg"] else None)
        room["alert"] = bool(conn.execute(
            "SELECT 1 FROM alerts WHERE subject = ? AND cleared_at IS NULL", (rid,)).fetchone())
    batches = rows(
        "SELECT b.*, t.max_shock_g, t.max_tilt_deg, t.max_temp_c, t.reason, t.action,"
        " p.temp_max_c AS storage_max_c, p.shelf_life_days FROM batches b JOIN products p ON p.name = b.product"
        " LEFT JOIN tracker t USING (batch_id) ORDER BY b.batch_id DESC")
    now = datetime.now(timezone.utc)
    for batch in batches:
        expires = use_by(batch["received_at"], batch["shelf_life_days"], batch["grade"])
        batch["use_by"] = expires.isoformat(timespec="seconds")
        batch["days_left"] = (expires - now).days  # negative once expired
        batch["sensor_faults"] = sensor_faults(
            batch if batch["max_shock_g"] is not None else None, batch["storage_max_c"])
    return {
        "products": rows("SELECT * FROM products ORDER BY name"),
        "rooms": rooms,
        "batches": batches,
        "alerts": rows("SELECT * FROM alerts WHERE cleared_at IS NULL ORDER BY id DESC"),
        "proposals": rows("SELECT * FROM proposals WHERE status = 'pending' ORDER BY id"),
    }
