#!/usr/bin/env python3
"""Cutest Dog Picture Showdown -- a golden puppy in a sunny meadow.

Draws one cute dog picture procedurally (pure stdlib, no network, no
external assets) and writes it as entry.png into MAKEFUN_OUTPUT_DIR.

The picture: a big-eyed golden retriever puppy with floppy ears, a red
polka-dot bandana and its tongue out, sitting in a sunny flower meadow
under a soft sky with butterflies. Flat-illustration style, warm colors,
built to read instantly as "cute dog" at any size.

Stdlib only: math, os, struct, zlib, binascii.
"""

import math
import os
import struct
import zlib
from binascii import crc32

W, H = 800, 600


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class Canvas:
    """Small RGB rasterizer with analytic edge anti-aliasing."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 3)

    def _blend(self, i, r, g, b, a):
        """Blend color (r, g, b) with coverage a (0..1) onto pixel i."""
        if a >= 1.0:
            self.px[i] = r
            self.px[i + 1] = g
            self.px[i + 2] = b
            return
        if a <= 0.0:
            return
        ia = 1.0 - a
        self.px[i] = int(r * a + self.px[i] * ia + 0.5)
        self.px[i + 1] = int(g * a + self.px[i + 1] * ia + 0.5)
        self.px[i + 2] = int(b * a + self.px[i + 2] * ia + 0.5)

    def fill_row(self, y, r, g, b):
        """Fill a whole scanline with one solid color (fast path)."""
        if 0 <= y < self.h:
            row = bytes((r, g, b)) * self.w
            off = y * self.w * 3
            self.px[off:off + self.w * 3] = row

    def vgrad(self, y0, y1, top, bot):
        """Vertical gradient between two RGB colors over rows y0..y1."""
        span = max(1, y1 - y0)
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            t = (y - y0) / span
            r = int(top[0] + (bot[0] - top[0]) * t + 0.5)
            g = int(top[1] + (bot[1] - top[1]) * t + 0.5)
            b = int(top[2] + (bot[2] - top[2]) * t + 0.5)
            self.fill_row(y, r, g, b)

    def disc(self, cx, cy, r, color, alpha=1.0):
        """Filled circle with a 1px soft edge."""
        self.ellipse(cx, cy, r, r, color, alpha=alpha)

    def ellipse(self, cx, cy, rx, ry, color, rot=0.0, alpha=1.0):
        """Filled ellipse (optionally rotated) with a soft edge."""
        r, g, b = color
        w, h = self.w, self.h
        # Bounding box of the rotated ellipse.
        if rot:
            cr, sr = math.cos(rot), math.sin(rot)
            ex = math.sqrt((rx * cr) ** 2 + (ry * sr) ** 2)
            ey = math.sqrt((rx * sr) ** 2 + (ry * cr) ** 2)
        else:
            cr, sr = 1.0, 0.0
            ex, ey = rx, ry
        x0 = max(0, int(cx - ex - 2))
        x1 = min(w - 1, int(cx + ex + 2))
        y0 = max(0, int(cy - ey - 2))
        y1 = min(h - 1, int(cy + ey + 2))
        k = min(rx, ry)  # pixels per unit of normalized radius
        irx, iry = 1.0 / rx, 1.0 / ry
        for y in range(y0, y1 + 1):
            dy = (y + 0.5 - cy)
            row = y * w * 3
            for x in range(x0, x1 + 1):
                dx = (x + 0.5 - cx)
                # Rotate the sample back into ellipse space.
                ux = (dx * cr + dy * sr) * irx
                uy = (-dx * sr + dy * cr) * iry
                s2 = ux * ux + uy * uy
                if s2 >= 1.44:  # clearly outside (1.2 in normalized units)
                    continue
                s = math.sqrt(s2)
                cov = clamp((1.0 - s) * k + 0.5, 0.0, 1.0)
                self._blend(row + x * 3, r, g, b, alpha * cov)

    def poly(self, pts, color, alpha=1.0):
        """Filled polygon (even-odd) with 2x2 supersampled edges."""
        r, g, b = color
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0 = max(0, int(min(xs) - 1))
        x1 = min(self.w - 1, int(max(xs) + 1))
        y0 = max(0, int(min(ys) - 1))
        y1 = min(self.h - 1, int(max(ys) + 1))
        n = len(pts)
        for y in range(y0, y1 + 1):
            row = y * w3(self.w)
            for x in range(x0, x1 + 1):
                inside = 0
                for oy in (0.25, 0.75):
                    for ox in (0.25, 0.75):
                        px = x + ox
                        py = y + oy
                        j = n - 1
                        hit = False
                        for i in range(n):
                            xi, yi = pts[i]
                            xj, yj = pts[j]
                            if (yi > py) != (yj > py):
                                xc = xi + (py - yi) / (yj - yi) * (xj - xi)
                                if px < xc:
                                    hit = not hit
                            j = i
                        if hit:
                            inside += 1
                if inside:
                    self._blend(row + x * 3, r, g, b, alpha * inside * 0.25)

    def line(self, x0, y0, x1, y1, width, color, alpha=1.0):
        """Thick line drawn as a chain of small discs."""
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(dist / max(1.0, width * 0.45)))
        rad = width / 2.0
        for i in range(steps + 1):
            t = i / steps
            self.disc(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                      rad, color, alpha=alpha)

    def arc(self, cx, cy, r, a0, a1, width, color, alpha=1.0):
        """Arc (angles in radians) drawn as short line segments."""
        span = a1 - a0
        steps = max(2, int(abs(span) * r / 6.0))
        px, py = cx + r * math.cos(a0), cy + r * math.sin(a0)
        for i in range(1, steps + 1):
            a = a0 + span * i / steps
            qx, qy = cx + r * math.cos(a), cy + r * math.sin(a)
            self.line(px, py, qx, qy, width, color, alpha=alpha)
            px, py = qx, qy


def w3(w):
    return w * 3


# ---------------------------------------------------------------- palette
SKY_TOP = (176, 221, 242)
SKY_BOT = (255, 240, 205)
SUN = (255, 214, 110)
SUN_GLOW = (255, 226, 150)
CLOUD = (255, 255, 255)
HILL_BACK = (124, 190, 96)
HILL_FRONT = (158, 216, 122)
GRASS = (110, 178, 88)
FUR = (242, 185, 92)
FUR_DARK = (216, 152, 60)
FUR_LIGHT = (251, 227, 176)
CREAM = (252, 238, 205)
BROWN = (74, 50, 38)
PINK = (245, 163, 163)
TONGUE = (242, 139, 139)
MOUTH = (122, 59, 46)
BANDANA = (228, 87, 76)
WHITE = (255, 255, 255)


def draw_cloud(c, cx, cy, s):
    c.ellipse(cx, cy, 46 * s, 20 * s, CLOUD, alpha=0.95)
    c.ellipse(cx - 30 * s, cy + 6 * s, 28 * s, 15 * s, CLOUD, alpha=0.95)
    c.ellipse(cx + 32 * s, cy + 6 * s, 30 * s, 16 * s, CLOUD, alpha=0.95)
    c.ellipse(cx + 2 * s, cy - 12 * s, 30 * s, 17 * s, CLOUD, alpha=0.95)


def draw_daisy(c, x, y, s=1.0):
    for k in range(5):
        a = -math.pi / 2 + k * (2 * math.pi / 5)
        c.disc(x + 9 * s * math.cos(a), y + 9 * s * math.sin(a),
               6.5 * s, WHITE)
    c.disc(x, y, 6 * s, (255, 196, 66))


def draw_tulip(c, x, y, s, color):
    c.ellipse(x, y - 6 * s, 8 * s, 10 * s, color)
    c.poly([(x - 8 * s, y - 8 * s), (x - 3 * s, y - 16 * s),
            (x + 1 * s, y - 9 * s), (x + 5 * s, y - 16 * s),
            (x + 8 * s, y - 8 * s)], color)
    c.line(x, y + 2 * s, x, y + 16 * s, 2.5 * s, GRASS)


def draw_grass_tuft(c, x, y, s=1.0):
    c.line(x - 5 * s, y, x - 8 * s, y - 13 * s, 2 * s, GRASS)
    c.line(x, y, x, y - 16 * s, 2 * s, GRASS)
    c.line(x + 5 * s, y, x + 8 * s, y - 12 * s, 2 * s, GRASS)


def draw_butterfly(c, cx, cy, s, color):
    c.ellipse(cx - 11 * s, cy - 6 * s, 12 * s, 9 * s, color, rot=-0.5)
    c.ellipse(cx + 11 * s, cy - 6 * s, 12 * s, 9 * s, color, rot=0.5)
    c.ellipse(cx - 9 * s, cy + 8 * s, 8 * s, 6 * s, color, rot=0.4)
    c.ellipse(cx + 9 * s, cy + 8 * s, 8 * s, 6 * s, color, rot=-0.4)
    c.line(cx, cy - 8 * s, cx, cy + 10 * s, 3 * s, BROWN)
    c.line(cx - 1 * s, cy - 8 * s, cx - 7 * s, cy - 17 * s, 1.6 * s, BROWN)
    c.line(cx + 1 * s, cy - 8 * s, cx + 7 * s, cy - 17 * s, 1.6 * s, BROWN)


def draw_eye(c, cx, cy):
    # Big glossy puppy eye: dark iris, two sparkle highlights.
    c.disc(cx, cy, 26, (58, 42, 30))
    c.disc(cx, cy, 19, (38, 26, 18))
    c.disc(cx - 7, cy - 8, 8, WHITE)
    c.disc(cx + 7, cy + 7, 3.5, WHITE, alpha=0.9)
    # Lashes: three tiny flicks on the upper outer edge.
    c.line(cx - 20, cy - 16, cx - 28, cy - 24, 2.5, BROWN)
    c.line(cx - 12, cy - 21, cx - 16, cy - 30, 2.5, BROWN)
    c.line(cx - 2, cy - 23, cx - 2, cy - 32, 2.5, BROWN)


def draw_puppy(c):
    # ---- tail (behind body, right side), wagging up: a thick curve that
    # starts at the body's edge so it reads as attached, not floating.
    c.line(512, 478, 548, 438, 30, FUR_DARK)
    c.line(548, 438, 566, 402, 28, FUR_DARK)
    c.disc(568, 392, 21, FUR_LIGHT)

    # ---- soft ground shadow
    c.ellipse(400, 566, 178, 16, (60, 90, 40), alpha=0.14)

    # ---- body: sitting golden pup
    c.ellipse(400, 468, 150, 106, FUR)
    c.ellipse(400, 492, 104, 76, FUR_LIGHT)  # cream belly/chest

    # ---- back paws peeking at the sides
    c.ellipse(272, 540, 40, 20, FUR_LIGHT)
    c.ellipse(528, 540, 40, 20, FUR_LIGHT)

    # ---- front paws
    c.ellipse(332, 538, 42, 24, CREAM)
    c.ellipse(468, 538, 42, 24, CREAM)
    for px in (332, 468):
        c.line(px - 8, 524, px - 8, 544, 2, (190, 150, 100), alpha=0.7)
        c.line(px + 8, 524, px + 8, 544, 2, (190, 150, 100), alpha=0.7)

    # ---- head
    c.disc(400, 296, 128, FUR)

    # ---- floppy ears (long, darker gold, hanging beside the head)
    c.ellipse(284, 306, 42, 96, FUR_DARK, rot=0.28)
    c.ellipse(516, 306, 42, 96, FUR_DARK, rot=-0.28)
    c.ellipse(288, 312, 24, 66, (232, 169, 79), rot=0.28)
    c.ellipse(512, 312, 24, 66, (232, 169, 79), rot=-0.28)

    # ---- forehead tuft: three little spikes on top
    c.poly([(372, 176), (384, 148), (394, 174), (404, 146),
            (414, 174), (426, 152), (430, 178)], FUR_DARK)

    # ---- muzzle + cheeks
    c.ellipse(400, 348, 78, 52, CREAM)
    c.disc(302, 342, 17, PINK, alpha=0.5)
    c.disc(498, 342, 17, PINK, alpha=0.5)

    # ---- eyes
    draw_eye(c, 344, 272)
    draw_eye(c, 456, 272)
    # happy raised brows
    c.line(322, 232, 360, 224, 5, FUR_DARK)
    c.line(440, 224, 478, 232, 5, FUR_DARK)

    # ---- nose: soft rounded triangle + shine
    c.poly([(378, 312), (422, 312), (412, 332), (400, 338),
            (388, 332)], BROWN)
    c.disc(392, 318, 5, WHITE, alpha=0.85)

    # ---- open happy mouth + tongue sticking out (bigger, rounder tongue
    # so the happy-puppy read survives at thumbnail size)
    c.ellipse(400, 366, 30, 17, MOUTH)
    c.ellipse(400, 386, 21, 26, TONGUE)
    c.line(400, 372, 400, 402, 2, (214, 96, 96))
    # smile creases from the nose down to the mouth corners
    c.arc(388, 340, 12, 0.35, 1.9, 2.5, BROWN)
    c.arc(412, 340, 12, 1.25, 2.8, 2.5, BROWN)

    # ---- red polka-dot bandana around the neck
    c.poly([(316, 396), (484, 396), (470, 428), (330, 428)], BANDANA)
    c.poly([(400, 424), (378, 452), (400, 470), (422, 452)], BANDANA)
    for dx, dy in ((-52, 408), (-18, 404), (18, 404), (52, 408),
                   (-34, 420), (0, 418), (34, 420)):
        c.disc(400 + dx, dy, 4.5, WHITE)
    c.disc(400, 444, 4.5, WHITE)


def draw_scene(c):
    # ---- sky (gradient runs the full height so no bare black row can
    # ever show through between the hills and the horizon)
    c.vgrad(0, H - 1, SKY_TOP, SKY_BOT)

    # ---- sun with glow
    c.disc(112, 92, 78, SUN_GLOW, alpha=0.35)
    c.disc(112, 92, 50, SUN)
    c.disc(100, 80, 16, (255, 232, 170), alpha=0.8)

    # ---- clouds
    draw_cloud(c, 320, 78, 1.0)
    draw_cloud(c, 580, 58, 0.8)
    draw_cloud(c, 690, 128, 0.65)

    # ---- rolling hills
    c.ellipse(150, 700, 520, 280, HILL_BACK)
    c.ellipse(680, 730, 540, 300, HILL_FRONT)

    # ---- butterflies
    draw_butterfly(c, 622, 158, 1.0, (255, 159, 67))
    draw_butterfly(c, 168, 176, 0.8, (255, 255, 255))

    # ---- the puppy (hero of the picture)
    draw_puppy(c)

    # ---- foreground flowers + grass
    draw_daisy(c, 92, 566, 1.0)
    draw_daisy(c, 716, 570, 1.1)
    draw_daisy(c, 648, 588, 0.9)
    draw_daisy(c, 152, 588, 0.9)
    draw_daisy(c, 258, 584, 0.85)  # one flower tucked by the puppy's paw
    draw_tulip(c, 210, 576, 1.0, (228, 87, 76))
    draw_tulip(c, 596, 580, 0.9, (236, 130, 180))
    draw_tulip(c, 60, 592, 0.9, (236, 130, 180))
    draw_tulip(c, 748, 592, 0.9, (228, 87, 76))
    for gx in (40, 120, 250, 300, 500, 560, 680, 760):
        draw_grass_tuft(c, gx, 596, 0.9)

    # ---- gentle vignette to pull the eye to the puppy
    for ring in range(6):
        t = ring / 6.0
        c.ellipse(400, 300, 470 + ring * 14, 350 + ring * 12,
                  (70, 60, 30), alpha=0.012 + 0.004 * t)


def write_png(path, c):
    """Encode the canvas as a plain RGB PNG (filter 0 scanlines)."""
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += c.px[y * stride:(y + 1) * stride]
    data = zlib.compress(bytes(raw), 6)

    def chunk(kind, payload):
        out = struct.pack(">I", len(payload)) + kind + payload
        out += struct.pack(">I", crc32(kind + payload) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", ihdr)
    png += chunk(b"IDAT", data)
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    os.chmod(path, 0o644)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "output")
    os.makedirs(out_dir, exist_ok=True)
    canvas = Canvas(W, H)
    draw_scene(canvas)
    write_png(os.path.join(out_dir, "entry.png"), canvas)


if __name__ == "__main__":
    main()
