"""Minimal QR code for batch labels: version 1 (21x21), level L, mask 0, up to 17 bytes."""

SIZE = 21
DATA_CODEWORDS = 19
EC_CODEWORDS = 7
FORMAT_BITS = "111011111000100"  # level L, mask 0


def _mul(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return result


def _error_correction(data):
    generator, root = [1], 1
    for _ in range(EC_CODEWORDS):
        generator = [a ^ _mul(b, root) for a, b in zip(generator + [0], [0] + generator)]
        root = _mul(root, 2)
    remainder = [0] * EC_CODEWORDS
    for byte in data:
        factor = byte ^ remainder.pop(0)
        remainder.append(0)
        remainder = [r ^ _mul(g, factor) for r, g in zip(remainder, generator[1:])]
    return remainder


def codewords(text):
    raw = text.encode("ascii")
    if len(raw) > 17:
        raise ValueError("text is too long for this QR code")
    bits = "0100" + f"{len(raw):08b}" + "".join(f"{b:08b}" for b in raw)
    bits += "0" * min(4, DATA_CODEWORDS * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(DATA_CODEWORDS - len(data))]
    return data + _error_correction(data)


def matrix(text):
    """Rows of 0/1, where 1 is a dark square."""
    grid = [[None] * SIZE for _ in range(SIZE)]
    for top, left in ((0, 0), (0, SIZE - 7), (SIZE - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= top + r < SIZE and 0 <= left + c < SIZE:
                    ring = max(abs(r - 3), abs(c - 3))
                    grid[top + r][left + c] = int(ring not in (2, 4))
    for i in range(8, SIZE - 8):
        grid[6][i] = grid[i][6] = int(i % 2 == 0)
    first = [(8, c) for c in (0, 1, 2, 3, 4, 5, 7, 8)] + [(r, 8) for r in (7, 5, 4, 3, 2, 1, 0)]
    second = [(r, 8) for r in range(SIZE - 1, SIZE - 8, -1)] + [(8, c) for c in range(SIZE - 8, SIZE)]
    for cells in (first, second):
        for (r, c), bit in zip(cells, FORMAT_BITS):
            grid[r][c] = int(bit)
    grid[SIZE - 8][8] = 1

    bits = iter("".join(f"{b:08b}" for b in codewords(text)))
    column, upward = SIZE - 1, True
    while column > 0:
        if column == 6:  # the timing column is skipped
            column -= 1
        for r in (range(SIZE - 1, -1, -1) if upward else range(SIZE)):
            for c in (column, column - 1):
                if grid[r][c] is None:
                    grid[r][c] = int(next(bits, "0")) ^ int((r + c) % 2 == 0)
        column, upward = column - 2, not upward
    return grid


def svg(text):
    cells = "".join(f"M{c + 4} {r + 4}h1v1h-1z"
                    for r, row in enumerate(matrix(text)) for c, dark in enumerate(row) if dark)
    side = SIZE + 8  # includes the blank border scanners need
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}">'
            f'<rect width="{side}" height="{side}" fill="#fff"/><path d="{cells}" fill="#000"/></svg>')
