"""Draw stand-in tomato pictures so the grading can be tried without real photos.

Run:  python -m factorymind.sample_images
"""

import random
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RED, ORANGE, BROWN, GREEN = (214, 50, 38), (232, 170, 40), (74, 42, 24), (58, 125, 40)


def write_png(path, pixels):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    height, width = len(pixels), len(pixels[0])
    raw = b"".join(b"\0" + bytes(v for p in row for v in p) for row in pixels)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def blank(width, height):
    return [[(250, 250, 250)] * width for _ in range(height)]


def disc(pixels, cx, cy, radius, colour, shade=True):
    for y in range(max(0, cy - radius), min(len(pixels), cy + radius + 1)):
        for x in range(max(0, cx - radius), min(len(pixels[0]), cx + radius + 1)):
            d = ((x - cx) ** 2 + (y - cy) ** 2) / radius ** 2
            if d <= 1:
                k = 1.06 - 0.3 * d if shade else 1
                pixels[y][x] = tuple(min(255, int(c * k)) for c in colour)


def tomato(pixels, cx, cy, radius, colour=RED, rot=0, rng=random):
    disc(pixels, cx, cy, radius, colour)
    for _ in range(rot):
        disc(pixels, cx + rng.randint(-radius // 2, radius // 2),
             cy + rng.randint(-radius // 2, radius // 2), radius // 3, BROWN, False)
    disc(pixels, cx, cy - radius + 6, radius // 7, GREEN, False)


def main():
    rng = random.Random(7)
    for i in range(3):
        picture = blank(240, 240)
        tomato(picture, 120, 122, 90 - 6 * i, rng=rng)
        write_png(ROOT / "model_images" / "tomato" / f"demo_drawing_{i + 1}.png", picture)
    # 12 tomatoes: 8 good, 2 turning orange-yellow, 2 rotten
    picture = blank(640, 480)
    kinds = [(RED, 0)] * 8 + [(ORANGE, 0)] * 2 + [(BROWN, 0), (BROWN, 0)]
    rng.shuffle(kinds)
    for i, (colour, rot) in enumerate(kinds):
        tomato(picture, 85 + (i % 4) * 157, 85 + (i // 4) * 155, 62, colour, rot, rng)
    write_png(ROOT / "sample_photos" / "tomato_delivery.png", picture)
    print("Drew 3 model images and 1 delivery photo")


if __name__ == "__main__":
    main()
