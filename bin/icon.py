"""NOTE-3 (#682): draws the board's icon (static/images/icon-192.png, icon-512.png): five soft petals, the parallel work,
gather around a pale centre, me, on the aurora theme's night, in a rounded square (drawn by Codex, #684). Plain Python, no
image library: run it again after changing the drawing."""
import math
import os
import struct
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SS = 3  # samples per pixel side


def png(path, size, pixels):
    raw = b"".join(b"\0" + bytes(pixels[y * size * 4:(y + 1) * size * 4]) for y in range(size))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


LILAC = (0.72, 0.64, 1.0)
BLUE = (0.45, 0.73, 1.0)
TEAL = (0.25, 0.88, 0.70)
# five petals, one each 72 degrees from the top; the colours mirror around the teal one at the bottom right
PETALS = [(math.cos(a), math.sin(a), c) for a, c in zip(map(math.radians, (-90, -18, 54, 126, 198)), (LILAC, BLUE, TEAL, BLUE, LILAC))]


def sample(x, y):
    """The colour at (x, y) in a 24-unit square (the header icon's grid), with alpha: (r, g, b, a) in 0..1."""
    r = 5.2  # the square's corner
    dx, dy = max(r - x, 0, x - (24 - r)), max(r - y, 0, y - (24 - r))
    if dx * dx + dy * dy > r * r:
        return (0, 0, 0, 0)
    t = (x + y) / 48  # the night: deep blue to violet, corner to corner
    bg = (0.03 + 0.20 * t, 0.04 + 0.12 * t, 0.10 + 0.36 * t)
    dx, dy = x - 12, y - 12
    if dx * dx + dy * dy < 2.6 ** 2:  # the shared centre
        return (0.95, 0.94, 1.0, 1)
    for ux, uy, colour in PETALS:  # each oval tilted a little, so the petals curl around the centre
        along, across = dx * ux + dy * uy - 6.2, dy * ux - dx * uy
        u, v = (0.94 * along + 0.34 * across) / 2.85, (0.94 * across - 0.34 * along) / 2.25
        if u * u + v * v < 1:
            return (*colour, 1)
    return (*bg, 1)


def draw(size):
    out = []
    for py in range(size):
        for px in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(SS):
                for sx in range(SS):
                    c = sample((px + (sx + .5) / SS) * 24 / size, (py + (sy + .5) / SS) * 24 / size)
                    for i in range(3):
                        acc[i] += c[i] * c[3]
                    acc[3] += c[3]
            a = acc[3] / (SS * SS)
            rgb = [acc[i] / acc[3] if acc[3] else 0 for i in range(3)]
            out += [round(v * 255) for v in rgb] + [round(a * 255)]
    return out


if __name__ == "__main__":
    for n in (192, 512):
        png(os.path.join(ROOT, "static", "images", f"icon-{n}.png"), n, draw(n))
