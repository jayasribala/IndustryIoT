"""Results sent in by a sorting machine: kg of good, moderate and bad per product.

The machine posts JSON to /api/sorter, for example
    {"product": "onion", "good": 410, "moderate": 60, "bad": 30}
Each result is held until it is recorded, and can only be recorded once.
"""

import itertools

from . import db, operations

_waiting = {}  # product -> newest unrecorded result; lost if the app restarts
_ids = itertools.count(1)


def submit(conn, data):
    product = data["product"]
    if not conn.execute("SELECT 1 FROM products WHERE name = ?", (product,)).fetchone():
        raise ValueError(f"product {product!r} not found")
    kg = {g: round(float(data.get(g) or 0), 2) for g in operations.GRADES}
    if not all(0 <= v <= 100000 for v in kg.values()) or not sum(kg.values()):
        raise ValueError("weights must be between 0 and 100000 kg, with at least one above 0")
    _waiting[product] = {"id": next(_ids), "product": product, "at": db.utc_now(), **kg}
    return _waiting[product]


def latest(product):
    return _waiting.get(product)


def record(conn, data):
    """Record the waiting result as a delivery, using the machine's own weights."""
    result = _waiting.get(data["product"])
    if result is None or result["id"] != data["sorter_id"]:
        raise ValueError("that machine result was already recorded or replaced")
    batches = operations.receive_lot(conn, result["product"], data["received_on"], result)
    del _waiting[result["product"]]
    return batches
