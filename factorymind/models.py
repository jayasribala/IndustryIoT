"""Pictures of good produce, one folder per product, that received lots are compared with.

Add them on the Receive screen, or copy .jpg / .png files into model_images/<product>/.
"""

import base64
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "model_images"
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def _folder(conn, product):
    if not conn.execute("SELECT 1 FROM products WHERE name = ?", (product,)).fetchone():
        raise ValueError(f"product {product!r} not found")
    return ROOT / product


def _file(conn, product, name):
    # Plain file names only, so a request cannot reach outside the folder.
    if not re.fullmatch(r"[\w\- ]+\.(jpe?g|png|webp)", name, re.IGNORECASE):
        raise ValueError("bad picture name")
    return _folder(conn, product) / name


def names(conn, product):
    folder = _folder(conn, product)
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.suffix.lower() in TYPES)


def read(conn, product, name):
    """(bytes, content type) of one picture."""
    path = _file(conn, product, name)
    if not path.is_file():
        raise ValueError("picture not found")
    return path.read_bytes(), TYPES[path.suffix.lower()]


def add(conn, product, data_url):
    """Save a JPEG sent by the browser as a data URL."""
    header, _, encoded = data_url.partition(",")
    data = base64.b64decode(encoded, validate=True)
    if header != "data:image/jpeg;base64" or not data.startswith(b"\xff\xd8"):
        raise ValueError("only pictures can be added")
    folder = _folder(conn, product)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"good_{time.time_ns()}.jpg"
    (folder / name).write_bytes(data)
    return name


def remove(conn, product, name):
    _file(conn, product, name).unlink(missing_ok=True)
