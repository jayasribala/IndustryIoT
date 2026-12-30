"""Chat assistant: matches a question to a read-only tool and words the answer.

It works on keywords, not a language model, so it needs no API key. The tools
are the ones in the plan; a model such as Claude could later call them instead.
"""

import re

NOT_FOUND = "Not found."
HELP = ("Ask me about stock (\"how much tomato do we have?\"), location (\"where is banana?\"),"
        " a room (\"room G4\" or \"M2\"), the garbage room or a delivery (\"delivery of FM-20261230-001\" or \"deliveries\").")


def get_stock(conn, product=None):
    sql = ("SELECT product, room_id, grade, SUM(quantity_kg) AS kg, MIN(expires_on) AS expiry"
           " FROM batches WHERE room_id IS NOT NULL AND room_id <> 'GARBAGE'"
           " AND dispatched_at IS NULL")
    args = ()
    if product:
        sql, args = sql + " AND product = ?", (product,)
    return conn.execute(sql + " GROUP BY product, room_id, grade ORDER BY product, grade DESC",
                        args).fetchall()


def get_room_details(conn, room_id):
    return conn.execute(
        "SELECT r.*, x.temp_c, x.rh, x.door_open, (SELECT group_concat(product, ', ')"
        " FROM allocation a WHERE a.room_id = r.room_id) AS products FROM rooms r"
        " LEFT JOIN readings x ON x.room_id = r.room_id WHERE r.room_id = ?"
        " ORDER BY x.ts DESC LIMIT 1", (room_id,)).fetchone()


def get_garbage(conn):
    return conn.execute(
        "SELECT product, discard_reason, SUM(quantity_kg) AS kg FROM batches"
        " WHERE room_id = 'GARBAGE' AND disposed_at IS NULL"
        " GROUP BY product, discard_reason ORDER BY product").fetchall()


def get_delivery(conn, batch_id=None, product=None):
    sql = "SELECT * FROM batches WHERE dispatched_at IS NOT NULL"
    args = []
    for column, value in (("batch_id", batch_id), ("product", product)):
        if value:
            sql += f" AND {column} = ?"
            args.append(value)
    return conn.execute(sql + " ORDER BY dispatched_at DESC LIMIT 5", args).fetchall()


def _find_product(conn, text):
    for (name,) in conn.execute("SELECT name FROM products").fetchall():
        plural = name + ("es" if name.endswith(("o", "s")) else "s")
        if re.search(rf"\b({name}|{plural})\b", text):
            return name
    return None


def answer(conn, question):
    text = question.lower()
    product = _find_product(conn, text)
    batch = re.search(r"fm-\d{8}-\d{3,}", text)
    room = re.search(r"\b([gm])\s*-?\s*(\d+)\b", text)

    if batch or re.search(r"deliver|dispatch|shipment|sent|eta|vehicle|destination", text):
        found = get_delivery(conn, batch.group().upper() if batch else None, product)
        return "\n".join(
            f"{d['batch_id']}: {d['quantity_kg']:g} kg {d['product']} to {d['destination']} by"
            f" {d['vehicle']}, sent {d['dispatched_at'][:16]} UTC, due {d['eta'][:16]} UTC"
            for d in found) or NOT_FOUND
    if re.search(r"garbage|expired|waste|thrown", text):
        return "\n".join(f"{g['product']}: {g['kg']:g} kg ({g['discard_reason']})"
                         for g in get_garbage(conn)) or "The garbage room is empty."
    if room:
        r = get_room_details(conn, f"{room.group(1).upper()}{room.group(2)}")
        if r is None:
            return NOT_FOUND
        now = (f"now {r['temp_c']:.1f} C and {r['rh']:.0f}% humidity, door"
               f" {'open' if r['door_open'] else 'closed'}") if r["temp_c"] is not None else "no readings"
        return (f"Room {r['room_id']} ({r['kind']}) takes {r['products']}: {now}."
                f" Setpoint {r['setpoint_c']:g} C, {r['setpoint_rh']:g}%.")
    if product or re.search(r"stock|available|products|have|inventory|where", text):
        found = get_stock(conn, product)
        if not found:
            return f"No {product} found in storage." if product else NOT_FOUND
        return "\n".join(
            f"{s['product']}: {s['kg']:g} kg {s['grade']} in room {s['room_id']}"
            f" (first expiry {s['expiry']})" for s in found)
    return f"{NOT_FOUND} {HELP}"
