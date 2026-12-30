#!/usr/bin/env python3
"""Generate Capy fnOS app icons (sRGB PNG) with pure stdlib."""

import math
import os
import struct
import zlib


def clamp(v, a=0.0, b=1.0):
    return max(a, min(b, v))


def rounded_rect_alpha(x, y, s, radius):
    # x, y in [0, s]; returns coverage 0..1 with simple analytic rounding
    cx = min(max(x, radius), s - radius)
    cy = min(max(y, radius), s - radius)
    dx = x - cx
    dy = y - cy
    dist = math.hypot(dx, dy)
    if x < 0 or y < 0 or x > s or y > s:
        return 0.0
    if dx == 0 and dy == 0:
        return 1.0
    return clamp(radius - dist + 0.5)


def arc_alpha(x, y, s, r_outer, r_inner, a_start_deg, a_end_deg):
    cx = cy = s / 2.0
    dx = x - cx
    dy = y - cy
    d = math.hypot(dx, dy)
    if d < r_inner - 0.5 or d > r_outer + 0.5:
        return 0.0
    ang = math.degrees(math.atan2(dy, dx)) % 360.0
    if a_start_deg <= a_end_deg:
        inside_ang = a_start_deg <= ang <= a_end_deg
    else:
        inside_ang = ang >= a_start_deg or ang <= a_end_deg
    if not inside_ang:
        return 0.0
    edge = min(d - r_inner, r_outer - d) + 0.5
    return clamp(edge)


def render(size, scale=4):
    big = size * scale
    buf = [[(0, 0, 0, 0) for _ in range(size)] for _ in range(size)]
    s = float(big)
    radius = s * 0.22
    r_outer = s * 0.33
    r_inner = s * 0.20
    top = (255, 179, 71)
    bottom = (255, 122, 0)

    for py in range(size):
        for px in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(scale):
                for sx in range(scale):
                    x = px * scale + sx + 0.5
                    y = py * scale + sy + 0.5
                    a = rounded_rect_alpha(x, y, s, radius)
                    if a <= 0:
                        continue
                    t = y / s
                    r = top[0] * (1 - t) + bottom[0] * t
                    g = top[1] * (1 - t) + bottom[1] * t
                    b = top[2] * (1 - t) + bottom[2] * t
                    ca = arc_alpha(x, y, s, r_outer, r_inner, 50.0, 310.0)
                    if ca > 0:
                        r = r * (1 - ca) + 255 * ca
                        g = g * (1 - ca) + 255 * ca
                        b = b * (1 - ca) + 255 * ca
                    acc[0] += r * a
                    acc[1] += g * a
                    acc[2] += b * a
                    acc[3] += a
            n = scale * scale
            a_sum = acc[3]
            if a_sum <= 0:
                buf[py][px] = (0, 0, 0, 0)
            else:
                buf[py][px] = (
                    int(round(acc[0] / a_sum)),
                    int(round(acc[1] / a_sum)),
                    int(round(acc[2] / a_sum)),
                    int(round(255 * a_sum / n)),
                )
    return buf


def write_png(path, pixels):
    h = len(pixels)
    w = len(pixels[0])
    raw = bytearray()
    for row in pixels:
        raw.append(0)
        for r, g, b, a in row:
            raw.extend((r, g, b, a))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        c += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return c

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    # sRGB chunk
    srgb = struct.pack(">B", 0)
    data = sig + chunk(b"IHDR", ihdr) + chunk(b"sRGB", srgb) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    print(f"wrote {path} ({w}x{h}, {len(data)} bytes)")


def main():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "capydesktop")
    root = os.path.normpath(root)
    icon256 = os.path.join(root, "ICON_256.PNG")
    icon64 = os.path.join(root, "ICON.PNG")
    ui64 = os.path.join(root, "app", "ui", "images", "icon_64.png")
    ui256 = os.path.join(root, "app", "ui", "images", "icon_256.png")
    write_png(icon256, render(256, 3))
    write_png(icon64, render(64, 6))
    os.makedirs(os.path.dirname(ui64), exist_ok=True)
    with open(icon256, "rb") as f:
        b256 = f.read()
    with open(icon64, "rb") as f:
        b64 = f.read()
    for p, b in ((ui256, b256), (ui64, b64)):
        with open(p, "wb") as f:
            f.write(b)
        print(f"wrote {p} ({len(b)} bytes)")


if __name__ == "__main__":
    main()
