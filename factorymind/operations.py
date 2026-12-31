"""Receiving, rooms, expiry, dispatch orders and alerts."""

from datetime import date, datetime, timedelta, timezone

from . import db

GRADES = ("good", "moderate", "bad")
TEMP_MARGIN_C = 1.0
RH_MARGIN = 5.0
MAX_DELIVERY_KG = 10000
DISTRICTS = (  # dispatch is within Tamil Nadu only
    "Ariyalur", "Chengalpattu", "Chennai", "Coimbatore", "Cuddalore", "Dharmapuri", "Dindigul",
    "Erode", "Kallakurichi", "Kancheepuram", "Kanniyakumari", "Karur", "Krishnagiri", "Madurai",
    "Mayiladuthurai", "Nagapattinam", "Namakkal", "Nilgiris", "Perambalur", "Pudukkottai",
    "Ramanathapuram", "Ranipet", "Salem", "Sivaganga", "Tenkasi", "Thanjavur", "Theni",
    "Thoothukudi", "Tiruchirappalli", "Tirunelveli", "Tirupathur", "Tiruppur", "Tiruvallur",
    "Tiruvannamalai", "Tiruvarur", "Vellore", "Viluppuram", "Virudhunagar",
)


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

def receive(conn, product, quantity_kg, grade, received_at=None):
    """Record one pack, which waits for a room, or one lot of bad produce."""
    if not conn.execute("SELECT 1 FROM products WHERE name = ?", (product,)).fetchone():
        raise ValueError(f"product {product!r} not found")
    if grade not in GRADES:
        raise ValueError("grade must be good, moderate or bad")
    if not 0 < quantity_kg <= (MAX_DELIVERY_KG if grade == "bad" else db.PACK_KG):
        raise ValueError(f"a pack holds up to {db.PACK_KG} kg")
    batch_id = db.add_batch(conn, product, quantity_kg, grade, received_at)
    if grade == "bad":
        with conn:
            conn.execute("UPDATE batches SET room_id = ?, discard_reason = 'bad quality'"
                         " WHERE batch_id = ?", (db.GARBAGE, batch_id))
    return batch_id


# Module 2: rooms are chosen, and their temperatures set, by hand

TEMP_LIMITS_C = (-2.0, 25.0)  # no room can be set outside these


def allot(conn, batch_id, room_id):
    """Put a waiting pack in a room, or move a stored pack to another one."""
    age_stock(conn)
    b = _batch(conn, batch_id)
    if b["dispatched_at"] or b["room_id"] == db.GARBAGE:
        raise ValueError(f"batch {batch_id} is no longer in storage")
    room = conn.execute("SELECT kind FROM rooms WHERE room_id = ?", (room_id,)).fetchone()
    if room is None or room["kind"] != b["grade"]:
        raise ValueError(f"choose a {b['grade']} quality room")
    with conn:
        conn.execute("UPDATE batches SET room_id = ? WHERE batch_id = ?", (room_id, batch_id))
    return room_id


def set_temperature(conn, room_id, temp_c):
    """Change a room's set temperature. Its safe range, used for alerts, moves with it."""
    room = conn.execute("SELECT * FROM rooms WHERE room_id = ? AND kind <> 'garbage'",
                        (room_id,)).fetchone()
    if room is None:
        raise ValueError(f"room {room_id} not found")
    low, high = TEMP_LIMITS_C
    if not low <= temp_c <= high:
        raise ValueError(f"temperature must be between {low:g} and {high:g} C")
    half = (room["temp_max_c"] - room["temp_min_c"]) / 2
    with conn:
        conn.execute("UPDATE rooms SET setpoint_c = ?, temp_min_c = ?, temp_max_c = ?"
                     " WHERE room_id = ?", (temp_c, temp_c - half, temp_c + half, room_id))
    clear_alert(conn, room_id, "temperature")  # it was judged against the old range
    return temp_c


def packs(kg):
    """Split a weight into packs of at most 50 kg."""
    full, rest = divmod(round(kg, 2), db.PACK_KG)
    rest = round(rest, 2)
    return [float(db.PACK_KG)] * int(full) + ([rest] if rest else [])


def receive_lot(conn, product, received_on, kg_by_grade):
    """Record a delivery: good and moderate in packs, bad as one lot."""
    day = date.fromisoformat(received_on)
    if day > date.today():
        raise ValueError("the received date cannot be in the future")
    amounts = {g: float(kg_by_grade.get(g) or 0) for g in GRADES}
    if (any(not 0 <= kg <= MAX_DELIVERY_KG for kg in amounts.values())
            or not 0 < sum(amounts.values()) <= MAX_DELIVERY_KG):
        raise ValueError(f"a delivery must be above 0 and at most {MAX_DELIVERY_KG} kg")
    received_at = f"{day.isoformat()}T{db.utc_now()[11:]}"
    made = [receive(conn, product, kg, grade, received_at)
            for grade, total in amounts.items() if total
            for kg in (packs(total) if grade != "bad" else [round(total, 2)])]
    age_stock(conn)  # an old delivery date may move or expire it at once
    result = []
    for batch_id in made:
        b = _batch(conn, batch_id)
        result.append({"batch_id": batch_id, "grade": b["grade"], "kg": b["quantity_kg"],
                       "room_id": b["room_id"], "expires_on": b["expires_on"],
                       "days_left": days_left(b["expires_on"])})
    return result


def days_left(expires_on, today=None):
    if not expires_on:
        return None
    return (date.fromisoformat(expires_on) - (today or date.today())).days


def age_stock(conn, today=None):
    """Expired packs go to the garbage room; good packs held 5 days become moderate."""
    today = today or date.today()
    held = conn.execute(
        "SELECT * FROM batches WHERE dispatched_at IS NULL AND grade <> 'bad'"
        " AND (room_id IS NULL OR room_id <> ?)", (db.GARBAGE,)).fetchall()
    for b in held:
        age = (today - date.fromisoformat(b["received_at"][:10])).days
        with conn:
            if days_left(b["expires_on"], today) <= 0:
                conn.execute("UPDATE batches SET room_id = ?, discard_reason = 'expired'"
                             " WHERE batch_id = ?", (db.GARBAGE, b["batch_id"]))
            elif b["grade"] == "good" and age >= db.GOOD_DAYS:
                # A pack still waiting for a room changes grade but gets no room.
                room_id = b["room_id"] and db.room_for(conn, b["product"], "moderate")
                conn.execute(
                    "UPDATE batches SET grade = 'moderate', room_id = ?, moved_on = ?"
                    " WHERE batch_id = ?",
                    (room_id, room_id and today.isoformat(), b["batch_id"]))


def empty_garbage(conn):
    """Mark everything in the garbage room as taken away."""
    with conn:
        count = conn.execute("UPDATE batches SET disposed_at = ? WHERE room_id = ?"
                             " AND disposed_at IS NULL", (db.utc_now(), db.GARBAGE)).rowcount
    return count


# Module 3: dispatch

def dispatch(conn, product, destination, vehicle, hours, kg):
    """Send out `kg` of a product, moderate packs first, splitting a pack if needed."""
    destination, vehicle = destination.strip(), vehicle.strip()
    if not destination or not vehicle:
        raise ValueError("destination and vehicle are needed")
    if not 0 < hours <= 2000:
        raise ValueError("travel time must be between 0 and 2000 hours")
    if not 0 < kg <= 1000000:
        raise ValueError("enter how many kg to send")
    age_stock(conn)
    held = db.stock(conn, product)
    available = round(sum(b["quantity_kg"] for b in held), 2)
    if kg > available:
        raise ValueError(f"only {available:g} kg of {product} is in date and in storage")
    now = datetime.now(timezone.utc)
    order = (now.isoformat(timespec="seconds"), destination[:80], vehicle[:40],
             (now + timedelta(hours=hours)).isoformat(timespec="seconds"))
    sent, left = [], round(kg, 2)
    for b in held:
        if left <= 0:
            break
        take = min(left, b["quantity_kg"])
        batch_id = b["batch_id"]
        with conn:
            if take < b["quantity_kg"]:  # the rest stays in the room
                batch_id = db.next_batch_id(conn, b["received_at"])
                conn.execute("UPDATE batches SET quantity_kg = ? WHERE batch_id = ?",
                             (round(b["quantity_kg"] - take, 2), b["batch_id"]))
                row = {**dict(b), "batch_id": batch_id, "quantity_kg": take}
                conn.execute(f"INSERT INTO batches ({', '.join(row)})"
                             f" VALUES ({', '.join('?' * len(row))})", list(row.values()))
            conn.execute("UPDATE batches SET dispatched_at = ?, destination = ?, vehicle = ?,"
                         " eta = ? WHERE batch_id = ?", (*order, batch_id))
        sent.append({"batch_id": batch_id, "kg": take})
        left = round(left - take, 2)
    return sent


def dispatch_order(conn, lines, district, place, vehicle, hours):
    """Fill an order for one or more products. All of it is sent, or none of it."""
    if district not in DISTRICTS:
        raise ValueError("choose a district in Tamil Nadu")
    wanted = {}
    for line in lines:
        kg = float(line["kg"])
        if not 0 < kg <= 1000000:
            raise ValueError("enter how many kg to send")
        wanted[line["product"]] = round(wanted.get(line["product"], 0) + kg, 2)
    if not wanted:
        raise ValueError("the order is empty")
    age_stock(conn)
    for product, kg in wanted.items():
        available = round(sum(b["quantity_kg"] for b in db.stock(conn, product)), 2)
        if kg > available:
            raise ValueError(f"only {available:g} kg of {product} is in date and in storage")
    place = place.strip()[:40]
    destination = ", ".join(filter(None, (place, district, "Tamil Nadu")))
    return [{"product": product, **sent}
            for product, kg in wanted.items()
            for sent in dispatch(conn, product, destination, vehicle, hours, kg)]


# Alerts

def check_alerts(conn):
    """Raise or clear room alerts. An alert needs three bad readings in a row."""
    rooms = conn.execute("SELECT * FROM rooms WHERE kind <> 'garbage'").fetchall()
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
                            f" {low:g} to {high:g} {unit}")
            elif all(low - margin <= v <= high + margin for v in values):
                clear_alert(conn, room["room_id"], kind)


def notices(conn):
    """What to tell the operator about packs that expired or became moderate."""
    found = []
    waiting = conn.execute("SELECT COUNT(*) FROM batches WHERE room_id IS NULL"
                           " AND dispatched_at IS NULL").fetchone()[0]
    if waiting:
        found.append(f"{waiting} pack(s) waiting for a room. See 2. Rooms.")
    for r in conn.execute(
        "SELECT DISTINCT b.product, r.room_id, r.setpoint_c FROM batches b"
        " JOIN rooms r USING (room_id) JOIN products p ON p.name = b.product"
        " WHERE b.dispatched_at IS NULL AND r.kind <> 'garbage'"
        " AND r.setpoint_c NOT BETWEEN p.temp_min_c AND p.temp_max_c"):
        found.append(f"{r['product']} is in {r['room_id']} at {r['setpoint_c']:g} C,"
                     " which does not suit it.")
    for r in conn.execute(
        "SELECT product, COUNT(*) AS n, SUM(quantity_kg) AS kg FROM batches WHERE room_id = ?"
        " AND discard_reason = 'expired' AND disposed_at IS NULL GROUP BY product", (db.GARBAGE,)):
        found.append(f"{r['product']}: {r['n']} pack(s), {r['kg']:g} kg expired."
                     " Take them to the garbage room.")
    for r in conn.execute(
        "SELECT product, room_id, COUNT(*) AS n, SUM(quantity_kg) AS kg FROM batches"
        " WHERE moved_on IS NOT NULL AND dispatched_at IS NULL AND room_id <> ?"
        " GROUP BY product, room_id", (db.GARBAGE,)):
        found.append(f"{r['product']}: {r['n']} good pack(s), {r['kg']:g} kg not dispatched in"
                     f" {db.GOOD_DAYS} days, now moderate in {r['room_id']}. Dispatch these first.")
    return found


# Everything the screens show

def snapshot(conn):
    def rows(sql, *args):
        return [dict(r) for r in conn.execute(sql, args).fetchall()]

    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    rooms = rows("SELECT * FROM rooms ORDER BY kind <> 'good', kind <> 'moderate', room_id")
    for room in rooms:
        rid = room["room_id"]
        room["products"] = ", ".join(r["product"] for r in rows(
            "SELECT product FROM allocation WHERE room_id = ? ORDER BY rowid", rid))
        history = rows("SELECT temp_c, rh, door_open FROM readings WHERE room_id = ?"
                       " ORDER BY ts DESC LIMIT 60", rid)
        room["now"] = history[0] if history else None
        room["history"] = [h["temp_c"] for h in reversed(history)]
        room["stock_kg"] = round(conn.execute(
            "SELECT COALESCE(SUM(quantity_kg), 0) FROM batches WHERE room_id = ?"
            " AND dispatched_at IS NULL AND disposed_at IS NULL", (rid,)).fetchone()[0], 2)
        room["energy_24h"] = round(conn.execute(
            "SELECT COALESCE(SUM(energy_kwh), 0) FROM readings WHERE room_id = ? AND ts >= ?",
            (rid, since)).fetchone()[0], 1)
        room["kwh_per_tonne"] = (round(room["energy_24h"] / (room["stock_kg"] / 1000), 1)
                                 if room["stock_kg"] else None)
        room["alert"] = bool(conn.execute(
            "SELECT 1 FROM alerts WHERE subject = ? AND cleared_at IS NULL", (rid,)).fetchone())
    batches = rows("SELECT * FROM batches ORDER BY batch_id DESC")
    for batch in batches:
        batch["days_left"] = days_left(batch["expires_on"])
    return {
        "products": rows("SELECT * FROM products ORDER BY name"),
        "rooms": rooms,
        "batches": batches,
        "allocation": rows("SELECT * FROM allocation"),
        "districts": list(DISTRICTS),
        "notices": notices(conn),
        "alerts": rows("SELECT * FROM alerts WHERE cleared_at IS NULL ORDER BY id DESC"),
    }
