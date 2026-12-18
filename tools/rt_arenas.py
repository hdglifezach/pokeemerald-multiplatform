#!/usr/bin/env python3
"""Boss-arena background generator for src/rt_combat.c.

Procedurally draws 16 themed 240x160 arenas with PIL, converts each to GBA
BG data (4bpp tiles, up to 4 palettes of 16 BGR555 colours, index 0 unused,
exact-match tile dedupe) and writes src/data/rt_arenas.h.

Run from anywhere:  python tools/rt_arenas.py [--preview DIR]
Previews (3x PNG per arena, contact sheet, header round-trip) go to DIR.
Deterministic: every arena uses a fixed random seed.
"""
import math
import os
import random
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT_H = ROOT / "src" / "data" / "rt_arenas.h"
DEFAULT_PREVIEW = (r"C:\Users\hdgli\AppData\Local\Temp\claude\E--Scratch-emerald-pc"
                   r"\ce16bf38-5152-4af8-8420-e75121e5fc13\scratchpad\arenas")

W, H = 240, 160
FL = (16, 44, 223, 147)          # floor rect, inclusive
CX, CY = 120, 96                 # centre of the floor
MAX_TILES = 600

ARENA_ORDER = ["ROCK", "DOJO", "ELECTRIC", "LAVA", "NORMAL", "SKY", "PSYCHIC", "WATER",
               "DARK", "GHOST", "ICE", "DRAGON", "CHAMPION", "RIVAL", "MAGMA", "AQUA"]
ARENAS = {}


def arena(name):
    def deco(fn):
        ARENAS[name] = fn
        return fn
    return deco


# --------------------------------------------------------------------------
# drawing toolkit
# --------------------------------------------------------------------------
def K(h):
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mul(col, f):
    return tuple(max(0, min(255, int(v * f))) for v in col)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Cv:
    def __init__(self, w=W, h=H, seed=1):
        self.w, self.h = w, h
        self.im = Image.new("RGB", (w, h), (255, 0, 255))
        self.d = ImageDraw.Draw(self.im)
        self.r = random.Random(seed)

    def px(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.im.putpixel((x, y), c)

    def get(self, x, y):
        return self.im.getpixel((x, y))

    def rect(self, x0, y0, x1, y1, c):
        self.d.rectangle([x0, y0, x1, y1], fill=c)

    def box(self, x0, y0, x1, y1, c):
        self.d.rectangle([x0, y0, x1, y1], outline=c)

    def hl(self, x0, x1, y, c):
        self.d.line([(x0, y), (x1, y)], fill=c)

    def vl(self, x, y0, y1, c):
        self.d.line([(x, y0), (x, y1)], fill=c)

    def line(self, x0, y0, x1, y1, c):
        self.d.line([(x0, y0), (x1, y1)], fill=c)

    def ell(self, x0, y0, x1, y1, fill=None, outline=None):
        self.d.ellipse([x0, y0, x1, y1], fill=fill, outline=outline)

    def poly(self, pts, fill=None, outline=None):
        self.d.polygon(pts, fill=fill, outline=outline)

    def paste(self, other, x, y):
        self.im.paste(other.im, (x, y))

    def bevel(self, x0, y0, x1, y1, base, hi, lo):
        self.rect(x0, y0, x1, y1, base)
        self.hl(x0, x1 - 1, y0, hi)
        self.vl(x0, y0, y1 - 1, hi)
        self.hl(x0, x1, y1, lo)
        self.vl(x1, y0, y1, lo)

    def checker(self, x0, y0, x1, y1, c1, c2, ph=0):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.px(x, y, c1 if (x + y + ph) % 2 == 0 else c2)

    def speckle(self, x0, y0, x1, y1, c, n):
        for _ in range(n):
            self.px(self.r.randint(x0, x1), self.r.randint(y0, y1), c)

    def dim(self, x0, y0, x1, y1, f):
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            for x in range(max(0, x0), min(self.w, x1 + 1)):
                self.px(x, y, mul(self.get(x, y), f))

    def shadow_ell(self, x0, y0, x1, y1, f):
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        rx, ry = (x1 - x0 + 1) / 2.0, (y1 - y0 + 1) / 2.0
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if 0 <= x < self.w and 0 <= y < self.h:
                    if ((x + .5 - cx) / rx) ** 2 + ((y + .5 - cy) / ry) ** 2 <= 1.0:
                        self.px(x, y, mul(self.get(x, y), f))

    def recolor(self, x0, y0, x1, y1, mapping):
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            for x in range(max(0, x0), min(self.w, x1 + 1)):
                p = self.get(x, y)
                if p in mapping:
                    self.px(x, y, mapping[p])


def slabs(w, h, sw, sh, cols, hi, lo, rng, stagger=0, specks=None, nspeck=0, ox=0, oy=0, grout=None):
    """w x h Cv of sw x sh bevelled slabs; stagger = row shift (bricks)."""
    s = Cv(w, h)
    if grout:
        s.rect(0, 0, w - 1, h - 1, grout)
    gy = 0
    y = oy
    while y < h:
        x = ox - ((gy % 2) * stagger if stagger else 0)
        while x < w:
            col = rng.choice(cols)
            s.bevel(x, y, x + sw - 1, y + sh - 1, col, hi if hi else col, lo if lo else col)
            if specks and nspeck:
                for _ in range(nspeck):
                    s.px(x + rng.randint(1, sw - 2), y + rng.randint(1, sh - 2), rng.choice(specks))
            x += sw
        y += sh
        gy += 1
    return s


def center_mark(c, line, rx=28, ry=22, dash=False, shade=None, dot=True, circle=True, cline=True):
    """Gen-3 style subtle field marking: centre line and centre circle."""
    def draw(col, dy):
        if cline:
            for x in range(FL[0] + 2, FL[2] - 1):
                if not dash or (x // 4) % 2 == 0:
                    c.px(x, CY + dy, col)
        if circle:
            c.ell(CX - rx, CY - ry + dy, CX + rx, CY + ry + dy, outline=col)
            if dot:
                c.rect(CX - 1, CY - 1 + dy, CX, CY + dy, col)
    if shade is not None:
        draw(shade, 1)
    draw(line, 0)


def floor_shadow(c, f1=0.80, f2=0.90, left=True, right=False, top=True):
    """One-level wall shadow on the floor (single dim level keeps the palette small)."""
    x0, y0, x1, y1 = FL
    if top:
        c.dim(x0, y0, x1, y0 + 2, f1)
    if left:
        c.dim(x0, y0 + 3, x0 + 1, y1, f1)
    if right:
        c.dim(x1 - 1, y0 + 3, x1, y1, f1)


def flagstone(w, h, rng, cols, hi, lo, sx=28, sy=20, jitter=0.35):
    """Irregular bevelled flagstones (jittered voronoi)."""
    gx, gy = w // sx + 3, h // sy + 3
    seeds = {}
    for j in range(-1, gy):
        for i in range(-1, gx):
            seeds[(i, j)] = (int((i + 0.5 + rng.uniform(-jitter, jitter)) * sx),
                             int((j + 0.5 + rng.uniform(-jitter, jitter)) * sy), rng.choice(cols))
    cell = [[None] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            i0, j0 = x // sx, y // sy
            best = None
            for j in range(j0 - 1, j0 + 2):
                for i in range(i0 - 1, i0 + 2):
                    s_ = seeds[(i, j)]
                    d = (s_[0] - x) ** 2 + ((s_[1] - y) * 1.3) ** 2
                    if best is None or d < best[0]:
                        best = (d, (i, j))
            cell[y][x] = best[1]
    s = Cv(w, h)
    for y in range(h):
        for x in range(w):
            k = cell[y][x]
            col = seeds[k][2]
            if x + 1 < w and cell[y][x + 1] != k or y + 1 < h and cell[y + 1][x] != k:
                col = lo
            elif x > 0 and cell[y][x - 1] != k or y > 0 and cell[y - 1][x] != k:
                col = hi
            s.px(x, y, col)
    return s


def noise_walk(rng, n, amp=2, p=0.3):
    v, out = 0, []
    for _ in range(n):
        if rng.random() < p:
            v += rng.choice((-1, 1))
        v = max(-amp, min(amp, v))
        out.append(v)
    return out


def strata(c, x0, y0, x1, y1, edges, colors, hi, lo, amp=2, p=0.3):
    """Wavy horizontal bands (rock strata): colors has len(edges)+1 entries."""
    walks = [noise_walk(c.r, x1 - x0 + 1, amp, p) for _ in edges]
    for x in range(x0, x1 + 1):
        es = [edges[k] + walks[k][x - x0] for k in range(len(edges))]
        for y in range(y0, y1 + 1):
            band = sum(1 for e in es if y >= e)
            col = colors[band]
            for k, e in enumerate(es):
                h_ = hi[k] if isinstance(hi, list) else hi
                l_ = lo[k] if isinstance(lo, list) else lo
                if h_ and y == e:
                    col = h_
                elif l_ and y == e - 1:
                    col = l_
            c.px(x, y, col)


def boulder(c, cx, cy, rx, ry, o, d, m, l, h, shadow=0.72):
    c.shadow_ell(cx - rx + 2, cy - ry + 3, cx + rx + 3, cy + ry + 3, shadow)
    c.ell(cx - rx, cy - ry, cx + rx, cy + ry, fill=o)
    c.ell(cx - rx + 1, cy - ry + 1, cx + rx - 1, cy + ry - 1, fill=d)
    c.ell(cx - rx + 1, cy - ry + 1, cx + rx - 3, cy + ry - 3, fill=m)
    c.ell(cx - rx + 2, cy - ry + 2, cx + rx - 5, cy + ry - 5, fill=l)
    c.px(cx - rx + 3, cy - ry + 2, h)
    c.px(cx - rx + 2, cy - ry + 3, h)
    c.px(cx - rx + 3, cy - ry + 3, h)
    c.line(cx + 1, cy - 1, cx + 3, cy + 2, d)
    c.px(cx + 3, cy + 3, d)


def flame(c, x, y, h, outer, mid, inner):
    """Flame with base at (x, y) and tip h pixels up."""
    w = max(2, h // 2)
    c.poly([(x - w, y), (x - w + 1, y - h // 2), (x, y - h), (x + w - 1, y - h // 2), (x + w, y)], fill=outer)
    c.poly([(x - w + 1, y), (x, y - h + 2), (x + w - 1, y)], fill=mid)
    c.poly([(x - 1, y), (x, y - h // 2 - 1), (x + 1, y)], fill=inner)


def pillar(c, x0, y0, x1, y1, cols, o):
    """Vertical column; cols = [shadow, base, light, highlight]."""
    w = x1 - x0 + 1
    c.rect(x0, y0, x1, y1, cols[1])
    c.vl(x0, y0, y1, o)
    c.vl(x1, y0, y1, o)
    c.vl(x1 - 1, y0, y1, cols[0])
    c.vl(x0 + 1, y0, y1, cols[2])
    if w > 6:
        c.vl(x0 + 2, y0, y1, cols[3])
        c.vl(x1 - 2, y0, y1, cols[0])


def plant(c, x, y, pot, pot_hi, pot_lo, leaf, leaf_hi, leaf_lo, o):
    """Potted plant, (x, y) = bottom centre."""
    c.poly([(x - 4, y - 6), (x + 4, y - 6), (x + 3, y), (x - 3, y)], fill=pot, outline=o)
    c.hl(x - 3, x + 3, y - 5, pot_hi)
    c.vl(x - 3, y - 5, y - 2, pot_hi)
    c.vl(x + 2, y - 4, y - 1, pot_lo)
    for dx, dy, r in ((-4, -11, 3), (3, -12, 3), (0, -15, 4), (-1, -10, 3)):
        c.ell(x + dx - r, y + dy - r, x + dx + r, y + dy + r, fill=leaf, outline=o)
    for dx, dy, r in ((-4, -11, 3), (0, -15, 4)):
        c.ell(x + dx - r + 1, y + dy - r + 1, x + dx + r - 2, y + dy + r - 2, fill=leaf_hi)
    c.px(x + 2, y - 10, leaf_lo)
    c.px(x + 3, y - 13, leaf_lo)
    c.px(x - 1, y - 8, leaf_lo)


def candle(c, x, y, wax, wax_hi, wax_lo, fo, fm, fi, o, h=7):
    c.rect(x - 1, y - h, x + 1, y, wax)
    c.vl(x - 1, y - h, y, wax_hi)
    c.vl(x + 1, y - h, y, wax_lo)
    c.hl(x - 1, x + 1, y, o)
    c.vl(x - 2, y - h, y, o)
    c.vl(x + 2, y - h, y, o)
    c.hl(x - 1, x + 1, y - h - 1, o)
    flame(c, x, y - h - 2, 5, fo, fm, fi)


def cloud(c, cx, cy, w, h, white, light, shade, o=None):
    """Chunky pixel cloud centred on (cx, cy)."""
    puffs = [(-w * 0.30, 0.10 * h, w * 0.26, h * 0.42), (0.0, -0.20 * h, w * 0.30, h * 0.50),
             (w * 0.28, 0.12 * h, w * 0.26, h * 0.40), (0, 0.18 * h, w * 0.46, h * 0.32)]
    if o:
        for dx, dy, rx, ry in puffs:
            c.ell(int(cx + dx - rx - 1), int(cy + dy - ry - 1), int(cx + dx + rx + 1), int(cy + dy + ry + 1), fill=o)
    for dx, dy, rx, ry in puffs:
        c.ell(int(cx + dx - rx), int(cy + dy - ry), int(cx + dx + rx), int(cy + dy + ry), fill=shade)
    for dx, dy, rx, ry in puffs:
        c.ell(int(cx + dx - rx), int(cy + dy - ry), int(cx + dx + rx - 2), int(cy + dy + ry - 3), fill=light)
    for dx, dy, rx, ry in puffs:
        c.ell(int(cx + dx - rx + 1), int(cy + dy - ry + 1), int(cx + dx + rx - 4), int(cy + dy + ry - 5), fill=white)


def vgrad(c, x0, y0, x1, y1, cols, dither=True):
    """Vertical banded gradient with a dither at each band boundary."""
    n = len(cols)
    hgt = y1 - y0 + 1
    for y in range(y0, y1 + 1):
        t = (y - y0) * n / hgt
        k = min(n - 1, int(t))
        frac = t - k
        for x in range(x0, x1 + 1):
            col = cols[k]
            if dither and k < n - 1 and frac > 0.78 and (x + y) % 2 == 0:
                col = cols[k + 1]
            elif dither and k > 0 and frac < 0.22 and (x + y) % 2 == 1:
                col = cols[k - 1]
            c.px(x, y, col)


# --------------------------------------------------------------------------
# helpers shared by several arenas
# --------------------------------------------------------------------------
def mask_img():
    return Image.new("L", (W, H), 0)


def mask_has(m, x, y):
    return 0 <= x < W and 0 <= y < H and m.getpixel((x, y)) > 0


def mask_edge_dist(m, x, y, maxd):
    """Chebyshev distance from (x, y) to the nearest masked pixel (<= maxd) else None."""
    for d in range(1, maxd + 1):
        for dy in range(-d, d + 1):
            for dx in range(-d, d + 1):
                if max(abs(dx), abs(dy)) == d and mask_has(m, x + dx, y + dy):
                    return d
    return None


def liquid(c, m, cols, crust, rng, streaks=40, dark=14, sparks=10, rim=True):
    """Fill mask m with a liquid: cols = [deep, base, light, bright, spark]."""
    pts = [(x, y) for y in range(H) for x in range(W) if m.getpixel((x, y))]
    if not pts:
        return
    for (x, y) in pts:
        c.px(x, y, cols[1])
    for _ in range(dark):
        x, y = rng.choice(pts)
        for dx in range(rng.randint(3, 7)):
            if mask_has(m, x + dx, y):
                c.px(x + dx, y, cols[0])
    for _ in range(streaks):
        x, y = rng.choice(pts)
        for dx in range(rng.randint(2, 5)):
            if mask_has(m, x + dx, y) and mask_has(m, x + dx, y - 1):
                c.px(x + dx, y, cols[2])
    for _ in range(sparks):
        x, y = rng.choice(pts)
        for dx in range(rng.randint(1, 2)):
            if mask_has(m, x + dx, y):
                c.px(x + dx, y, cols[3])
    if rim:
        edge = []
        for (x, y) in pts:
            if not (mask_has(m, x - 1, y) and mask_has(m, x + 1, y) and mask_has(m, x, y - 1) and mask_has(m, x, y + 1)):
                edge.append((x, y))
        inner = []
        for (x, y) in pts:
            if (x, y) in edge:
                continue
            if not (mask_has(m, x - 1, y) and mask_has(m, x + 1, y) and mask_has(m, x, y - 1) and mask_has(m, x, y + 1)
                    and mask_has(m, x - 1, y - 1) and mask_has(m, x + 1, y + 1)):
                inner.append((x, y))
        for (x, y) in edge:
            c.px(x, y, crust[0])
        for (x, y) in inner:
            c.px(x, y, crust[1])


def diag_stripes(c, x0, y0, x1, y1, a, b, period=4, flip=False):
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            k = (x - y) if flip else (x + y)
            c.px(x, y, a if (k // period) % 2 == 0 else b)


# --------------------------------------------------------------------------
# ROCK - Roxanne
# --------------------------------------------------------------------------
@arena("ROCK")
def rock():
    c = Cv(seed=101)
    O, D, M, L, HI = K("2a1e16"), K("52402e"), K("77624a"), K("9c8660"), K("c4ae84")
    F0, F1, F2, F3 = K("c9b38b"), K("bba57d"), K("a78f68"), K("d9c8a0")
    c.rect(0, 0, W - 1, H - 1, M)
    # back wall (cliff face)
    strata(c, 0, 0, W - 1, 43, [9, 21, 33], [D, M, L, M], [None, HI, L], [None, D, O] if False else O, amp=2, p=0.35)
    for _ in range(9):
        x = c.r.choice(list(range(20, 92)) + list(range(150, 222)))
        y = c.r.randint(4, 30)
        for k in range(c.r.randint(5, 9)):
            c.px(x, y + k, O)
            c.px(x + 1, y + k, L)
            x += c.r.choice((0, 0, 1, -1))
    # side walls
    sed = [10, 22, 34, 48, 60, 74, 88, 100, 114, 128, 140, 152]
    cyc = [D, M, L, M, D, M, L, M, D, M, L, M, D]
    strata(c, 0, 0, 15, H - 1, sed, cyc, [None] * 12 and [M] * 12, O, amp=1, p=0.3)
    sc = [mul(x, 0.82) for x in cyc]
    strata(c, 224, 0, 239, H - 1, sed, sc, [M] * 12, O, amp=1, p=0.3)
    c.vl(15, 0, H - 1, O)
    c.vl(14, 44, 147, D)
    c.vl(224, 0, H - 1, O)
    c.vl(225, 44, 147, L)
    # front lip
    c.rect(16, 148, 223, 159, L)
    c.hl(0, W - 1, 148, O)
    c.hl(16, 223, 149, HI)
    for _ in range(40):
        c.px(c.r.randint(16, 223), c.r.randint(151, 159), c.r.choice((M, D, HI)))
    c.hl(0, W - 1, 159, D)
    # floor
    fs = flagstone(208, 104, random.Random(5), [F0, F0, F1, F0, F3], F3, F2)
    for _ in range(90):
        fs.px(fs.r.randint(0, 207), fs.r.randint(0, 103), F2)
    c.paste(fs, FL[0], FL[1])
    center_mark(c, F3, shade=F2)
    floor_shadow(c, 0.78, 0.9, right=True)
    # rubble + boulders
    for (bx, by, rx, ry) in ((8, 58, 6, 5), (232, 62, 6, 5), (8, 132, 6, 5), (232, 136, 6, 5), (40, 38, 7, 5), (206, 38, 7, 5)):
        boulder(c, bx, by, rx, ry, O, D, M, L, HI)
    boulder(c, 76, 154, 8, 5, O, D, M, L, HI)
    boulder(c, 186, 154, 7, 5, O, D, M, L, HI)
    return c.im


# --------------------------------------------------------------------------
# DOJO - Brawly
# --------------------------------------------------------------------------
@arena("DOJO")
def dojo():
    c = Cv(seed=102)
    WO, W1, W2, W3, W4 = K("2e1a10"), K("5a3822"), K("7e5232"), K("a07040"), K("c28e58")
    P0, P1, P2, PH, PL = K("c4905a"), K("b8854f"), K("cf9c64"), K("e2b87c"), K("8c5c36")
    MAT, MAT2, MH, NAVY, NAVY2 = K("e8d8a8"), K("dccb98"), K("f6ecc8"), K("2c4a8c"), K("4468b0")
    RED, REDH, REDL = K("c83434"), K("f06c60"), K("721c1c")
    # wall
    c.rect(0, 0, W - 1, 47, W2)
    for x in range(0, W, 24):
        c.vl(x, 0, 43, W1)
        c.vl(x + 1, 0, 43, W3)
    c.hl(0, W - 1, 0, W1)
    c.rect(0, 0, W - 1, 5, W1)
    c.hl(0, W - 1, 6, W3)
    c.hl(0, W - 1, 7, WO)
    c.rect(0, 36, W - 1, 43, W1)
    c.hl(0, W - 1, 36, W3)
    c.hl(0, W - 1, 37, W4)
    c.hl(0, W - 1, 43, WO)
    # windows with sea view
    for wx in (28, 172):
        c.rect(wx - 2, 9, wx + 43, 34, WO)
        c.rect(wx, 11, wx + 41, 32, K("78b8f0"))
        c.rect(wx, 11, wx + 41, 16, K("9acdf8"))
        c.rect(wx, 21, wx + 41, 32, K("3c82d0"))
        c.hl(wx, wx + 41, 21, K("e8f4ff"))
        for yy, off in ((24, 3), (28, 11), (31, 5)):
            for xx in range(wx + off, wx + 40, 14):
                c.hl(xx, xx + 4, yy, K("a8d4f8"))
                c.hl(xx + 1, xx + 3, yy - 1, K("e8f4ff"))
        c.vl(wx + 20, 11, 32, WO)
        c.vl(wx + 21, 11, 32, W3)
        c.hl(wx, wx + 41, 21, WO)
        c.hl(wx - 2, wx + 43, 35, W3)
    # sides
    for (x0, x1) in ((0, 15), (224, 239)):
        c.rect(x0, 0, x1, H - 1, W1)
        for y in range(44, 148, 12):
            c.hl(x0, x1, y, W2 if x0 == 0 else W1)
        for y in range(46, 148, 12):
            c.hl(x0, x1, y, W2)
    c.rect(0, 0, 15, 43, W1)
    c.rect(224, 0, 239, 43, W1)
    c.vl(15, 0, H - 1, WO)
    c.vl(14, 44, 147, W1)
    c.vl(224, 0, H - 1, WO)
    c.vl(225, 44, 147, W3)
    for y in range(44, 148, 12):
        c.hl(0, 14, y, WO)
        c.hl(226, 239, y, WO)
        c.hl(0, 13, y + 1, W3)
        c.hl(226, 239, y + 1, W3)
    # front beam
    c.rect(0, 148, W - 1, 159, W2)
    c.hl(0, W - 1, 148, WO)
    c.hl(0, W - 1, 149, W4)
    c.hl(0, W - 1, 150, W3)
    c.hl(0, W - 1, 158, W1)
    c.hl(0, W - 1, 159, WO)
    # floor planks
    rng = random.Random(7)
    fl = slabs(208, 104, 48, 8, [P0, P1, P2, P0], PH, PL, rng, stagger=24, specks=[PL, PH], nspeck=1)
    c.paste(fl, FL[0], FL[1])
    # ring mat
    mx0, my0, mx1, my1 = 36, 52, 203, 139
    c.rect(mx0, my0, mx1, my1, MAT)
    for x in range(mx0 + 3, mx1 - 2, 42):
        c.vl(x, my0 + 3, my1 - 3, MAT2)
        c.vl(x + 1, my0 + 3, my1 - 3, MH)
    for y in range(my0 + 3, my1 - 2, 28):
        pass
    c.box(mx0, my0, mx1, my1, NAVY)
    c.box(mx0 + 1, my0 + 1, mx1 - 1, my1 - 1, NAVY)
    c.box(mx0 + 2, my0 + 2, mx1 - 2, my1 - 2, NAVY2)
    c.hl(mx0 + 1, mx1 - 1, my0 + 1, NAVY2)
    c.vl(mx0 + 1, my0 + 1, my1 - 1, NAVY2)
    c.hl(mx0 + 3, mx1 - 3, CY, K("c4b280"))
    c.hl(mx0 + 3, mx1 - 3, CY + 1, MH)
    c.ell(CX - 28, CY - 22, CX + 28, CY + 22, outline=K("c4b280"))
    c.rect(CX - 1, CY - 1, CX, CY, K("c4b280"))
    # ring posts and ropes
    for (px_, py_) in ((30, 47), (209, 47), (30, 144), (209, 144)):
        c.rect(px_ - 1, py_ - 1, px_ + 3, py_ + 3, WO)
        c.rect(px_, py_, px_ + 2, py_ + 2, RED)
        c.px(px_, py_, REDH)
    for (a, b, y) in ((33, 207, 48), (33, 207, 145)):
        c.hl(a, b, y, RED)
        c.hl(a, b, y + 1, REDL)
        for xx in range(a + 2, b, 8):
            c.px(xx, y, REDH)
    for (x, a, b) in ((31, 50, 142), (210, 50, 142)):
        c.vl(x, a, b, RED)
        c.vl(x + 1, a, b, REDL)
    floor_shadow(c, 0.78, 0.9, right=True)
    return c.im


# --------------------------------------------------------------------------
# ELECTRIC - Wattson
# --------------------------------------------------------------------------
def conduit_h(c, x0, x1, y, dark, cy0, cy1, cy2, seg=6):
    c.hl(x0, x1, y - 1, dark)
    c.hl(x0, x1, y, cy1)
    c.hl(x0, x1, y + 1, dark)
    for x in range(x0 + 2, x1, seg * 2):
        c.hl(x, x + seg - 1, y, cy2)
        c.px(x + 1, y, cy0)


@arena("ELECTRIC")
def electric():
    c = Cv(seed=103)
    S0, S1, S2, S3, S4, S5 = K("1c2028"), K("383f4e"), K("566174"), K("7a879c"), K("a2afc2"), K("cfd9e6")
    YE, YE2, BK = K("f2c81c"), K("c4980c"), K("1e1e24")
    G0, G1, G2, G3 = K("1c78a8"), K("38d0f0"), K("98f4ff"), K("ffffff")
    F0, F1, FH, FL_ = K("98a6b8"), K("a6b4c6"), K("c6d2e0"), K("5c6a7c")
    # wall panels
    c.rect(0, 0, W - 1, 47, S2)
    for x in range(0, W, 30):
        c.bevel(x, 0, x + 29, 43, S2 if (x // 30) % 2 else mul(S2, 1.06), S3, S1)
        for (rx, ry) in ((x + 3, 3), (x + 26, 3), (x + 3, 38), (x + 26, 38)):
            c.px(rx, ry, S4)
            c.px(rx + 1, ry + 1, S1)
    c.rect(0, 0, W - 1, 8, S1)
    c.hl(0, W - 1, 8, S0)
    c.hl(0, W - 1, 1, S3)
    conduit_h(c, 0, W - 1, 5, S0, G1, G1, G2)
    c.rect(0, 38, W - 1, 43, S1)
    c.hl(0, W - 1, 38, S3)
    c.hl(0, W - 1, 43, S0)
    conduit_h(c, 0, W - 1, 41, S1, G0, G1, G2)
    # generators
    for gx in (26, 190):
        c.rect(gx, 24, gx + 23, 43, S0)
        c.rect(gx + 1, 25, gx + 22, 42, S2)
        c.vl(gx + 1, 25, 42, S4)
        c.vl(gx + 22, 25, 42, S1)
        for yy in (28, 33, 38):
            c.hl(gx + 2, gx + 21, yy, S1)
            c.hl(gx + 2, gx + 21, yy + 1, S3)
        c.rect(gx + 8, 14, gx + 15, 24, S0)
        c.rect(gx + 9, 15, gx + 14, 23, S3)
        c.vl(gx + 9, 15, 23, S5)
        c.vl(gx + 14, 15, 23, S1)
        c.ell(gx + 6, 6, gx + 17, 16, fill=S0)
        c.ell(gx + 7, 7, gx + 16, 15, fill=G1)
        c.ell(gx + 8, 8, gx + 13, 12, fill=G2)
        c.px(gx + 9, 9, G3)
        c.px(gx + 10, 9, G3)
        c.line(gx + 11, 16, gx + 11, 24, G2)
    # sides: panels with a conduit
    for (x0, x1) in ((0, 15), (224, 239)):
        c.rect(x0, 0, x1, H - 1, S2)
        for y in range(44, 148, 26):
            c.bevel(x0, y, x1, y + 25, S2, S3, S1)
    c.rect(0, 0, 15, 43, S1)
    c.rect(224, 0, 239, 43, S1)
    c.vl(15, 0, H - 1, S0)
    c.vl(224, 0, H - 1, S0)
    for x in (4, 232):
        c.vl(x - 1, 44, 147, S0)
        c.vl(x, 44, 147, G1)
        c.vl(x + 1, 44, 147, S0)
        for y in range(46, 147, 12):
            c.vl(x, y, y + 5, G2)
    # hazard rails at floor edges
    diag_stripes(c, 10, 44, 14, 147, YE, BK, 4)
    diag_stripes(c, 225, 44, 229, 147, YE, BK, 4)
    c.vl(9, 44, 147, S0)
    c.vl(230, 44, 147, S0)
    c.vl(10, 44, 147, YE)
    c.vl(229, 44, 147, YE)
    c.vl(14, 44, 147, YE2)
    c.vl(225, 44, 147, YE2)
    c.rect(0, 148, W - 1, 159, S1)
    c.hl(0, W - 1, 148, S0)
    c.hl(0, W - 1, 149, S3)
    diag_stripes(c, 0, 151, W - 1, 156, YE, BK, 4, flip=True)
    c.hl(0, W - 1, 150, S0)
    c.hl(0, W - 1, 157, S0)
    c.hl(0, W - 1, 158, S3)
    c.hl(0, W - 1, 159, S0)
    # floor plates
    rng = random.Random(9)
    fl = slabs(208, 104, 26, 26, [F0, F1, F0, F1], FH, FL_, rng)
    for gy in range(0, 104, 26):
        for gx in range(0, 208, 26):
            fl.px(gx + 3, gy + 3, FL_)
            fl.px(gx + 22, gy + 3, FL_)
            fl.px(gx + 3, gy + 22, FL_)
            fl.px(gx + 22, gy + 22, FL_)
            fl.px(gx + 2, gy + 2, FH)
            fl.px(gx + 21, gy + 2, FH)
            fl.px(gx + 2, gy + 21, FH)
            fl.px(gx + 21, gy + 21, FH)
    c.paste(fl, FL[0], FL[1])
    # floor conduits
    for x in (21, 218):
        c.vl(x - 1, 44, 147, S1)
        c.vl(x, 44, 147, G0)
        c.vl(x + 1, 44, 147, S1)
        for y in range(46, 147, 10):
            c.vl(x, y, y + 3, G1)
    center_mark(c, YE, dash=True, shade=YE2, rx=28, ry=22)
    floor_shadow(c, 0.78, 0.9, right=True)
    return c.im


# --------------------------------------------------------------------------
# LAVA - Flannery
# --------------------------------------------------------------------------
@arena("LAVA")
def lava():
    c = Cv(seed=104)
    O, R1, R2, R3, R4 = K("2a1614"), K("4e2c28"), K("6e463a"), K("906250"), K("b08266")
    F0, F1, F2, FH = K("a67e66"), K("97705a"), K("84604c"), K("bd957a")
    L0, L1, L2, L3, L4 = K("6a1c0c"), K("d03a10"), K("f26e1a"), K("ffa838"), K("ffe680")
    rng = random.Random(21)
    # rock everywhere first
    c.rect(0, 0, W - 1, H - 1, R2)
    strata(c, 0, 0, W - 1, 43, [10, 24, 34], [R1, R2, R3, R2], [None, R4, R3], O, amp=2, p=0.4)
    # floor
    c.paste(flagstone(208, 104, rng, [F0, F1, F0, F2, FH], FH, K('6c4c3c'), 30, 20), FL[0], FL[1])
    # lava masks
    m = mask_img()
    md = ImageDraw.Draw(m)
    # side channels (wavy edge)
    wl = noise_walk(rng, H, 2, 0.4)
    wr = noise_walk(rng, H, 2, 0.4)
    for y in range(46, 160):
        md.line([(0, y), (11 + wl[y], y)], fill=255)
        md.line([(228 - wr[y], y), (239, y)], fill=255)
    wb = noise_walk(rng, W, 2, 0.4)
    for x in range(0, W):
        md.line([(x, 153 + wb[x]), (x, 159)], fill=255)
    # wall-base pools
    md.ellipse([-8, 30, 46, 52], fill=255)
    md.ellipse([196, 32, 250, 54], fill=255)
    md.rectangle([0, 0, 0, 0], fill=0)
    # glow on floor next to lava
    for y in range(44, 148):
        for x in range(16, 224):
            d = mask_edge_dist(m, x, y, 3)
            if d is not None and (d == 1 or (x + y) % 2 == 0 and d <= 3):
                c.px(x, y, mix(c.get(x, y), K("e8803a"), 0.30 if d == 1 else 0.22))
    # keep the floor rect clean of the pools
    for y in range(FL[1], FL[3] + 1):
        for x in range(FL[0], FL[2] + 1):
            m.putpixel((x, y), 0)
    liquid(c, m, [L1, L2, L3, L4, L4], [O, L0], rng, streaks=70, dark=26, sparks=16)
    # glowing cracks in the floor
    for (sx, sy, n) in ((32, 56, 12), (186, 126, 14), (60, 130, 9), (168, 60, 10), (100, 140, 8)):
        x, y = sx, sy
        for k in range(n):
            c.px(x, y + 1, F2)
            c.px(x, y, L2 if k % 4 else L3)
            x += 1
            y += rng.choice((-1, 0, 0, 1))
            if k % 3 == 2:
                c.px(x, y, L2)
    # wall veins
    for sx in (60, 84, 150, 176, 100, 140):
        x, y = sx, rng.randint(2, 20)
        for k in range(rng.randint(8, 14)):
            c.px(x, y, L0)
            c.px(x + 1, y, L2 if k % 3 else L3)
            y += 1
            x += rng.choice((-1, 0, 0, 1))
    # side wall rock caps
    c.rect(0, 0, 15, 43, R1)
    c.rect(224, 0, 239, 43, R1)
    c.hl(0, W - 1, 43, O)
    # steam
    for (sx, sy) in ((26, 36), (212, 38), (150, 150)):
        for (dx, dy) in ((0, 0), (2, -3), (-2, -5), (1, -8), (-1, -11), (3, -14)):
            r = 3 - abs(dy) // 6
            for yy in range(-r, r + 1):
                for xx in range(-r - 1, r + 2):
                    if (xx * xx) / ((r + 1.2) ** 2) + (yy * yy) / (r * r + 0.01) <= 1 and (xx + yy + dx) % 2 == 0:
                        c.px(sx + dx + xx, sy + dy + yy, K("f4dccc") if dy > -9 else K("d8b8aa"))
    center_mark(c, FH, shade=F2)
    floor_shadow(c, 0.78, 0.9, right=True)
    boulder(c, 8, 58, 5, 4, O, R1, R2, R3, R4)
    boulder(c, 232, 58, 5, 4, O, R1, R2, R3, R4)
    return c.im


# --------------------------------------------------------------------------
# NORMAL - Norman
# --------------------------------------------------------------------------
@arena("NORMAL")
def normal():
    c = Cv(seed=105)
    O, WD, W1, W2, W3 = K("3a2412"), K("6a4424"), K("8e5e30"), K("b4824a"), K("d4a468")
    WP, WP2, WPH, WPL = K("f0e4bc"), K("e6d8ac"), K("fff6dc"), K("c8b888")
    F0, F1, FH, FLO = K("e2b672"), K("d8aa68"), K("f2cc8c"), K("a87a42")
    LN, LNS = K("fffaf0"), K("b88a50")
    GR0, GR1, GR2, PT0, PT1, PT2 = K("2c6a2c"), K("48a040"), K("88d868"), K("c0643c"), K("e08c58"), K("8c4026")
    # wall
    c.rect(0, 0, W - 1, 47, WP)
    for x in range(0, W, 8):
        c.vl(x, 8, 29, WP2)
        c.vl(x + 1, 8, 29, WP2)
    c.rect(0, 0, W - 1, 6, W1)
    c.hl(0, W - 1, 0, WD)
    c.hl(0, W - 1, 1, W3)
    c.hl(0, W - 1, 6, WD)
    c.hl(0, W - 1, 7, WPL)
    # picture frames
    for fx in (56, 168):
        c.rect(fx, 12, fx + 15, 26, WD)
        c.rect(fx + 1, 13, fx + 14, 25, W3)
        c.rect(fx + 3, 15, fx + 12, 23, K("a8d4f0"))
        c.rect(fx + 3, 20, fx + 12, 23, K("68b058"))
        c.ell(fx + 8, 16, fx + 10, 18, fill=K("fff0a0"))
    # wainscot
    c.rect(0, 30, W - 1, 43, W2)
    c.hl(0, W - 1, 30, WD)
    c.hl(0, W - 1, 31, W3)
    for x in range(0, W, 20):
        c.box(x + 3, 34, x + 16, 42, W1)
        c.vl(x + 3, 34, 42, WD)
        c.hl(x + 3, x + 16, 34, WD)
    c.hl(0, W - 1, 43, WD)
    # sides + bottom (wood)
    for (x0, x1) in ((0, 15), (224, 239)):
        c.rect(x0, 0, x1, H - 1, W1)
        for y in range(2, H, 10):
            c.hl(x0, x1, y, W2)
            c.hl(x0, x1, y + 1, WD)
    c.vl(15, 0, H - 1, O)
    c.vl(224, 0, H - 1, O)
    c.vl(14, 44, 147, WD)
    c.vl(225, 44, 147, W3)
    c.rect(0, 148, W - 1, 159, W2)
    c.hl(0, W - 1, 148, O)
    c.hl(0, W - 1, 149, W3)
    c.hl(0, W - 1, 157, W1)
    c.hl(0, W - 1, 158, WD)
    c.hl(0, W - 1, 159, O)
    # floor
    rng = random.Random(11)
    fl = slabs(208, 104, 52, 9, [F0, F1, F0, F1, F0], FH, FLO, rng, stagger=26)
    for k in range(10):
        x, y = rng.randint(0, 190), rng.randint(0, 100)
        fl.hl(x, x + rng.randint(5, 12), y, FH)
    c.paste(fl, FL[0], FL[1])
    center_mark(c, LN, shade=LNS)
    c.hl(FL[0] + 2, FL[2] - 2, CY + 1, LNS)
    floor_shadow(c, 0.82, 0.9, right=True)
    # plants
    for px_ in (30, 210):
        plant(c, px_, 43, PT0, PT1, PT2, GR1, GR2, GR0, O)
    plant(c, 14, 158, PT0, PT1, PT2, GR1, GR2, GR0, O)
    return c.im


# --------------------------------------------------------------------------
# SKY - Winona
# --------------------------------------------------------------------------
@arena("SKY")
def sky():
    c = Cv(seed=106)
    SK = [K("58a4e8"), K("70b8f0"), K("8accf6"), K("a6dcf8"), K("c2eaf8")]
    CW, CL, CS = K("fcfcff"), K("e0f0fc"), K("b4d4ee")
    PF0, PF1, PFH, PFL = K("c6d8ec"), K("b6cce4"), K("eef6ff"), K("7e9cc0")
    PU, PU2, O = K("8ea4bf"), K("6a82a0"), K("2e405c")
    RW, RWS = K("f4f8ff"), K("8ca4c4")
    vgrad(c, 0, 0, W - 1, H - 1, SK)
    # far clouds
    for (x, y, w, h) in ((30, 40, 40, 14), (205, 28, 44, 14), (150, 14, 40, 12), (14, 104, 22, 12), (228, 118, 26, 12)):
        cloud(c, x, y, w, h, CW, CL, CS)
    # platform
    c.rect(12, 36, 227, 150, PF0)
    rng = random.Random(3)
    fl = slabs(208, 104, 26, 26, [PF0, PF1, PF0, PF1], PFH, PFL, rng)
    for gy in range(0, 104, 26):
        for gx in range(0, 208, 26):
            fl.px(gx + 13, gy + 13, PFL)
            fl.px(gx + 12, gy + 12, PFH)
    c.paste(fl, FL[0], FL[1])
    c.rect(12, 36, 227, 43, PF1)
    c.hl(12, 227, 43, PFL)
    c.hl(12, 227, 37, PFH)
    c.rect(12, 44, 15, 147, PF1)
    c.vl(12, 44, 147, PFH)
    c.vl(15, 44, 147, PFL)
    c.rect(224, 44, 227, 147, PF1)
    c.vl(224, 44, 147, PFH)
    c.vl(227, 44, 147, PFL)
    # underside
    c.rect(12, 148, 227, 150, PF1)
    c.hl(12, 227, 148, PFH)
    c.rect(12, 151, 227, 156, PU)
    c.hl(12, 227, 151, O)
    c.hl(12, 227, 152, PF0)
    for x in range(14, 227, 6):
        c.vl(x, 153, 156, PU2)
    c.hl(12, 227, 157, O)
    c.vl(11, 36, 157, O)
    c.vl(228, 36, 157, O)
    c.hl(12, 227, 35, O)
    center_mark(c, PFH, shade=PFL)
    floor_shadow(c, 0.88, 0.94, right=True)
    # railings
    for x in range(14, 228, 22):
        c.rect(x, 28, x + 2, 42, O)
        c.rect(x, 29, x + 1, 41, RW)
        c.vl(x + 1, 29, 41, RWS)
        c.rect(x - 1, 27, x + 3, 28, O)
    c.hl(12, 227, 31, O)
    c.hl(12, 227, 32, RW)
    c.hl(12, 227, 33, RWS)
    c.hl(12, 227, 38, RW)
    c.hl(12, 227, 39, RWS)
    for y in range(52, 148, 24):
        c.rect(12, y, 15, y + 2, RW)
        c.hl(12, 15, y + 3, RWS)
    # near clouds
    for (x, y, w, h) in ((60, 158, 60, 16), (170, 160, 70, 18), (4, 150, 24, 14), (236, 146, 22, 14), (110, 154, 40, 12)):
        cloud(c, x, y, w, h, CW, CL, CS)
    for (x, y, w, h) in ((6, 60, 20, 12), (236, 80, 20, 12)):
        cloud(c, x, y, w, h, CW, CL, CS)
    return c.im


# --------------------------------------------------------------------------
# PSYCHIC - Tate & Liza
# --------------------------------------------------------------------------
def star4(c, x, y, col, r=3):
    c.hl(x - r, x + r, y, col)
    c.vl(x, y - r, y + r, col)
    c.px(x - 1, y - 1, col)
    c.px(x + 1, y - 1, col)
    c.px(x - 1, y + 1, col)
    c.px(x + 1, y + 1, col)


@arena("PSYCHIC")
def psychic():
    c = Cv(seed=107)
    N0, N1, N2, N3 = K("140c34"), K("241650"), K("3a2878"), K("584098")
    ST, ST2 = K("fffcf0"), K("9eacff")
    T0, T1, TH, TL = K("9ad8d4"), K("8ccac8"), K("d0f4f0"), K("4a98a0")
    V0, V1, VH, VL = K("c4a8ec"), K("b698e0"), K("e8d8ff"), K("7a5cb0")
    GD, GD2 = K("f8d860"), K("b88820")
    rng = random.Random(4)
    c.rect(0, 0, W - 1, H - 1, N1)
    # cosmic wall
    c.rect(0, 0, W - 1, 43, N1)
    for _ in range(9):
        x, y, rx, ry = rng.randint(0, 239), rng.randint(0, 36), rng.randint(12, 28), rng.randint(4, 8)
        for yy in range(-ry, ry + 1):
            for xx in range(-rx, rx + 1):
                if (xx / rx) ** 2 + (yy / ry) ** 2 <= 1 and (x + xx + y + yy) % 2 == 0:
                    c.px(x + xx, y + yy, N2 if (xx / rx) ** 2 + (yy / ry) ** 2 > 0.4 else N3)
    for _ in range(60):
        c.px(rng.randint(0, 239), rng.randint(0, 38), rng.choice((ST, ST2, ST2)))
    for (sx, sy) in ((22, 24), (62, 10), (176, 14), (214, 30), (84, 34)):
        star4(c, sx, sy, ST, 2)
    # eye emblems
    for ex in (44, 196):
        c.poly([(ex - 14, 28), (ex, 18), (ex + 14, 28), (ex, 38)], fill=GD2)
        c.poly([(ex - 12, 28), (ex, 20), (ex + 12, 28), (ex, 36)], fill=ST)
        c.ell(ex - 5, 22, ex + 5, 34, fill=V1)
        c.ell(ex - 3, 24, ex + 3, 32, fill=N0)
        c.px(ex - 2, 25, ST)
    c.rect(0, 40, W - 1, 43, N0)
    c.hl(0, W - 1, 40, GD2)
    c.hl(0, W - 1, 41, GD)
    # sides
    for (x0, x1) in ((0, 15), (224, 239)):
        c.rect(x0, 0, x1, H - 1, N1)
        for _ in range(26):
            c.px(rng.randint(x0, x1), rng.randint(44, 147), rng.choice((ST2, N3, N3, ST)))
    c.vl(15, 0, H - 1, GD2)
    c.vl(14, 44, 147, GD)
    c.vl(224, 0, H - 1, GD2)
    c.vl(225, 44, 147, GD)
    c.rect(0, 148, W - 1, 159, N1)
    c.hl(0, W - 1, 148, GD2)
    c.hl(0, W - 1, 149, GD)
    for _ in range(40):
        c.px(rng.randint(0, 239), rng.randint(151, 159), rng.choice((ST2, N3, ST)))
    # floor
    fl = Cv(208, 104)
    for ty in range(0, 104, 16):
        for tx in range(0, 208, 16):
            teal = ((tx // 16) + (ty // 16)) % 2 == 0
            if teal:
                fl.bevel(tx, ty, tx + 15, ty + 15, T0, TH, TL)
                fl.hl(tx + 6, tx + 9, ty + 7, T1)
                fl.hl(tx + 6, tx + 9, ty + 8, T1)
            else:
                fl.bevel(tx, ty, tx + 15, ty + 15, V0, VH, VL)
                star4(fl, tx + 8, ty + 8, K("d6c0f6"), 2)
    c.paste(fl, FL[0], FL[1])
    center_mark(c, ST, shade=VL)
    floor_shadow(c, 0.78, 0.9, right=True)
    return c.im


# --------------------------------------------------------------------------
# WATER - Juan
# --------------------------------------------------------------------------
@arena("WATER")
def water():
    c = Cv(seed=108)
    O, B0, B1, B2, B3 = K("14305c"), K("2c60a8"), K("3c80d4"), K("68b0ec"), K("c4eaff")
    M0, M1, M2, M3 = K("b8d4ec"), K("d4e8f8"), K("f2faff"), K("7ea4cc")
    T0, T1, TH, TL = K("78b4e8"), K("68a6e0"), K("a4d4f8"), K("3a74bc")
    rng = random.Random(8)
    c.rect(0, 0, W - 1, H - 1, M0)
    # back wall: marble with blue arches
    for x in range(0, W, 8):
        c.vl(x, 8, 40, M1)
    c.rect(0, 0, W - 1, 6, B1)
    c.hl(0, W - 1, 0, O)
    c.hl(0, W - 1, 1, B3)
    c.hl(0, W - 1, 6, O)
    c.hl(0, W - 1, 7, M2)
    for ax in (44, 84, 156, 196):
        c.rect(ax - 11, 14, ax + 11, 43, O)
        c.rect(ax - 10, 18, ax + 10, 43, B1)
        c.ell(ax - 10, 8, ax + 10, 28, fill=B1)
        c.ell(ax - 11, 7, ax + 11, 29, outline=O)
        c.rect(ax - 10, 22, ax + 10, 43, B1)
        c.hl(ax - 10, ax + 10, 30, B2)
        c.hl(ax - 10, ax + 10, 36, B2)
        c.vl(ax - 10, 22, 43, B0)
    c.rect(0, 38, W - 1, 43, M3)
    c.hl(0, W - 1, 38, M2)
    c.hl(0, W - 1, 43, O)
    c.rect(100, 10, 139, 37, M0)   # calm centre
    c.rect(100, 10, 139, 37, M1)
    for x in range(100, 140, 8):
        c.vl(x, 10, 37, M0)
    # floor
    fl = Cv(208, 104)
    for ty in range(0, 104, 16):
        for tx in range(0, 208, 16):
            alt = ((tx // 16) + (ty // 16)) % 2 == 0
            fl.bevel(tx, ty, tx + 15, ty + 15, T0 if alt else T1, TH, TL)
    c.paste(fl, FL[0], FL[1])
    # water moat
    m = mask_img()
    md = ImageDraw.Draw(m)
    md.rectangle([0, 46, 10, 159], fill=255)
    md.rectangle([229, 46, 239, 159], fill=255)
    md.rectangle([0, 154, 239, 159], fill=255)
    liquid(c, m, [B0, B1, B2, B3, B3], [O, B2], rng, streaks=60, dark=30, sparks=14)
    # coping
    c.rect(11, 44, 15, 153, M1)
    c.vl(11, 44, 153, O)
    c.vl(15, 44, 153, M3)
    c.vl(12, 44, 153, M2)
    c.rect(224, 44, 228, 153, M1)
    c.vl(228, 44, 153, O)
    c.vl(224, 44, 153, M3)
    c.vl(225, 44, 153, M2)
    c.rect(11, 148, 228, 153, M1)
    c.hl(11, 228, 148, M3)
    c.hl(11, 228, 149, M2)
    c.hl(11, 228, 153, O)
    c.hl(11, 228, 152, M3)
    # fountains in the corners of the back wall
    for fx in (16, 223):
        c.ell(fx - 16, 30, fx + 16, 44, fill=O)
        c.ell(fx - 15, 31, fx + 15, 42, fill=M2)
        c.ell(fx - 12, 33, fx + 12, 41, fill=B2)
        c.ell(fx - 8, 35, fx + 8, 40, fill=B1)
        for (dx, dy) in ((0, -4), (-1, -9), (1, -13), (0, -17), (-4, -6), (4, -6), (-6, -3), (6, -3)):
            c.rect(fx + dx, 32 + dy + 4, fx + dx, 32 + dy + 5, B3)
        c.vl(fx, 19, 36, B3)
        c.vl(fx + 1, 23, 36, B2)
    center_mark(c, TH, shade=TL)
    floor_shadow(c, 0.82, 0.9, right=True)
    return c.im


# --------------------------------------------------------------------------
# shared: stone-ish frame (walls on 3 sides)
# --------------------------------------------------------------------------
def stone_frame(c, rng, cols, hi, lo, o, trim=None, trim_hi=None, wall_h=44):
    """Back wall (bricks), side walls and front lip made from bevelled bricks."""
    wall = slabs(W, wall_h, 20, 10, cols, hi, lo, rng, stagger=10)
    c.paste(wall, 0, 0)
    c.hl(0, W - 1, wall_h - 1, o)
    for (x0, x1) in ((0, 15), (224, 239)):
        sd = slabs(16, H, 16, 12, [mul(cc, 0.9) for cc in cols], hi, lo, rng)
        c.paste(sd, x0, 0)
    c.vl(15, 0, H - 1, o)
    c.vl(224, 0, H - 1, o)
    c.rect(0, 148, W - 1, 159, cols[0])
    c.paste(slabs(W, 12, 20, 12, cols, hi, lo, rng), 0, 148)
    c.hl(0, W - 1, 148, o)
    if trim:
        c.hl(0, W - 1, 149, trim)
        c.hl(0, W - 1, 150, trim_hi)
        c.vl(14, 44, 147, trim)
        c.vl(13, 44, 147, trim_hi)
        c.vl(225, 44, 147, trim)
        c.vl(226, 44, 147, trim_hi)


# --------------------------------------------------------------------------
# DARK - Sidney
# --------------------------------------------------------------------------
@arena("DARK")
def dark():
    c = Cv(seed=109)
    O = K("120e1a")
    S0, S1 = K("2c2a3a"), K("34323f")
    SH, SL = K("4c4a5e"), K("1a1824")
    RD, RD2, RDH = K("a0222e"), K("661420"), K("e0505c")
    F0, F1, FH, FLO = K("6c6880"), K("78748c"), K("9894ac"), K("3c3a50")
    rng = random.Random(14)
    stone_frame(c, rng, [S0, S1, S0], SH, SL, O, RD2, RD)
    # red banners
    for bx in (36, 188):
        c.rect(bx, 6, bx + 15, 40, O)
        c.rect(bx + 1, 6, bx + 14, 38, RD)
        c.vl(bx + 1, 6, 38, RDH)
        c.vl(bx + 14, 6, 38, RD2)
        c.poly([(bx + 1, 38), (bx + 14, 38), (bx + 14, 41), (bx + 8, 38), (bx + 1, 41)], fill=RD2)
        c.poly([(bx + 8, 14), (bx + 12, 22), (bx + 8, 30), (bx + 4, 22)], fill=RD2)
        c.poly([(bx + 8, 17), (bx + 10, 22), (bx + 8, 27), (bx + 6, 22)], fill=O)
        c.hl(bx - 2, bx + 17, 5, RD2)
    c.hl(0, W - 1, 38, RD2)
    c.hl(0, W - 1, 39, O)
    for x in (4, 232):
        c.vl(x, 0, 159, RD2)
    c.paste(flagstone(208, 104, rng, [F0, F1, F0, F0, F1], FH, FLO, 30, 22), FL[0], FL[1])
    center_mark(c, RD, shade=RD2)
    floor_shadow(c, 0.78, 0.9, right=True)
    return c.im


# --------------------------------------------------------------------------
# GHOST - Phoebe
# --------------------------------------------------------------------------
def wisp(c, x, y, s, core, body, edge):
    c.poly([(x - s, y), (x, y - s * 2), (x + s, y), (x + s - 1, y + s), (x, y + s * 2 + 1), (x - s + 1, y + s)], fill=edge)
    c.poly([(x - s + 1, y), (x, y - s * 2 + 2), (x + s - 1, y), (x, y + s * 2 - 1)], fill=body)
    c.rect(x - 1, y - 1, x, y + 1, core)


@arena("GHOST")
def ghost():
    c = Cv(seed=110)
    O = K("160e24")
    S0, S1 = K("40305a"), K("4a3a66")
    SH, SL = K("68568a"), K("281c3c")
    F0, F1, FH, FLO = K("8470a8"), K("9078b4"), K("b09cd0"), K("4a3a6e")
    CR = K("3a2a5a")
    WX, WXH, WXL = K("f0e8d8"), K("fffaf0"), K("b8a8a0")
    FO, FM, FI = K("e88830"), K("ffd050"), K("fffcc0")
    WB, WC, WE = K("90f0d8"), K("f0fff8"), K("38a898")
    rng = random.Random(15)
    stone_frame(c, rng, [S0, S1, S0], SH, SL, O, K("5a3a8a"), K("8a64c0"))
    # arched windows with moon
    for wx in (52, 172):
        c.rect(wx - 9, 14, wx + 9, 42, O)
        c.ell(wx - 9, 6, wx + 9, 24, fill=O)
        c.rect(wx - 8, 16, wx + 8, 42, K("1c1440"))
        c.ell(wx - 8, 7, wx + 8, 23, fill=K("1c1440"))
        c.ell(wx - 3, 12, wx + 5, 20, fill=K("f8f0c0"))
        c.ell(wx - 1, 11, wx + 7, 19, fill=K("1c1440"))
        c.px(wx - 6, 26, WC)
        c.px(wx + 5, 30, WC)
        c.hl(wx - 9, wx + 9, 43, SH)
    # floor with cracks
    fs = flagstone(208, 104, rng, [F0, F1, F0, F0, F1], FH, FLO, 28, 22)
    for _ in range(9):
        x, y = rng.randint(6, 200), rng.randint(6, 96)
        for k in range(rng.randint(8, 16)):
            fs.px(x, y, CR)
            fs.px(x + 1, y + 1, FH) if k % 2 == 0 else None
            x += rng.choice((0, 1, 1))
            y += rng.choice((-1, 0, 1, 1))
    c.paste(fs, FL[0], FL[1])
    center_mark(c, FH, shade=FLO)
    floor_shadow(c, 0.78, 0.9, right=True)
    # candles and wisps
    for (x, y) in ((28, 43), (212, 43), (8, 76), (232, 76), (8, 124), (232, 124), (120, 155)):
        c.shadow_ell(x - 4, y - 2, x + 5, y + 3, 0.7)
        candle(c, x, y, WX, WXH, WXL, FO, FM, FI, O, h=6)
    for (x, y, s) in ((82, 30, 3), (160, 26, 3), (18, 98, 2), (222, 102, 2), (70, 152, 2), (176, 150, 2)):
        wisp(c, x, y, s, WC, WB, WE)
    return c.im


# --------------------------------------------------------------------------
# ICE - Glacia
# --------------------------------------------------------------------------
def crystal(c, x, y, w, h, cols, o):
    """Faceted crystal standing with base centre (x, y); cols = [dark, mid, light, white]."""
    c.poly([(x - w, y), (x - w, y - h * 2 // 3), (x - w // 3, y - h), (x + w // 3, y - h + 2), (x + w, y - h * 2 // 3), (x + w, y)],
           fill=cols[1], outline=o)
    c.poly([(x - w + 1, y - 1), (x - w + 1, y - h * 2 // 3), (x - w // 3, y - h + 1), (x - 1, y - h // 3), (x - 1, y - 1)], fill=cols[2])
    c.poly([(x + 1, y - 1), (x + 1, y - h // 2), (x + w // 3, y - h + 3), (x + w - 1, y - h * 2 // 3), (x + w - 1, y - 1)], fill=cols[0])
    c.px(x - w + 2, y - h * 2 // 3 + 1, cols[3])
    c.px(x - w + 2, y - h * 2 // 3 + 2, cols[3])
    c.px(x - w // 3, y - h + 2, cols[3])


@arena("ICE")
def ice():
    c = Cv(seed=111)
    O = K("1c3868")
    I0, I1, I2, I3, I4 = K("3c70b0"), K("5c98d0"), K("88c4ea"), K("c0e8fa"), K("f4fcff")
    F0, F1, FH, FLO = K("b4dcf0"), K("a6d0ea"), K("eef9ff"), K("7aa8cc")
    SN, SN2 = K("f8fcff"), K("c4d8ee")
    rng = random.Random(16)
    c.rect(0, 0, W - 1, H - 1, I1)
    vgrad(c, 0, 0, W - 1, 43, [I1, I2, I2], dither=True)
    # back wall crystals
    for x in range(10, 240, 22):
        crystal(c, x, 43, rng.randint(7, 10), rng.randint(22, 36), [I1, I3, I2, I4], O)
    for x in range(0, 240, 6):
        h = rng.randint(2, 7)
        c.vl(x, 0, h, I4)
        c.vl(x + 1, 0, h - 1, I3)
        c.px(x, h + 1, I3)
    # sides
    for (x0, x1) in ((0, 15), (224, 239)):
        c.rect(x0, 0, x1, H - 1, I1)
        for y in range(52, 148, 24):
            crystal(c, x0 + 8, y, 6, 20, [I1, I3, I2, I4], O)
    c.vl(15, 0, H - 1, O)
    c.vl(224, 0, H - 1, O)
    # floor
    fl = slabs(208, 104, 52, 26, [F0, F1, F0], FH, FLO, rng, stagger=26)
    for _ in range(8):
        x, y = rng.randint(4, 190), rng.randint(4, 96)
        for k in range(rng.randint(4, 8)):
            fl.px(x + k, y - k, FH)
            fl.px(x + k + 1, y - k, FH)
    for _ in range(5):
        x, y = rng.randint(6, 196), rng.randint(6, 96)
        for k in range(rng.randint(8, 14)):
            fl.px(x, y, FLO)
            x += 1
            y += rng.choice((-1, 0, 1))
    c.paste(fl, FL[0], FL[1])
    center_mark(c, FH, shade=FLO)
    floor_shadow(c, 0.85, 0.92, right=True)
    # snow drifts on the front and sides
    for (x, y, rx, ry) in ((30, 156, 28, 8), (90, 160, 30, 9), (150, 158, 26, 8), (210, 156, 28, 8), (4, 120, 8, 22), (236, 110, 8, 24), (4, 60, 7, 10)):
        c.ell(x - rx, y - ry - 1, x + rx, y + ry, fill=O)
        c.ell(x - rx + 1, y - ry, x + rx - 1, y + ry, fill=SN2)
        c.ell(x - rx + 1, y - ry, x + rx - 4, y + ry - 3, fill=SN)
    return c.im


# --------------------------------------------------------------------------
# DRAGON - Drake
# --------------------------------------------------------------------------
@arena("DRAGON")
def dragon():
    c = Cv(seed=112)
    O = K("0e1c22")
    S0, S1 = K("2e5260"), K("386070")
    SH, SL = K("5c8c9c"), K("1c3640")
    RD, RDH = K("b03c2a"), K("e06848")
    F0, F1, FH, FLO = K("a29c7c"), K("b0aa8a"), K("cdc7a4"), K("625e48")
    MOSS, GD, GD2 = K("6c8c4c"), K("d8b860"), K("9c7c38")
    FO, FM, FI = K("f06a20"), K("ffb830"), K("fff0a0")
    BR, BR2, BR3 = K("3a3438"), K("5a5258"), K("807880")
    rng = random.Random(17)
    stone_frame(c, rng, [S0, S1, S0], SH, SL, O, RD, RDH)
    # pillars
    for px_ in (24, 208):
        pillar(c, px_, 0, px_ + 7, 43, [SL, S1, SH, K("7ca4b4")], O)
        c.rect(px_ - 2, 0, px_ + 9, 3, SH)
        c.hl(px_ - 2, px_ + 9, 4, O)
    # carved dragon reliefs
    for dx in (60, 180):
        c.poly([(dx, 14), (dx + 14, 8), (dx + 22, 16), (dx + 14, 20), (dx + 6, 30), (dx - 4, 26)], fill=SL)
        c.poly([(dx + 1, 15), (dx + 13, 10), (dx + 19, 16), (dx + 12, 19), (dx + 6, 28), (dx - 2, 25)], fill=S0)
        c.px(dx + 14, 14, RD)
        c.px(dx + 15, 14, RDH)
    # floor
    fs = slabs(208, 104, 26, 26, [F0, F1, F0, F1], FH, FLO, rng)
    for _ in range(26):
        x, y = rng.randint(0, 205), rng.randint(0, 101)
        fs.px(x, y, MOSS)
        fs.px(x + 1, y, MOSS)
    c.paste(fs, FL[0], FL[1])
    # emblem: dragon wings around centre
    for sgn in (-1, 1):
        pts = [(CX + sgn * 4, CY - 2), (CX + sgn * 16, CY - 14), (CX + sgn * 12, CY - 4), (CX + sgn * 22, CY - 8),
               (CX + sgn * 15, CY + 2), (CX + sgn * 20, CY + 8), (CX + sgn * 8, CY + 6), (CX + sgn * 4, CY + 14)]
        c.poly(pts, outline=GD2)
    c.poly([(CX, CY - 12), (CX + 4, CY - 4), (CX, CY + 10), (CX - 4, CY - 4)], outline=GD)
    center_mark(c, GD, shade=GD2, dot=False, rx=28, ry=22)
    floor_shadow(c, 0.8, 0.9, right=True)
    # braziers
    for (bx, by) in ((54, 44), (186, 44), (10, 150), (230, 150)):
        c.shadow_ell(bx - 7, by - 2, bx + 8, by + 4, 0.7)
        c.poly([(bx - 6, by - 8), (bx + 6, by - 8), (bx + 4, by - 2), (bx - 4, by - 2)], fill=BR2, outline=O)
        c.hl(bx - 5, bx + 5, by - 7, BR3)
        c.rect(bx - 2, by - 2, bx + 2, by + 1, BR)
        c.hl(bx - 4, bx + 4, by + 2, O)
        flame(c, bx, by - 8, 11, FO, FM, FI)
    return c.im


# --------------------------------------------------------------------------
# CHAMPION - Wallace
# --------------------------------------------------------------------------
@arena("CHAMPION")
def champion():
    c = Cv(seed=113)
    O = K("2a2c48")
    M0, M1, MH, ML = K("dcdcec"), K("cacce0"), K("f8f8ff"), K("8e92b8")
    WL0, WL1, WLH = K("b4bce0"), K("a0aad4"), K("d4daf4")
    GD0, GD1, GD2 = K("a87a20"), K("e0b840"), K("fff098")
    B0, B1, B2, B3 = K("2c64b8"), K("4c8ce0"), K("88c4f4"), K("d8f0ff")
    rng = random.Random(18)
    # back wall
    c.rect(0, 0, W - 1, H - 1, WL0)
    for x in range(0, W, 24):
        c.vl(x, 8, 36, WL1)
        c.vl(x + 1, 8, 36, WLH)
    c.rect(0, 0, W - 1, 5, M1)
    c.hl(0, W - 1, 0, GD1)
    c.hl(0, W - 1, 1, GD0)
    c.hl(0, W - 1, 5, O)
    c.rect(0, 36, W - 1, 43, M1)
    c.hl(0, W - 1, 36, GD1)
    c.hl(0, W - 1, 37, GD0)
    c.hl(0, W - 1, 43, O)
    for px_ in (22, 60, 172, 210):
        pillar(c, px_, 6, px_ + 9, 36, [ML, M1, M0, MH], O)
        c.rect(px_ - 2, 6, px_ + 11, 9, GD1)
        c.hl(px_ - 2, px_ + 11, 9, GD0)
        c.hl(px_ - 2, px_ + 11, 6, GD2)
        c.rect(px_ - 2, 34, px_ + 11, 37, GD1)
        c.hl(px_ - 2, px_ + 11, 37, GD0)
    # sides
    for (x0, x1) in ((0, 15), (224, 239)):
        c.rect(x0, 0, x1, H - 1, M1)
        c.rect(x0, 0, x1, 5, M1)
    c.vl(15, 0, H - 1, O)
    c.vl(224, 0, H - 1, O)
    c.vl(14, 44, 147, GD1)
    c.vl(13, 44, 147, GD0)
    c.vl(225, 44, 147, GD1)
    c.vl(226, 44, 147, GD0)
    # water channels in the side walls
    m = mask_img()
    md = ImageDraw.Draw(m)
    md.rectangle([3, 50, 10, 140], fill=255)
    md.rectangle([229, 50, 236, 140], fill=255)
    liquid(c, m, [B0, B1, B2, B3, B3], [O, B2], rng, streaks=24, dark=8, sparks=6)
    # front
    c.rect(0, 148, W - 1, 159, M1)
    c.hl(0, W - 1, 148, O)
    c.hl(0, W - 1, 149, GD1)
    c.hl(0, W - 1, 150, GD0)
    c.hl(0, W - 1, 158, ML)
    c.hl(0, W - 1, 159, O)
    for x in range(8, W, 24):
        c.vl(x, 152, 157, ML)
    # floor
    fl = Cv(208, 104)
    for ty in range(0, 104, 26):
        for tx in range(0, 208, 26):
            alt = ((tx // 26) + (ty // 26)) % 2 == 0
            fl.bevel(tx, ty, tx + 25, ty + 25, M0 if alt else M1, MH, ML)
            fl.poly([(tx + 13, ty + 6), (tx + 20, ty + 13), (tx + 13, ty + 20), (tx + 6, ty + 13)], outline=M1 if alt else M0)
    c.paste(fl, FL[0], FL[1])
    c.box(FL[0] + 2, FL[1] + 3, FL[2] - 2, FL[3] - 2, GD1)
    c.hl(FL[0] + 3, FL[2] - 3, FL[3] - 1, GD0)
    center_mark(c, GD1, shade=GD0, dot=True)
    floor_shadow(c, 0.82, 0.9, right=True)
    return c.im


# --------------------------------------------------------------------------
# RIVAL - Brendan / May / Wally
# --------------------------------------------------------------------------
def tree(c, cx, by, r, o, g0, g1, g2, trunk, trunk_hi):
    """Round tree; by = ground line of the trunk."""
    c.rect(cx - 2, by - 6, cx + 1, by, o)
    c.rect(cx - 1, by - 6, cx, by - 1, trunk)
    c.px(cx - 1, by - 4, trunk_hi)
    cy = by - 6 - r + 3
    c.ell(cx - r, cy - r, cx + r, cy + r, fill=o)
    c.ell(cx - r + 1, cy - r + 1, cx + r - 1, cy + r - 1, fill=g0)
    c.ell(cx - r + 1, cy - r + 1, cx + r - 3, cy + r - 3, fill=g1)
    c.ell(cx - r + 3, cy - r + 2, cx - 1, cy - 1, fill=g2)
    for (dx, dy) in ((2, 1), (-2, 3), (1, -3), (4, 4)):
        c.px(cx + dx, cy + dy, g0)


@arena("RIVAL")
def rival():
    c = Cv(seed=114)
    O = K("14341c")
    G0, G1, G2 = K("2c7434"), K("3c9444"), K("68c458")
    TR, TRH = K("7a4c2a"), K("a67444")
    F0, F1, F2 = K("7cc454"), K("70b84c"), K("96dc68")
    TU, TUL = K("56a03c"), K("a8e87c")
    CH = K("f4fae0")
    rng = random.Random(19)
    c.rect(0, 0, W - 1, H - 1, G0)
    # back tree line (two rows)
    for x in range(-4, 250, 17):
        if 88 <= x <= 150:
            continue
        tree(c, x, 24, 9, O, G0, G1, G2, TR, TRH)
    for x in range(4, 250, 17):
        if 88 <= x <= 150:
            continue
        tree(c, x, 44, 9, O, G0, G1, G2, TR, TRH)
    # calm hedge behind the trainer spot
    c.rect(88, 6, 150, 43, G0)
    c.rect(88, 6, 150, 9, G1)
    c.hl(88, 150, 6, G2)
    c.vl(88, 6, 43, O)
    c.vl(150, 6, 43, O)
    for y in range(12, 43, 6):
        for x in range(90, 150, 8):
            c.px(x + (y // 6 % 2) * 4, y, G1)
    c.hl(88, 150, 43, O)
    # side trees
    for (x0, xs) in ((8, 1), (232, -1)):
        for y in range(62, 158, 18):
            tree(c, x0, y, 8, O, G0, G1, G2, TR, TRH)
    # floor grass
    fl = Cv(208, 104)
    fl.rect(0, 0, 207, 103, F0)
    for ty in range(0, 104, 8):
        for tx in range(0, 208, 8):
            if (tx // 8 + ty // 8) % 2 == 0:
                fl.rect(tx, ty, tx + 7, ty + 7, F1)
    for _ in range(180):
        x, y = rng.randint(1, 205), rng.randint(1, 100)
        fl.px(x, y, TU)
        fl.px(x + 1, y - 1, TU)
        fl.px(x - 1, y - 1, TU)
    for _ in range(70):
        x, y = rng.randint(1, 205), rng.randint(1, 100)
        fl.px(x, y, TUL)
    for _ in range(26):
        x, y = rng.randint(4, 202), rng.randint(6, 98)
        col = rng.choice((K("f04c4c"), K("fcd848"), K("ffffff"), K("6cb0f8")))
        fl.px(x, y - 1, col)
        fl.px(x - 1, y, col)
        fl.px(x + 1, y, col)
        fl.px(x, y + 1, col)
        fl.px(x, y, K("fff8a0") if col != K("fcd848") else K("f08828"))
    c.paste(fl, FL[0], FL[1])
    center_mark(c, CH, shade=TU, dash=False)
    floor_shadow(c, 0.8, 0.9, right=True)
    # front bushes
    for x in range(-2, 250, 17):
        tree(c, x, 168, 9, O, G0, G1, G2, TR, TRH)
    c.rect(0, 156, W - 1, 159, G0)
    return c.im


# --------------------------------------------------------------------------
# MAGMA - Maxie
# --------------------------------------------------------------------------
@arena("MAGMA")
def magma():
    c = Cv(seed=115)
    O = K("260c10")
    P0, P1, PH, PL = K("7c3434"), K("8c4040"), K("b86858"), K("3e1618")
    ST0, ST1, ST2 = K("4a4048"), K("6a606c"), K("948a98")
    F0, F1, FH, FLO = K("b0705c"), K("a46454"), K("d89c84"), K("5a2c28")
    HO, HG = K("2a0c0c"), K("ff7a28")
    L1, L2, L3, L4, L0 = K("d03a10"), K("f26e1a"), K("ffa838"), K("ffe680"), K("6a1c0c")
    RD, RDH, WH = K("d82828"), K("ff6850"), K("f8e8e0")
    rng = random.Random(20)
    # wall
    wall = slabs(W, 44, 24, 22, [P0, P1, P0], PH, PL, rng)
    c.paste(wall, 0, 0)
    c.rect(0, 0, W - 1, 6, ST0)
    c.hl(0, W - 1, 0, ST2)
    c.hl(0, W - 1, 6, O)
    c.hl(0, W - 1, 1, ST1)
    c.rect(0, 36, W - 1, 43, ST0)
    c.hl(0, W - 1, 36, ST2)
    c.hl(0, W - 1, 43, O)
    for x in range(0, W, 12):
        c.px(x + 2, 2, ST2)
    # pipes
    for px_ in (14, 100, 140, 226):
        c.rect(px_, 7, px_ + 4, 36, O)
        c.vl(px_ + 1, 7, 36, ST2)
        c.vl(px_ + 2, 7, 36, ST1)
        c.vl(px_ + 3, 7, 36, ST0)
    # emblems
    for ex in (52, 188):
        c.ell(ex - 14, 10, ex + 14, 38, fill=O)
        c.ell(ex - 12, 12, ex + 12, 36, fill=ST0)
        c.poly([(ex - 9, 32), (ex - 3, 18), (ex, 22), (ex + 3, 18), (ex + 9, 32)], fill=RD, outline=WH)
        c.poly([(ex - 3, 22), (ex, 16), (ex + 3, 22), (ex, 26)], fill=RDH)
        c.hl(ex - 9, ex + 9, 33, RD)
    # sides / front
    for (x0, x1) in ((0, 15), (224, 239)):
        c.rect(x0, 0, x1, H - 1, P1)
        c.paste(slabs(16, H, 16, 22, [P0, P1], PH, PL, rng, oy=0), x0, 0)
    c.vl(15, 0, H - 1, O)
    c.vl(224, 0, H - 1, O)
    # lava channels
    m = mask_img()
    md = ImageDraw.Draw(m)
    md.rectangle([3, 50, 10, 146], fill=255)
    md.rectangle([229, 50, 236, 146], fill=255)
    md.rectangle([20, 152, 219, 157], fill=255)
    liquid(c, m, [L1, L2, L3, L4, L4], [O, L0], rng, streaks=40, dark=18, sparks=10)
    c.rect(0, 148, 19, 159, ST0)
    c.rect(220, 148, 239, 159, ST0)
    c.rect(0, 148, W - 1, 151, ST0)
    c.rect(0, 158, W - 1, 159, ST0)
    c.hl(0, W - 1, 148, O)
    c.hl(0, W - 1, 149, ST2)
    c.hl(0, W - 1, 159, O)
    c.hl(0, W - 1, 158, ST1)
    # floor grating
    fl = Cv(208, 104)
    for ty in range(0, 104, 16):
        for tx in range(0, 208, 16):
            fl.bevel(tx, ty, tx + 15, ty + 15, F0 if (tx // 16 + ty // 16) % 2 else F1, FH, FLO)
            for (hx, hy) in ((3, 3), (10, 10)):
                fl.rect(tx + hx, ty + hy, tx + hx + 2, ty + hy + 2, HO)
                fl.px(tx + hx + 1, ty + hy + 2, HG)
                fl.px(tx + hx + 2, ty + hy + 2, HG)
                fl.px(tx + hx - 1, ty + hy - 1, FH) if False else None
    c.paste(fl, FL[0], FL[1])
    center_mark(c, RDH, shade=FLO)
    floor_shadow(c, 0.8, 0.9, right=True)
    return c.im


# --------------------------------------------------------------------------
# AQUA - Archie
# --------------------------------------------------------------------------
@arena("AQUA")
def aqua():
    c = Cv(seed=116)
    O = K("0c1c3c")
    H0, H1, HH, HL = K("40628c"), K("4c70a0"), K("78a0cc"), K("22406c")
    B0, B1, B2, B3 = K("1c4c9c"), K("3070d0"), K("5c9ce8"), K("b0dcff")
    D0, D1, DH, DL = K("8cacd0"), K("7c9cc4"), K("b8d4f0"), K("48688c")
    WH, NAV, RD = K("f0f8ff"), K("14306c"), K("e04040")
    rng = random.Random(21)
    # hull wall
    wall = slabs(W, 44, 30, 22, [H0, H1, H0], HH, HL, rng)
    c.paste(wall, 0, 0)
    for x in range(0, W, 30):
        for y in (3, 25):
            c.px(x + 3, y, HH)
            c.px(x + 26, y, HH)
    c.rect(0, 0, W - 1, 5, NAV)
    c.hl(0, W - 1, 0, HH)
    c.hl(0, W - 1, 5, O)
    c.rect(0, 38, W - 1, 43, NAV)
    c.hl(0, W - 1, 38, HH)
    c.hl(0, W - 1, 43, O)
    # portholes
    for ex in (30, 70, 170, 210):
        c.ell(ex - 8, 14, ex + 8, 30, fill=O)
        c.ell(ex - 7, 15, ex + 7, 29, fill=HH)
        c.ell(ex - 5, 17, ex + 5, 27, fill=B1)
        c.hl(ex - 5, ex + 5, 22, B2)
        c.hl(ex - 3, ex + 3, 25, B2)
        c.px(ex - 3, 19, B3)
        c.px(ex - 2, 18, B3)
    # emblems on the wall: stylised A
    for ex in (112, 128):
        pass
    # sides
    for (x0, x1) in ((0, 15), (224, 239)):
        c.paste(slabs(16, H, 16, 22, [H0, H1], HH, HL, rng), x0, 0)
    c.vl(15, 0, H - 1, O)
    c.vl(224, 0, H - 1, O)
    # water
    m = mask_img()
    md = ImageDraw.Draw(m)
    md.rectangle([0, 46, 8, 159], fill=255)
    md.rectangle([231, 46, 239, 159], fill=255)
    md.rectangle([0, 153, 239, 159], fill=255)
    liquid(c, m, [B0, B1, B2, B3, B3], [O, B2], rng, streaks=60, dark=30, sparks=14)
    # dock edge beams
    c.rect(9, 44, 15, 152, DL)
    c.rect(224, 44, 230, 152, DL)
    c.vl(9, 44, 152, O)
    c.vl(230, 44, 152, O)
    for y in range(52, 152, 20):
        c.rect(10, y, 14, y + 3, D1)
        c.rect(225, y, 229, y + 3, D1)
    c.rect(9, 148, 230, 152, DL)
    c.hl(9, 230, 148, DH)
    c.hl(9, 230, 152, O)
    for x in range(14, 230, 24):
        c.rect(x, 149, x + 3, 151, D1)
    # dock planks
    fl = slabs(208, 104, 52, 13, [D0, D1, D0, D1], DH, DL, rng, stagger=26)
    for ty in range(0, 104, 13):
        for tx in range(-26, 208, 52):
            fl.px(tx + 26 + 3, ty + 6, DL)
            fl.px(tx + 26 + 48, ty + 6, DL)
    c.paste(fl, FL[0], FL[1])
    center_mark(c, WH, shade=DL)
    floor_shadow(c, 0.82, 0.9, right=True)
    # bollards with rope
    for (bx, by) in ((20, 56), (219, 56), (20, 140), (219, 140)):
        c.shadow_ell(bx - 4, by - 1, bx + 6, by + 4, 0.7)
        c.rect(bx - 3, by - 6, bx + 3, by, O)
        c.rect(bx - 2, by - 5, bx + 2, by - 1, NAV)
        c.hl(bx - 3, bx + 3, by - 7, HH)
        c.px(bx - 1, by - 4, HH)
    # Aqua emblem plates above the dock
    for ex in (112, 128):
        pass
    return c.im


# --------------------------------------------------------------------------
# GBA conversion
# --------------------------------------------------------------------------
def to_555(im):
    """Snap an RGB image to what BGR555 hardware can display."""
    return im.point(lambda v: ((v >> 3) << 3) | (v >> 5))


def bgr555(col):
    return (col[0] >> 3) | ((col[1] >> 3) << 5) | ((col[2] >> 3) << 10)


def from_bgr555(v):
    r, g, b = v & 31, (v >> 5) & 31, (v >> 10) & 31
    return ((r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2))


def luma(c):
    return c[0] * 299 + c[1] * 587 + c[2] * 114


def popcount(m):
    return bin(m).count("1")


def assign_palettes(tile_masks, colors, counts, k=4):
    """Partition tile colour sets into <= k palettes of <= 15 colours (simulated annealing)."""
    rng = random.Random(1234)
    items = sorted(set(tile_masks), key=lambda m: (-popcount(m), m))
    bits = [[b for b in range(len(colors)) if (m >> b) & 1] for m in items]
    cnt = [[0] * len(colors) for _ in range(k)]
    size = [0] * k
    where = [0] * len(items)

    def add(ci, it):
        for b in bits[it]:
            if cnt[ci][b] == 0:
                size[ci] += 1
            cnt[ci][b] += 1

    def rem(ci, it):
        for b in bits[it]:
            cnt[ci][b] -= 1
            if cnt[ci][b] == 0:
                size[ci] -= 1

    def over():
        return sum(max(0, s_ - 15) for s_ in size)

    for it in range(len(items)):
        best = None
        for ci in range(k):
            new = sum(1 for b in bits[it] if cnt[ci][b] == 0)
            pen = max(0, size[ci] + new - 15) * 100 + new
            if best is None or pen < best[0]:
                best = (pen, ci)
        where[it] = best[1]
        add(best[1], it)
    def total():
        return over() * 6.0 + sum(size) * 0.15

    cost = total()
    n = 0
    steps = 120000
    while over() and n < steps:
        n += 1
        temp = 1.5 * (0.05 / 1.5) ** (n / steps)
        it = rng.randrange(len(items))
        old = where[it]
        new_ = rng.randrange(k)
        if new_ == old:
            continue
        rem(old, it)
        add(new_, it)
        nc = total()
        if nc <= cost or rng.random() < math.exp((cost - nc) / temp):
            cost = nc
            where[it] = new_
        else:
            rem(new_, it)
            add(old, it)
    dropped = 0
    clusters = []
    for ci in range(k):
        ids = [b for b in range(len(colors)) if cnt[ci][b] > 0]
        if not ids:
            continue
        if len(ids) > 15:
            ids.sort(key=lambda b: -counts[colors[b]])
            dropped += len(ids) - 15
            ids = ids[:15]
        m = 0
        for b in ids:
            m |= 1 << b
        clusters.append(m)
    return clusters, dropped


def tile_list(img):
    px = img.load()
    return [[px[tx * 8 + x, ty * 8 + y] for y in range(8) for x in range(8)]
            for ty in range(H // 8) for tx in range(W // 8)]


def build_gfx(name, src):
    """Quantise src (240x160 RGB, already 555) -> tiles/tilemap/palettes."""
    warnings = []
    merged = 0
    maxd = 0
    src = src.copy()
    while True:
        tiles_rgb = tile_list(src)
        counts = {}
        for t in tiles_rgb:
            for col in t:
                counts[col] = counts.get(col, 0) + 1
        colors = sorted(counts, key=lambda c: (-counts[c], c))
        cid = {c: i for i, c in enumerate(colors)}
        tile_masks = []
        for t in tiles_rgb:
            m = 0
            for col in set(t):
                m |= 1 << cid[col]
            tile_masks.append(m)
        clusters, dropped = assign_palettes(tile_masks, colors, counts)
        if not dropped:
            break
        # merge the two perceptually closest (usage weighted) colours and retry
        best = None
        for i in range(len(colors)):
            for j in range(i + 1, len(colors)):
                a_, b_ = colors[i], colors[j]
                d = (a_[0] - b_[0]) ** 2 * 3 + (a_[1] - b_[1]) ** 2 * 4 + (a_[2] - b_[2]) ** 2 * 2
                cost = d * counts[a_] * counts[b_] / (counts[a_] + counts[b_])
                if best is None or cost < best[0]:
                    best = (cost, i, j, d)
        _, i, j, d = best
        keep, lose = colors[i], colors[j]      # colors sorted by usage: i is the more common
        maxd = max(maxd, math.sqrt(d / 3.0))
        merged += 1
        sp = src.load()
        for y in range(H):
            for x in range(W):
                if sp[x, y] == lose:
                    sp[x, y] = keep
    if merged:
        warnings.append("%s: merged %d colours to fit palettes (max delta ~%d)" % (name, merged, maxd))

    pals = []
    for m in clusters:
        cols = [colors[b] for b in range(len(colors)) if (m >> b) & 1]
        cols.sort(key=luma)
        pals.append(cols)
    # any tile wider than 15 colours alone? handled by nearest-colour mapping below
    dark = min(colors, key=luma)
    pal_rgb = [[dark] + p + [dark] * (15 - len(p)) for p in pals]

    def nearest(pal_cols, col):
        best, bi = None, 0
        for i, pc in enumerate(pal_cols):
            d = (pc[0] - col[0]) ** 2 + (pc[1] - col[1]) ** 2 + (pc[2] - col[2]) ** 2
            if best is None or d < best:
                best, bi = d, i
        return bi, best

    cache = {}
    tile_data, tile_key, tilemap, recon = [], {}, [], Image.new("RGB", (W, H))
    err_tiles = 0
    for n, t in enumerate(tiles_rgb):
        best = None
        for pi, p in enumerate(pals):
            err = 0
            idx = []
            for col in t:
                k = (pi, col)
                if k not in cache:
                    ni, d = nearest(p, col)
                    cache[k] = (ni + 1, d)
                ni, d = cache[k]
                idx.append(ni)
                err += d
            if best is None or err < best[0]:
                best = (err, pi, idx)
        err, pi, idx = best
        if err:
            err_tiles += 1
        key = (pi, tuple(idx))
        if key not in tile_key:
            tile_key[key] = len(tile_data)
            words = []
            for y in range(8):
                v = 0
                for x in range(8):
                    v |= idx[y * 8 + x] << (4 * x)
                words.append(v)
            tile_data.append(words)
        tilemap.append(tile_key[key] | (pi << 12))
        tx, ty = n % 30, n // 30
        for y in range(8):
            for x in range(8):
                recon.putpixel((tx * 8 + x, ty * 8 + y), pal_rgb[pi][idx[y * 8 + x]])
    if len(tile_data) > MAX_TILES:
        warnings.append("%s: %d tiles exceeds %d" % (name, len(tile_data), MAX_TILES))
    if err_tiles:
        warnings.append("%s: %d tiles needed lossy colour mapping" % (name, err_tiles))
    return {
        "tiles": tile_data, "map": tilemap,
        "pal": [[bgr555(c) for c in p] for p in pal_rgb],
        "recon": recon, "warnings": warnings, "ncolors": len(colors),
    }


def title(name):
    return name.capitalize()


def write_header(gfx):
    L = ["// Generated by tools/rt_arenas.py - do not edit.",
         "#ifndef GUARD_RT_ARENAS_H", "#define GUARD_RT_ARENAS_H", "", "enum {"]
    for n in ARENA_ORDER:
        L.append("    RTC_ARENA_%s," % n)
    L += ["    RTC_ARENA_COUNT,", "};", "",
          "struct RtcArenaGfx", "{",
          "    const u32 *tiles;     // 8 u32 per tile, GBA 4bpp layout (low nibble = left pixel)",
          "    u16 tileCount;",
          "    const u16 *tilemap;   // 30*20 entries, row-major: tileIndex | (paletteNum << 12), paletteNum 0..3, no flips",
          "    const u16 *palettes;  // paletteCount * 16 colors, BGR555 (r | g<<5 | b<<10)",
          "    u8 paletteCount;",
          "};", ""]
    for n in ARENA_ORDER:
        g, t = gfx[n], title(n)
        L.append("static const u32 sArenaTiles_%s[] = {" % t)
        for tile in g["tiles"]:
            L.append("    " + ", ".join("0x%08x" % w for w in tile) + ",")
        L += ["};", "", "static const u16 sArenaMap_%s[30 * 20] = {" % t]
        for r in range(20):
            L.append("    " + ", ".join("0x%04x" % v for v in g["map"][r * 30:(r + 1) * 30]) + ",")
        L += ["};", "", "static const u16 sArenaPal_%s[] = {" % t]
        for p in g["pal"]:
            L.append("    " + ", ".join("0x%04x" % v for v in p) + ",")
        L += ["};", ""]
    L.append("static const struct RtcArenaGfx sArenaGfx[RTC_ARENA_COUNT] = {")
    for n in ARENA_ORDER:
        g, t = gfx[n], title(n)
        L.append("    [RTC_ARENA_%s] = {sArenaTiles_%s, %d, sArenaMap_%s, sArenaPal_%s, %d}," %
                 (n, t, len(g["tiles"]), t, t, len(g["pal"])))
    L += ["};", "", "#endif // GUARD_RT_ARENAS_H", ""]
    with open(OUT_H, "w", newline="\n") as f:
        f.write("\n".join(L))


def decode_header(path):
    """Rebuild every arena image from the generated header text."""
    text = Path(path).read_text()
    out = {}
    for n in ARENA_ORDER:
        t = title(n)

        def arr(prefix):
            m = re.search(r"%s_%s(?:\[[^\]]*\])+ = \{(.*?)\};" % (prefix, t), text, re.S)
            return [int(v, 16) for v in re.findall(r"0x[0-9a-fA-F]+", m.group(1))]
        tiles, tmap, pal = arr("sArenaTiles"), arr("sArenaMap"), arr("sArenaPal")
        img = Image.new("RGB", (W, H))
        for n_, e in enumerate(tmap):
            ti, pi = e & 0x3FF, e >> 12
            tx, ty = n_ % 30, n_ // 30
            for y in range(8):
                word = tiles[ti * 8 + y]
                for x in range(8):
                    idx = (word >> (4 * x)) & 15
                    if idx == 0:
                        raise SystemExit("index 0 used in %s" % n)
                    img.putpixel((tx * 8 + x, ty * 8 + y), from_bgr555(pal[pi * 16 + idx]))
        out[n] = img
    return out


# --------------------------------------------------------------------------
# previews
# --------------------------------------------------------------------------
def guide_overlay(im):
    g = im.copy().convert("RGBA")
    ov = Image.new("RGBA", g.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for (a, b, c_, e) in ((0, 0, 11, 3), (12, 0, 29, 2), (0, 14, 12, 19), (19, 16, 29, 19)):
        d.rectangle([a * 8, b * 8, c_ * 8 + 7, e * 8 + 7], fill=(255, 0, 0, 90))
    d.rectangle([FL[0], FL[1], FL[2], FL[3]], outline=(0, 255, 0, 255))
    d.rectangle([104, 8, 135, 43], outline=(255, 255, 0, 255))
    return Image.alpha_composite(g, ov).convert("RGB")


def contact_sheet(images, cols=4, scale=1, label=True):
    iw, ih = W * scale, H * scale
    pad = 14
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (iw + 4) + 4, rows * (ih + pad + 4) + 4), (40, 40, 40))
    d = ImageDraw.Draw(sheet)
    for i, (n, im) in enumerate(images):
        x = 4 + (i % cols) * (iw + 4)
        y = 4 + (i // cols) * (ih + pad + 4)
        d.text((x + 2, y + 1), n, fill=(255, 255, 255))
        sheet.paste(im.resize((iw, ih), Image.NEAREST) if scale != 1 else im, (x, y + pad))
    return sheet


def main():
    args = sys.argv[1:]
    prev = DEFAULT_PREVIEW
    only = None
    guides = False
    i = 0
    while i < len(args):
        if args[i] == "--preview":
            prev = args[i + 1]
            i += 1
        elif args[i] == "--only":
            only = [s.upper() for s in args[i + 1].split(",")]
            i += 1
        elif args[i] == "--guides":
            guides = True
        i += 1
    os.makedirs(prev, exist_ok=True)

    names = [n for n in ARENA_ORDER if n in ARENAS and (only is None or n in only)]
    srcs, gfx, orig = {}, {}, {}
    for n in names:
        srcs[n] = to_555(ARENAS[n]())
        orig[n] = srcs[n]
        gfx[n] = build_gfx(n, srcs[n])
        for w in gfx[n]["warnings"]:
            print("WARNING:", w)
        lossy = sum(1 for a, b in zip(gfx[n]["recon"].getdata(), srcs[n].getdata()) if a != b)
        print("  px changed by palette fitting: %d" % lossy)
        srcs[n] = gfx[n]["recon"]
        srcs[n].resize((W * 3, H * 3), Image.NEAREST).save(os.path.join(prev, "arena_%s.png" % n.lower()))
        if guides:
            guide_overlay(srcs[n]).resize((W * 3, H * 3), Image.NEAREST).save(
                os.path.join(prev, "guide_%s.png" % n.lower()))
        print("%-9s tiles=%3d pals=%d colors=%d" % (n, len(gfx[n]["tiles"]), len(gfx[n]["pal"]), gfx[n]["ncolors"]))
    contact_sheet([(n, srcs[n]) for n in names]).save(os.path.join(prev, "contact_sheet.png"))

    if all(n in ARENAS for n in ARENA_ORDER) and only is None:
        write_header(gfx)
        dec = decode_header(OUT_H)
        bad = False
        for n in ARENA_ORDER:
            diff = sum(1 for a, b in zip(dec[n].getdata(), gfx[n]["recon"].getdata()) if a != b)
            lossy = sum(1 for a, b in zip(dec[n].getdata(), orig[n].getdata()) if a != b)
            if diff:
                bad = True
            print("roundtrip %-9s header-vs-recon diff=%d  vs-source diff=%d px" % (n, diff, lossy))
        contact_sheet([(n, dec[n]) for n in ARENA_ORDER]).save(os.path.join(prev, "roundtrip_sheet.png"))
        if bad:
            raise SystemExit("round-trip mismatch")
        print("wrote", OUT_H)


if __name__ == "__main__":
    main()
