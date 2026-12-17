#!/usr/bin/env python3
"""World's Worst Alarm Clock: Wake the Cat.

Deterministic, stdlib-only renderer. Draws a frantic anthropomorphic alarm
clock failing to wake a blissfully sleeping orange cat, supersampled 2x and
box-downscaled to a 1024x1024 PNG. No text anywhere in the image.
"""
import math
import os
import struct
import zlib

SS = 2
W = 1024
H = 1024
IW = W * SS
IH = H * SS

INK = (58, 32, 40)          # warm dark outline
INK_SOFT = (84, 48, 52)


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    def __init__(self):
        self.buf = bytearray(IW * IH * 3)

    # -- low level -----------------------------------------------------
    def _blend_span(self, y, x0, x1, color, alpha):
        if y < 0 or y >= IH:
            return
        x0 = max(0, x0)
        x1 = min(IW - 1, x1)
        if x1 < x0:
            return
        buf = self.buf
        base = y * IW * 3
        r, g, b = color
        if alpha >= 255:
            row = bytes((r, g, b)) * (x1 - x0 + 1)
            buf[base + x0 * 3: base + (x1 + 1) * 3] = row
        else:
            ia = 255 - alpha
            for x in range(x0, x1 + 1):
                i = base + x * 3
                buf[i] = (r * alpha + buf[i] * ia) // 255
                buf[i + 1] = (g * alpha + buf[i + 1] * ia) // 255
                buf[i + 2] = (b * alpha + buf[i + 2] * ia) // 255

    def _px(self, x, y, color, alpha):
        if 0 <= x < IW and 0 <= y < IH:
            i = (y * IW + x) * 3
            if alpha >= 255:
                self.buf[i:i + 3] = bytes(color)
            else:
                ia = 255 - alpha
                for k in range(3):
                    self.buf[i + k] = (color[k] * alpha + self.buf[i + k] * ia) // 255

    # -- shapes (design coords, 1024 space) ----------------------------
    def vgrad_rect(self, x0, y0, x1, y1, top, bottom):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            t = (yy / SS - y0) / max(1.0, (y1 - y0))
            self._blend_span(yy, int(x0 * SS), int(x1 * SS) - 1, lerp(top, bottom, t), 255)

    def rect(self, x0, y0, x1, y1, color, alpha=255):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            self._blend_span(yy, int(x0 * SS), int(x1 * SS) - 1, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255, grad=None):
        """grad: optional (top_color, bottom_color) vertical gradient."""
        y_lo = int((cy - ry) * SS)
        y_hi = int((cy + ry) * SS)
        for yy in range(y_lo, y_hi + 1):
            dy = (yy / SS - cy) / ry
            if abs(dy) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            col = color
            if grad is not None:
                col = lerp(grad[0], grad[1], (dy + 1.0) / 2.0)
            self._blend_span(yy, int((cx - dx) * SS), int((cx + dx) * SS), col, alpha)

    def rot_ellipse(self, cx, cy, rx, ry, deg, color, alpha=255, grad=None):
        # analytic row spans: u=(px*ct+py*st)/rx, v=(-px*st+py*ct)/ry,
        # u^2+v^2<=1 is a quadratic in px for each row
        th = math.radians(deg)
        ct, st = math.cos(th), math.sin(th)
        ext = math.sqrt(rx * rx + ry * ry)
        a_coef = ct / rx
        c_coef = -st / ry
        q2 = a_coef * a_coef + c_coef * c_coef
        for yy in range(int((cy - ext) * SS), int((cy + ext) * SS) + 1):
            py = yy / SS - cy
            b_coef = py * st / rx
            d_coef = py * ct / ry
            q1 = 2 * (a_coef * b_coef + c_coef * d_coef)
            q0 = b_coef * b_coef + d_coef * d_coef - 1.0
            disc = q1 * q1 - 4 * q2 * q0
            if disc < 0:
                continue
            root = math.sqrt(disc)
            x_lo = cx + (-q1 - root) / (2 * q2)
            x_hi = cx + (-q1 + root) / (2 * q2)
            col = color
            if grad is not None:
                col = lerp(grad[0], grad[1], max(0.0, min(1.0, (py / ry + 1) / 2)))
            self._blend_span(yy, int(x_lo * SS), int(x_hi * SS), col, alpha)

    def polygon(self, pts, color, alpha=255, grad=None):
        ys = [p[1] for p in pts]
        y_lo, y_hi = int(min(ys) * SS), int(max(ys) * SS)
        n = len(pts)
        for yy in range(y_lo, y_hi + 1):
            y = yy / SS
            xs = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            col = color
            if grad is not None:
                col = lerp(grad[0], grad[1], (y - min(ys)) / max(1.0, max(ys) - min(ys)))
            for i in range(0, len(xs) - 1, 2):
                self._blend_span(yy, int(xs[i] * SS), int(xs[i + 1] * SS), col, alpha)

    def capsule(self, x1, y1, x2, y2, width, color, alpha=255):
        # analytic row spans: union of the two endpoint discs and the
        # band of points within r of the segment with projection in [0,1]
        r = width / 2.0
        y_lo = int((min(y1, y2) - r) * SS)
        y_hi = int((max(y1, y2) + r) * SS)
        dx, dy = x2 - x1, y2 - y1
        length2 = dx * dx + dy * dy
        length = math.sqrt(length2)
        for yy in range(y_lo, y_hi + 1):
            py = yy / SS
            spans = []
            for (ex, ey) in ((x1, y1), (x2, y2)):
                ddy = py - ey
                if abs(ddy) <= r:
                    ddx = math.sqrt(r * r - ddy * ddy)
                    spans.append((ex - ddx, ex + ddx))
            if length2 > 0:
                # perpendicular band: |(x-x1)*dy - (py-y1)*dx| <= r*length
                band = None
                if abs(dy) > 1e-9:
                    c = (py - y1) * dx
                    lo = x1 + (c - r * length) / dy
                    hi = x1 + (c + r * length) / dy
                    band = (min(lo, hi), max(lo, hi))
                elif abs((py - y1) * dx) <= r * length:
                    band = (-1e9, 1e9)
                # projection window: 0 <= (x-x1)*dx + (py-y1)*dy <= length2
                proj = None
                if abs(dx) > 1e-9:
                    c = (py - y1) * dy
                    lo = x1 - c / dx
                    hi = x1 + (length2 - c) / dx
                    proj = (min(lo, hi), max(lo, hi))
                elif 0 <= (py - y1) * dy <= length2:
                    proj = (-1e9, 1e9)
                if band is not None and proj is not None:
                    lo = max(band[0], proj[0])
                    hi = min(band[1], proj[1])
                    if lo <= hi:
                        spans.append((lo, hi))
            if not spans:
                continue
            spans.sort()
            cur_lo, cur_hi = spans[0]
            for lo, hi in spans[1:]:
                if lo <= cur_hi:
                    cur_hi = max(cur_hi, hi)
                else:
                    self._blend_span(yy, int(cur_lo * SS), int(cur_hi * SS),
                                     color, alpha)
                    cur_lo, cur_hi = lo, hi
            self._blend_span(yy, int(cur_lo * SS), int(cur_hi * SS), color, alpha)

    def polyline(self, pts, width, color, alpha=255):
        for i in range(len(pts) - 1):
            self.capsule(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], width, color, alpha)
        for (x, y) in pts:
            self.ellipse(x, y, width / 2, width / 2, color, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color, alpha=255):
        steps = max(24, int(abs(a1 - a0) * max(rx, ry) / 3))
        prev = None
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
            if prev is not None:
                self.capsule(prev[0], prev[1], p[0], p[1], width, color, alpha)
            prev = p

    def bezier(self, p0, p1, p2, p3, width, color, alpha=255):
        steps = 64
        prev = p0
        for i in range(1, steps + 1):
            t = i / steps
            mt = 1 - t
            x = mt**3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t**3 * p3[0]
            y = mt**3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t**3 * p3[1]
            self.capsule(prev[0], prev[1], x, y, width, color, alpha)
            prev = (x, y)

    def glow(self, cx, cy, rx, ry, color, max_alpha):
        """Soft radial glow, computed in 2x2 blocks to stay fast."""
        for yy in range(int((cy - ry) * SS), int((cy + ry) * SS), 2):
            py = (yy / SS - cy) / ry
            if abs(py) >= 1:
                continue
            dx = rx * math.sqrt(1 - py * py)
            for xx in range(int((cx - dx) * SS), int((cx + dx) * SS), 2):
                px = (xx / SS - cx) / rx
                d2 = px * px + py * py
                if d2 >= 1:
                    continue
                a = int(max_alpha * (1 - d2) ** 1.6)
                if a > 0:
                    for oy in (0, 1):
                        for ox in (0, 1):
                            self._px(xx + ox, yy + oy, color, a)

    def droplet(self, cx, cy, s, color, alpha=255, tilt=0):
        # teardrop: circle bottom + triangle tip, rotated by tilt degrees
        th = math.radians(tilt)
        def rot(x, y):
            return (cx + x * math.cos(th) - y * math.sin(th),
                    cy + x * math.sin(th) + y * math.cos(th))
        tip = rot(0, -1.7 * s)
        left = rot(-0.85 * s, 0.25 * s)
        right = rot(0.85 * s, 0.25 * s)
        base = rot(0, 0.35 * s)
        self.polygon([tip, left, right], color, alpha)
        self.ellipse(base[0], base[1], 0.85 * s, 0.8 * s, color, alpha)
        hl = rot(-0.3 * s, 0.15 * s)
        self.ellipse(hl[0], hl[1], 0.22 * s, 0.3 * s, (255, 255, 255), 150)


def outlined_ellipse(cv, cx, cy, rx, ry, fill, ow=7, grad=None, alpha=255):
    cv.ellipse(cx, cy, rx + ow / 2, ry + ow / 2, INK)
    cv.ellipse(cx, cy, rx - ow / 2, ry - ow / 2, fill, alpha, grad)


def crescent(cv, cx, cy, rx, ry, color, alpha=90):
    """Bottom-right crescent shading: dark ellipse, top-left re-covered
    is handled by caller order; here we stamp an offset soft shade."""
    cv.ellipse(cx + rx * 0.16, cy + ry * 0.20, rx * 0.86, ry * 0.82, color, alpha)


# ---------------------------------------------------------------- scene
def draw(cv):
    # ---- room: dawn wall + floor -------------------------------------
    cv.vgrad_rect(0, 0, 1024, 760, (43, 46, 92), (247, 166, 110))
    cv.vgrad_rect(0, 740, 1024, 1024, (146, 86, 66), (92, 52, 46))
    # floor boards
    for i, y in enumerate(range(780, 1024, 52)):
        cv.capsule(0, y, 1024, y - 14, 4, (70, 40, 38), 120)
    for x in range(90, 1024, 190):
        cv.capsule(x, 1024, x + 60, 748, 4, (70, 40, 38), 70)
    # warm dawn glow from window side
    cv.glow(250, 260, 520, 420, (255, 190, 110), 70)
    cv.glow(850, 180, 380, 300, (255, 150, 120), 40)

    # ---- window with sunrise + shouting bird (top left) --------------
    wx0, wy0, wx1, wy1 = 64, 58, 392, 404
    cv.rect(wx0 - 14, wy0 - 14, wx1 + 14, wy1 + 14, INK)
    # sky inside
    for yy in range(int(wy0 * SS), int(wy1 * SS)):
        t = (yy / SS - wy0) / (wy1 - wy0)
        col = lerp((70, 80, 160), (255, 176, 96), t ** 1.25)
        cv._blend_span(yy, int(wx0 * SS), int(wx1 * SS) - 1, col, 255)
    # sun low on horizon, rays
    sunx, suny = 228, 330
    cv.glow(sunx, suny, 190, 170, (255, 214, 130), 130)
    for ang in range(180, 361, 24):
        a = math.radians(ang)
        cv.capsule(sunx + 78 * math.cos(a), suny + 78 * math.sin(a),
                   sunx + 108 * math.cos(a), suny + 108 * math.sin(a),
                   9, (255, 196, 92), 220)
    outlined_ellipse(cv, sunx, suny, 66, 66, (255, 205, 92), 6,
                     grad=((255, 232, 150), (255, 170, 80)))
    # sleepy sun face: closed eye + yawn (even the sun is tired)
    cv.arc(sunx - 24, suny - 8, 15, 11, 15, 165, 6, INK)
    cv.arc(sunx + 26, suny - 8, 15, 11, 15, 165, 6, INK)
    outlined_ellipse(cv, sunx + 1, suny + 26, 13, 16, (146, 74, 52), 5)
    cv.ellipse(sunx + 1, suny + 34, 8, 7, (232, 120, 110))
    # distant rooftops silhouette
    cv.polygon([(wx0, wy1), (wx0, 356), (140, 356), (170, 330), (210, 356),
                (292, 356), (322, 334), (356, 356), (wx1, 356), (wx1, wy1)],
               (74, 52, 92))
    # window cross bars + sill
    cv.rect((wx0 + wx1) / 2 - 7, wy0, (wx0 + wx1) / 2 + 7, wy1, (92, 58, 66))
    cv.rect(wx0, 216, wx1, 230, (92, 58, 66))
    cv.rect(wx0 - 26, wy1 + 8, wx1 + 26, wy1 + 34, INK)
    cv.rect(wx0 - 20, wy1 + 12, wx1 + 20, wy1 + 28, (168, 104, 84))
    # curtains
    for side, cx in ((0, wx0 + 6), (1, wx1 - 6)):
        pts = [(cx - 34, wy0 - 6), (cx + 40, wy0 - 6), (cx + 22, 210),
               (cx + 34, 330), (cx - 6, 356), (cx - 26, 300), (cx - 14, 180)]
        cv.polygon(pts, (196, 74, 96), grad=((222, 102, 122), (158, 54, 80)))
        cv.polyline(pts + [pts[0]], 6, INK)
        cv.capsule(cx - 6, 60, cx - 2, 320, 7, (150, 48, 74), 160)
        cv.capsule(cx + 16, 60, cx + 12, 300, 7, (150, 48, 74), 130)

    # bird on the sill, also shouting at the cat
    bx, by = 352, 392
    cv.ellipse(bx + 4, by + 40, 46, 10, (0, 0, 0), 60)          # shadow
    # tail
    cv.polygon([(bx + 26, by + 6), (bx + 74, by - 26), (bx + 80, by - 6),
                (bx + 40, by + 22)], (52, 120, 196))
    cv.polyline([(bx + 26, by + 6), (bx + 74, by - 26), (bx + 80, by - 6),
                 (bx + 40, by + 22), (bx + 26, by + 6)], 6, INK)
    outlined_ellipse(cv, bx, by, 40, 36, (84, 168, 232), 6,
                     grad=((140, 205, 250), (62, 132, 214)))
    cv.ellipse(bx - 6, by + 14, 24, 18, (240, 248, 255))        # belly
    # wing flapping up
    cv.polygon([(bx + 8, by - 8), (bx + 52, by - 58), (bx + 62, by - 40),
                (bx + 26, by + 8)], (52, 120, 196))
    cv.polyline([(bx + 8, by - 8), (bx + 52, by - 58), (bx + 62, by - 40),
                 (bx + 26, by + 8), (bx + 8, by - 8)], 6, INK)
    # head, bulging eye, wide-open beak aimed right (toward cat)
    outlined_ellipse(cv, bx - 26, by - 34, 27, 25, (84, 168, 232), 6,
                     grad=((140, 205, 250), (62, 132, 214)))
    cv.capsule(bx - 34, by - 56, bx - 44, by - 78, 7, (52, 120, 196))  # crest
    cv.capsule(bx - 22, by - 58, bx - 24, by - 82, 7, (52, 120, 196))
    outlined_ellipse(cv, bx - 18, by - 40, 11, 12, (255, 255, 255), 4)
    cv.ellipse(bx - 13, by - 40, 5, 6, INK)
    cv.ellipse(bx - 15, by - 44, 2, 2, (255, 255, 255))
    # open beak (two triangles)
    cv.polygon([(bx - 2, by - 42), (bx + 34, by - 52), (bx + 2, by - 28)], (255, 170, 44))
    cv.polygon([(bx - 2, by - 26), (bx + 30, by - 14), (bx - 4, by - 12)], (244, 140, 36))
    cv.polyline([(bx - 2, by - 42), (bx + 34, by - 52), (bx + 2, by - 28)], 5, INK)
    cv.polyline([(bx - 2, by - 26), (bx + 30, by - 14), (bx - 4, by - 12)], 5, INK)
    cv.ellipse(bx + 6, by - 24, 9, 6, (196, 74, 84))             # tongue/mouth
    # legs
    cv.capsule(bx - 12, by + 32, bx - 14, by + 48, 6, (244, 140, 36))
    cv.capsule(bx + 12, by + 32, bx + 16, by + 48, 6, (244, 140, 36))
    # sound arcs from beak
    for r in (26, 46, 66):
        cv.arc(bx + 30, by - 30, r, r * 0.8, -52, 52, 7, (255, 214, 110), 235)

    # ---- wall picture (crooked, shaken) + hanging stars --------------
    cv.polygon([(486, 96), (636, 78), (648, 212), (498, 230)], INK)
    cv.polygon([(498, 108), (626, 92), (636, 200), (508, 216)], (250, 238, 214))
    cv.ellipse(566, 138, 30, 30, (255, 196, 92))                 # tiny moon pic
    cv.ellipse(580, 130, 26, 26, (250, 238, 214))
    for (sx, sy) in ((524, 184), (606, 176), (548, 120)):
        cv.polygon([(sx, sy - 11), (sx + 4, sy - 3), (sx + 12, sy - 2),
                    (sx + 5, sy + 3), (sx + 7, sy + 11), (sx, sy + 6),
                    (sx - 7, sy + 11), (sx - 5, sy + 3), (sx - 12, sy - 2),
                    (sx - 4, sy - 3)], (255, 196, 92))
    # dangling star mobile, swinging
    cv.capsule(720, 0, 748, 108, 4, (240, 220, 200), 180)
    cv.capsule(812, 0, 796, 74, 4, (240, 220, 200), 180)
    for (sx, sy, s) in ((750, 128, 22), (794, 92, 16)):
        cv.polygon([(sx, sy - s), (sx + s * 0.32, sy - s * 0.24),
                    (sx + s, sy - s * 0.18), (sx + s * 0.42, sy + s * 0.26),
                    (sx + s * 0.6, sy + s * 0.9), (sx, sy + s * 0.5),
                    (sx - s * 0.6, sy + s * 0.9), (sx - s * 0.42, sy + s * 0.26),
                    (sx - s, sy - s * 0.18), (sx - s * 0.32, sy - s * 0.24)],
                   (255, 205, 92))
        cv.polyline([(sx, sy - s), (sx + s, sy - s * 0.18), (sx + s * 0.6, sy + s * 0.9),
                     (sx - s * 0.6, sy + s * 0.9), (sx - s, sy - s * 0.18),
                     (sx, sy - s)], 5, INK)

    # ---- bed ----------------------------------------------------------
    # headboard
    cv.polygon([(36, 470), (36, 800), (120, 800), (120, 470)], (104, 62, 72))
    cv.ellipse(78, 470, 46, 46, (122, 74, 84))
    cv.polyline([(36, 800), (36, 470)], 8, INK)
    cv.arc(78, 470, 46, 46, 180, 360, 8, INK)
    # mattress (ends before the clock, which stands on the floor)
    cv.polygon([(60, 742), (796, 742), (828, 826), (60, 826)], INK)
    cv.polygon([(66, 748), (792, 748), (820, 820), (66, 820)], (250, 240, 224),
               grad=((255, 248, 234), (232, 210, 186)))
    # bed skirt / frame + legs
    cv.polygon([(60, 826), (828, 826), (808, 902), (80, 902)], (122, 74, 84),
               grad=((142, 88, 98), (96, 56, 68)))
    cv.polyline([(60, 826), (828, 826), (808, 902), (80, 902), (60, 826)], 7, INK)
    for lx in (110, 748):
        cv.rect(lx, 902, lx + 26, 962, (80, 46, 54))
        cv.rect(lx, 902, lx + 26, 962, INK, 0)
        cv.polyline([(lx, 902), (lx, 962), (lx + 26, 962), (lx + 26, 902)], 6, INK)
    # soft shadow under cat mass
    cv.ellipse(470, 770, 380, 66, (60, 30, 40), 70)

    # ---- pillow (behind cat head, squashed) ---------------------------
    cv.rot_ellipse(548, 596, 252, 128, -7, INK)
    cv.rot_ellipse(548, 592, 240, 116, -7, (255, 244, 226),
                   grad=((255, 250, 238), (240, 214, 190)))
    cv.arc(360, 560, 60, 84, 100, 265, 7, (226, 196, 172))
    cv.arc(742, 560, 56, 80, -80, 80, 7, (226, 196, 172))
    # pillow creases from the cat's weight
    cv.bezier((420, 640), (520, 676), (640, 676), (730, 636), 6, (232, 204, 180))

    # ================= THE CAT (huge, blissful) ========================
    CAT = (247, 155, 60)
    CAT_HI = (255, 183, 92)
    CAT_LO = (224, 116, 36)
    CAT_DARK = (196, 88, 26)
    CREAM = (255, 238, 214)

    # tail base behind body (front curl is drawn over the blanket later)
    cv.bezier((196, 742), (120, 830), (300, 902), (470, 878), 64, INK)
    cv.bezier((196, 742), (120, 830), (300, 902), (470, 878), 50, CAT)

    # body: big slumped loaf
    outlined_ellipse(cv, 428, 648, 348, 216, CAT, 9, grad=(CAT_HI, CAT_LO))
    crescent(cv, 428, 648, 330, 200, CAT_DARK, 66)
    cv.ellipse(300, 540, 190, 96, (255, 205, 130), 110)          # top light
    # back stripes (short curved strokes, ends inside silhouette)
    for (sx, sy, ln) in ((196, 560, 92), (282, 516, 112), (378, 496, 118),
                         (472, 500, 104), (560, 528, 84)):
        cv.bezier((sx, sy), (sx + 8, sy + ln * 0.4), (sx + 4, sy + ln * 0.75),
                  (sx - 8, sy + ln), 21, CAT_DARK, 225)
    # haunch curve
    cv.arc(238, 668, 128, 142, -38, 96, 8, CAT_DARK, 200)
    # belly cream patch peeking
    cv.ellipse(430, 772, 210, 84, CREAM, 235)
    cv.arc(430, 772, 210, 84, 18, 162, 6, (232, 196, 160))

    # ears (behind head): left ear flopped, right ear under paw
    # left ear, folded down in total surrender to sleep
    cv.polygon([(452, 392), (402, 300), (512, 330)], INK)
    cv.polygon([(456, 384), (418, 316), (500, 338)], CAT)
    cv.polygon([(458, 372), (436, 330), (488, 344)], (250, 160, 150))
    # right ear upright-ish (the one being shouted into)
    cv.polygon([(676, 330), (726, 238), (772, 360)], INK)
    cv.polygon([(686, 334), (724, 262), (758, 352)], CAT)
    cv.polygon([(700, 332), (724, 286), (744, 344)], (250, 160, 150))

    # head: big round, sunk into pillow
    outlined_ellipse(cv, 596, 492, 196, 178, CAT, 9, grad=(CAT_HI, CAT_LO))
    crescent(cv, 596, 492, 182, 164, CAT_DARK, 60)
    cv.ellipse(520, 396, 118, 66, (255, 205, 130), 105)
    # forehead stripes
    for sx in (540, 596, 652):
        cv.bezier((sx, 336), (sx + 4, 372), (sx + 2, 398), (sx - 4, 424),
                  17, CAT_DARK, 225)
    # cheek stripes
    for (x1, y1, x2, y2) in ((424, 512, 486, 524), (430, 556, 490, 556),
                             (706, 524, 764, 512), (702, 556, 762, 556)):
        cv.capsule(x1, y1, x2, y2, 14, CAT_DARK, 210)
    # muzzle
    cv.ellipse(596, 576, 108, 72, CREAM)
    cv.arc(596, 576, 108, 72, 14, 166, 6, (232, 196, 160))
    # closed blissful eyes: deep happy arcs
    cv.arc(512, 486, 42, 34, 12, 168, 11, INK)
    cv.arc(680, 486, 42, 34, 12, 168, 11, INK)
    # tiny lash flicks
    cv.capsule(472, 500, 456, 512, 8, INK)
    cv.capsule(720, 500, 736, 512, 8, INK)
    # rosy cheeks
    cv.glow(468, 556, 62, 40, (255, 120, 130), 120)
    cv.glow(726, 556, 62, 40, (255, 120, 130), 120)
    for (cx0) in (468, 726):
        for i in range(3):
            cv.capsule(cx0 - 26 + i * 4, 544 + i * 13, cx0 + 22 - i * 4,
                       538 + i * 13, 6, (240, 110, 120), 150)
    # nose + contented smile
    cv.polygon([(578, 548), (614, 548), (596, 570)], (232, 104, 118))
    cv.polyline([(578, 548), (614, 548), (596, 570), (578, 548)], 6, INK)
    cv.arc(572, 566, 26, 20, 8, 118, 8, INK)
    cv.arc(620, 566, 26, 20, 62, 172, 8, INK)
    # drool bubble at left mouth corner, glistening
    outlined_ellipse(cv, 534, 608, 28, 32, (186, 228, 250), 5, alpha=215)
    cv.ellipse(523, 593, 8, 12, (255, 255, 255), 220)
    cv.capsule(522, 580, 530, 592, 6, (150, 205, 240), 200)
    # whiskers, relaxed droop
    for (x1, y1, x2, y2) in ((500, 566, 396, 544), (498, 590, 400, 592),
                             (504, 612, 420, 638), (692, 566, 796, 544),
                             (694, 590, 792, 592), (688, 612, 772, 638)):
        cv.bezier((x1, y1), ((x1 + x2) / 2, y1 - 8), ((x1 + x2) / 2, y2 + 4),
                  (x2, y2), 5, (255, 246, 232), 225)

    # front paw tucked under chin (pillow-paw)
    cv.rot_ellipse(520, 692, 96, 52, 16, INK)
    cv.rot_ellipse(520, 690, 86, 43, 16, CAT, grad=(CAT_HI, CAT_LO))
    for i in range(3):
        cv.capsule(566 + i * 22, 664 + i * 6, 574 + i * 22, 692 + i * 6, 7, CAT_DARK)
    cv.ellipse(596, 700, 30, 24, CREAM)                          # toe beans hint
    # ---- blanket draped over lower cat, yanked toward the clock -----
    # wavy top edge hugging the belly, scalloped hem hanging off the bed
    blanket = [(104, 800), (210, 758), (340, 736), (500, 730), (650, 742),
               (768, 760), (866, 712), (892, 786), (884, 858), (820, 838),
               (748, 866), (668, 842), (588, 870), (508, 844), (428, 872),
               (348, 846), (268, 874), (192, 848), (120, 872), (96, 838)]
    cv.polygon(blanket, INK)
    inner = [(112, 798), (214, 768), (342, 748), (500, 742), (648, 754),
             (762, 770), (858, 726), (882, 786), (874, 846), (818, 826),
             (748, 854), (668, 830), (588, 858), (508, 832), (428, 860),
             (348, 834), (268, 862), (194, 836), (126, 858), (106, 836)]
    cv.polygon(inner, (32, 138, 140), grad=((52, 172, 168), (22, 104, 116)))
    # soft top fold highlight following the wavy edge
    cv.bezier((130, 792), (320, 742), (560, 738), (756, 766), 10,
              (110, 214, 204), 160)
    # blanket pattern: pale moons + dots (no letters)
    for (mx, my) in ((240, 824), (470, 806), (690, 824), (350, 856), (590, 852)):
        cv.ellipse(mx, my, 17, 17, (255, 226, 150), 220)
        cv.ellipse(mx + 8, my - 5, 14, 14, (36, 148, 148), 235)
    for (dx, dy) in ((180, 850), (410, 830), (760, 800), (640, 788), (300, 800)):
        cv.ellipse(dx, dy, 7, 7, (190, 240, 232), 200)
    # folds
    for (x1, y1, x2, y2) in ((220, 788, 250, 862), (430, 772, 452, 860),
                             (640, 776, 656, 856), (800, 760, 824, 840)):
        cv.bezier((x1, y1), (x1 + 14, (y1 + y2) / 2), (x2 - 12, (y1 + y2) / 2),
                  (x2, y2), 9, (18, 92, 104), 190)
        cv.bezier((x1 + 16, y1), (x1 + 28, (y1 + y2) / 2), (x2 + 2, (y1 + y2) / 2),
                  (x2 + 14, y2), 7, (96, 205, 196), 150)
    # stretched corner + tension lines toward clock hand
    cv.polygon([(864, 728), (936, 690), (892, 770)], (32, 138, 140))
    cv.polyline([(864, 728), (936, 690), (892, 770)], 7, INK)
    for i in range(3):
        cv.capsule(842, 740 + i * 18, 912, 700 + i * 16, 5, (16, 84, 96), 200)
    # cat paw gripping blanket edge, refusing to let go (over blanket)
    cv.rot_ellipse(700, 756, 74, 42, -18, INK)
    cv.rot_ellipse(700, 754, 65, 34, -18, CAT, grad=(CAT_HI, CAT_LO))
    for i in range(3):
        cv.capsule(736 + i * 18, 728 + i * 10, 744 + i * 18, 754 + i * 10, 7, CAT_DARK)
    # tail curling over the blanket front, tip thumping lazily
    cv.bezier((150, 786), (170, 872), (360, 896), (520, 862), 62, INK)
    cv.bezier((150, 786), (170, 872), (360, 896), (520, 862), 48, CAT)
    cv.bezier((162, 776), (196, 850), (360, 872), (500, 846), 18, CAT_HI, 170)
    for (tx, ty) in ((212, 848), (296, 874), (384, 880), (464, 868)):
        cv.capsule(tx - 5, ty - 22, tx + 7, ty + 22, 16, CAT_DARK, 235)
    outlined_ellipse(cv, 540, 858, 38, 28, CREAM, 6)            # tail tip
    # hind paw flopped on top of blanket, toes spread in bliss
    cv.rot_ellipse(268, 792, 82, 44, -14, INK)
    cv.rot_ellipse(268, 790, 73, 36, -14, CAT, grad=(CAT_HI, CAT_LO))
    for dx in (-42, -15, 13, 40):
        outlined_ellipse(cv, 268 + dx, 762 - abs(dx) // 6, 16, 14, CREAM, 5)
    cv.ellipse(268, 796, 28, 19, (250, 160, 150))                # main pad

    # (paw clamped over the ear is drawn later, in front of the megaphone)

    # sleep bubbles drifting up (round, no letters), pale and glassy
    for (sx, sy, sr) in ((470, 300, 17), (424, 244, 25), (368, 176, 35)):
        cv.ellipse(sx, sy, sr + 3, sr + 3, (140, 180, 210))
        cv.ellipse(sx, sy, sr, sr, (214, 240, 252), 235)
        cv.ellipse(sx - sr * 0.34, sy - sr * 0.38, sr * 0.28, sr * 0.19,
                   (255, 255, 255), 240)
        cv.arc(sx, sy, sr * 0.78, sr * 0.78, 30, 120, 4, (170, 210, 238), 200)

    # ================= THE CLOCK (frantic) ==============================
    CLK = (216, 56, 62)
    CLK_HI = (244, 96, 92)
    CLK_LO = (168, 34, 48)
    GOLD = (255, 190, 64)
    GOLD_LO = (222, 146, 32)
    ccx, ccy, cr = 856, 452, 128

    # motion arcs behind bells (drawn first)
    for (mx, my) in ((772, 300), (940, 300)):
        for r in (58, 84, 110):
            cv.arc(mx, my, r, r * 0.92, 196, 344, 9, (255, 214, 110), 225)
    # sound/shock arcs radiating from clock body
    for r in (158, 190):
        cv.arc(ccx, ccy, r, r, -128, -18, 8, (255, 190, 120), 170)

    # legs: one planted on the floor beside the bed, one kicking wildly
    cv.ellipse(856, 952, 130, 22, (40, 20, 28), 90)              # floor shadow
    cv.bezier((816, 566), (800, 690), (798, 800), (806, 892), 26, INK)
    cv.bezier((816, 566), (800, 690), (798, 800), (806, 892), 17, CLK_LO)
    cv.bezier((902, 566), (958, 640), (982, 716), (966, 792), 26, INK)
    cv.bezier((902, 566), (958, 640), (982, 716), (966, 792), 17, CLK_LO)
    # planted shoe on the floor: rounded toe, ankle collar, thick sole
    cv.rot_ellipse(812, 920, 58, 34, -6, INK)
    cv.rot_ellipse(812, 918, 51, 28, -6, (64, 84, 168),
                   grad=((92, 118, 205), (48, 64, 138)))
    cv.ellipse(788, 892, 26, 18, INK)                            # ankle collar
    cv.ellipse(788, 890, 20, 13, (92, 118, 205))
    cv.capsule(758, 944, 866, 938, 13, INK)
    cv.capsule(762, 942, 862, 936, 8, (255, 255, 255))           # sole
    cv.arc(848, 918, 20, 22, -70, 80, 7, (255, 255, 255), 220)   # toe cap
    cv.capsule(800, 902, 828, 906, 7, (255, 255, 255), 210)      # laces
    cv.capsule(802, 916, 832, 920, 7, (255, 255, 255), 210)
    # kicking shoe, toe up
    cv.rot_ellipse(968, 806, 56, 34, -38, INK)
    cv.rot_ellipse(968, 804, 48, 27, -38, (64, 84, 168),
                   grad=((92, 118, 205), (48, 64, 138)))
    cv.capsule(930, 832, 1004, 780, 10, (255, 255, 255))
    # kick motion lines
    for i in range(3):
        cv.arc(922, 768, 66 + i * 26, 58 + i * 22, -18, 58, 7,
               (255, 214, 140), 210)

    # (feather-tickler arm is drawn later, in front of the cat's cheek)

    # arm pulling blanket (lower left arm to stretched corner)
    cv.bezier((768, 520), (830, 610), (892, 656), (930, 688), 26, INK)
    cv.bezier((768, 520), (830, 610), (892, 656), (930, 688), 17, CLK_LO)
    outlined_ellipse(cv, 934, 690, 25, 23, (255, 250, 240), 6)
    for i in range(3):
        cv.capsule(920 + i * 13, 672, 916 + i * 13, 694, 6, INK_SOFT)

    # megaphone arm (upper left) — drawn before body so shoulder tucks in
    cv.bezier((756, 416), (716, 392), (700, 386), (688, 384), 26, INK)
    cv.bezier((756, 416), (716, 392), (700, 386), (688, 384), 17, CLK_LO)

    # bells + hammer (behind top of body, shaking)
    for (bx2, tilt) in ((776, -26), (936, 26)):
        cv.capsule(ccx + (bx2 - ccx) * 0.55, ccy - cr + 16, bx2, 322, 15, INK)
        cv.capsule(ccx + (bx2 - ccx) * 0.55, ccy - cr + 16, bx2, 322, 8, GOLD_LO)
        # dome bell
        cv.rot_ellipse(bx2, 300, 62, 46, tilt, INK)
        cv.rot_ellipse(bx2, 297, 54, 39, tilt, GOLD, grad=((255, 222, 130), GOLD_LO))
        cv.rot_ellipse(bx2 - 16, 282, 22, 12, tilt, (255, 244, 200), 200)
        # bell rim + clapper ball flying out
        cv.capsule(bx2 - 52, 330, bx2 + 52, 330 - tilt, 13, GOLD_LO)
        outlined_ellipse(cv, bx2 + (58 if bx2 > ccx else -58), 348, 15, 15, CLK, 5)
    # hammer between bells, blurred double image
    cv.capsule(ccx, ccy - cr + 6, ccx - 34, 268, 11, INK, 130)
    cv.capsule(ccx, ccy - cr + 6, ccx + 36, 266, 11, INK, 130)
    cv.capsule(ccx, ccy - cr + 6, ccx + 4, 262, 12, INK)
    outlined_ellipse(cv, ccx + 6, 254, 19, 19, CLK, 6)
    outlined_ellipse(cv, ccx - 40, 262, 15, 15, CLK_HI, 5, alpha=150)
    outlined_ellipse(cv, ccx + 44, 260, 15, 15, CLK_HI, 5, alpha=150)

    # clock body
    outlined_ellipse(cv, ccx, ccy, cr, cr, CLK, 9, grad=(CLK_HI, CLK_LO))
    crescent(cv, ccx, ccy, cr - 12, cr - 12, (140, 24, 40), 80)
    cv.ellipse(ccx - 52, ccy - 74, 52, 30, (255, 170, 150), 130)
    # face
    outlined_ellipse(cv, ccx, ccy, cr - 26, cr - 26, (255, 246, 226), 6,
                     grad=((255, 252, 240), (246, 226, 196)))
    # tick marks only (no numerals)
    for i in range(12):
        a = math.radians(i * 30 - 90)
        big = (i % 3 == 0)
        r1 = cr - 44 if big else cr - 38
        r2 = cr - 30
        cv.capsule(ccx + r1 * math.cos(a), ccy + r1 * math.sin(a),
                   ccx + r2 * math.cos(a), ccy + r2 * math.sin(a),
                   9 if big else 6, INK)
    # hands: both pointing up-ish, trembling (7 o'clock-ish panic)
    cv.capsule(ccx, ccy - 6, ccx + 6, ccy - 74, 13, INK)
    cv.capsule(ccx, ccy - 6, ccx - 52, ccy - 44, 11, INK)
    # bulging eyes staring at cat (left)
    for ex in (ccx - 44, ccx + 40):
        outlined_ellipse(cv, ex, ccy - 34, 27, 31, (255, 255, 255), 6)
        cv.ellipse(ex - 11, ccy - 30, 10, 12, INK)
        cv.ellipse(ex - 15, ccy - 38, 4, 5, (255, 255, 255))
        # bloodshot veins
        cv.capsule(ex + 16, ccy - 52, ex + 6, ccy - 40, 3, (232, 110, 110), 200)
        cv.capsule(ex + 20, ccy - 22, ex + 8, ccy - 26, 3, (232, 110, 110), 200)
    # furious brows
    cv.capsule(ccx - 74, ccy - 84, ccx - 22, ccy - 64, 12, INK)
    cv.capsule(ccx + 70, ccy - 84, ccx + 22, ccy - 64, 12, INK)
    # screaming mouth, huge
    outlined_ellipse(cv, ccx - 4, ccy + 48, 46, 40, (120, 28, 40), 7)
    cv.ellipse(ccx - 4, ccy + 66, 30, 18, (232, 110, 120))       # tongue
    cv.polygon([(ccx - 40, ccy + 22), (ccx + 32, ccy + 22),
                (ccx + 26, ccy + 40), (ccx - 34, ccy + 40)],
               (255, 255, 255))                                    # top teeth
    cv.capsule(ccx - 16, ccy + 24, ccx - 16, ccy + 38, 4, (210, 200, 190))
    cv.capsule(ccx + 8, ccy + 24, ccx + 8, ccy + 38, 4, (210, 200, 190))
    # straining cheek lines + nose
    cv.arc(ccx - 78, ccy + 34, 20, 30, -70, 70, 6, (214, 170, 140))
    cv.arc(ccx + 72, ccy + 34, 20, 30, 110, 250, 6, (214, 170, 140))
    outlined_ellipse(cv, ccx - 2, ccy + 2, 11, 9, (255, 190, 150), 4)
    # center pin over hands
    outlined_ellipse(cv, ccx, ccy - 6, 10, 10, GOLD, 4)
    # wind-up key on side, spinning blur
    cv.capsule(ccx + cr - 4, ccy + 30, ccx + cr + 26, ccy + 30, 11, INK)
    cv.arc(ccx + cr + 44, ccy + 8, 20, 24, 0, 360, 9, GOLD_LO, 160)
    cv.arc(ccx + cr + 44, ccy + 54, 20, 24, 0, 360, 9, GOLD_LO, 160)
    cv.arc(ccx + cr + 44, ccy + 8, 20, 24, 0, 360, 9, GOLD)
    # sweat drops flying off
    for (sx, sy, s, tilt) in ((726, 250, 17, -38), (688, 330, 14, -55),
                              (990, 238, 16, 40), (1006, 356, 13, 58),
                              (806, 196, 13, -18), (920, 188, 14, 20),
                              (700, 470, 12, -70)):
        cv.droplet(sx, sy, s, (120, 205, 250), 240, tilt)
    # strain marks at temples
    for (sx, sy) in ((740, 392), (972, 392)):
        for ang in (-40, 0, 40):
            a = math.radians(ang + (180 if sx < ccx else 0))
            cv.capsule(sx + 16 * math.cos(a), sy + 16 * math.sin(a),
                       sx + 34 * math.cos(a), sy + 34 * math.sin(a),
                       7, (255, 120, 110), 235)

    # megaphone cone aimed at cat's covered ear (over arm)
    cv.polygon([(716, 380), (628, 310), (620, 416), (704, 418)], INK)
    cv.polygon([(712, 384), (638, 324), (632, 404), (700, 412)], (255, 176, 44),
               grad=((255, 205, 92), (240, 140, 36)))
    cv.rot_ellipse(632, 364, 17, 53, 6, INK)
    cv.rot_ellipse(632, 364, 11, 46, 6, (176, 84, 36))
    cv.capsule(702, 394, 726, 394, 12, GOLD_LO)                  # handle bar
    outlined_ellipse(cv, 718, 386, 23, 21, (255, 250, 240), 6)   # gripping glove
    for i in range(3):
        cv.capsule(706 + i * 12, 370, 704 + i * 12, 390, 6, INK_SOFT)
    # sound blast arcs from megaphone mouth toward paw/ear (bouncing off)
    for r in (34, 62, 90):
        cv.arc(624, 364, r, r * 0.86, 138, 222, 9, (255, 224, 130), 240)
    # deflected "boing" sparkles where sound hits the paw
    for (sx, sy) in ((512, 318), (548, 282), (486, 366)):
        cv.polygon([(sx, sy - 18), (sx + 5, sy - 5), (sx + 18, sy),
                    (sx + 5, sy + 5), (sx, sy + 18), (sx - 5, sy + 5),
                    (sx - 18, sy), (sx - 5, sy - 5)], (255, 230, 150))

    # feather-tickler arm: slim plume tickling the cat's nose, zero effect
    cv.bezier((776, 548), (748, 596), (726, 614), (704, 618), 24, INK)
    cv.bezier((776, 548), (748, 596), (726, 614), (704, 618), 15, CLK_LO)
    # feather plume along shaft from glove (704,618) to nose tip (614,566)
    for i in range(7):
        t = i / 6
        fx = 696 - 74 * t
        fy = 612 - 42 * t
        fr = 30 - 13 * t
        cv.rot_ellipse(fx, fy - 7, fr, fr * 0.34, -32, (214, 182, 248), 235)
        cv.rot_ellipse(fx, fy + 8, fr * 0.85, fr * 0.29, -32, (196, 156, 240), 235)
    cv.capsule(706, 620, 612, 564, 6, (150, 104, 200))
    for i in range(6):
        t = i / 5
        bx3, by3 = 694 - 72 * t, 612 - 42 * t
        cv.capsule(bx3, by3, bx3 - 14, by3 - 20, 4, (232, 208, 255), 210)
    outlined_ellipse(cv, 708, 620, 24, 22, (255, 250, 240), 6)  # glove
    for i in range(3):
        cv.capsule(696 + i * 12, 604, 694 + i * 12, 624, 6, INK_SOFT)
    # tiny tickle sparkles at nose (cat does not even twitch)
    for (sx, sy) in ((600, 540), (574, 556)):
        cv.polygon([(sx, sy - 13), (sx + 4, sy - 4), (sx + 13, sy),
                    (sx + 4, sy + 4), (sx, sy + 13), (sx - 4, sy + 4),
                    (sx - 13, sy), (sx - 4, sy - 4)], (255, 230, 150))

    # paw clamped over right ear, in front of megaphone: sound blocked
    cv.bezier((688, 648), (756, 556), (762, 448), (728, 368), 72, INK)
    cv.bezier((688, 648), (756, 556), (762, 448), (728, 368), 58, CAT)
    cv.bezier((702, 622), (756, 540), (758, 452), (732, 390), 18, CAT_HI, 160)
    # paw pad pressed flat over the ear
    cv.rot_ellipse(730, 344, 58, 66, 24, INK)
    cv.rot_ellipse(730, 342, 49, 57, 24, CAT, grad=(CAT_HI, CAT_LO))
    cv.ellipse(730, 356, 24, 28, (250, 160, 150))
    for (tx, ty) in ((694, 306), (722, 292), (752, 298), (774, 320)):
        outlined_ellipse(cv, tx, ty, 14, 13, CREAM, 5)
    # pink earplug peeking out beside the paw
    outlined_ellipse(cv, 672, 318, 16, 20, (255, 120, 170), 5)
    cv.capsule(672, 298, 662, 274, 8, (255, 120, 170))
    cv.ellipse(666, 312, 5, 8, (255, 190, 215))

    # ---- evidence of failed attempts (foreground) --------------------
    # spilled coffee cup, bottom left
    cv.ellipse(196, 956, 118, 26, (92, 52, 34), 200)             # puddle
    cv.ellipse(150, 948, 60, 16, (120, 72, 44), 220)
    cv.ellipse(252, 962, 44, 12, (120, 72, 44), 200)
    # cup knocked on its side, rim toward viewer-left, handle up
    cv.arc(178, 884, 26, 24, -110, 60, 10, INK)                  # handle outline
    cv.arc(178, 884, 26, 24, -110, 60, 5, (220, 234, 244))
    cv.rot_ellipse(152, 922, 54, 42, 52, INK)
    cv.rot_ellipse(152, 920, 46, 35, 52, (240, 248, 252),
                   grad=((255, 255, 255), (206, 224, 236)))
    cv.rot_ellipse(120, 894, 32, 23, 52, INK)                    # rim
    cv.rot_ellipse(120, 894, 26, 18, 52, (92, 52, 34))           # coffee inside
    cv.rot_ellipse(112, 888, 10, 6, 52, (150, 96, 60))           # coffee sheen
    cv.capsule(104, 912, 92, 940, 7, (120, 72, 44), 220)         # drip to puddle
    cv.capsule(128, 922, 122, 946, 6, (120, 72, 44), 200)
    cv.droplet(96, 946, 11, (120, 72, 44), 235, -50)
    cv.droplet(292, 940, 9, (120, 72, 44), 235, 55)
    # broken hammer, bottom center-right
    cv.capsule(560, 968, 668, 930, 20, INK)
    cv.capsule(560, 968, 668, 930, 13, (196, 140, 92))
    cv.polygon([(664, 896), (742, 916), (730, 958), (656, 940)], INK)
    cv.polygon([(668, 904), (734, 920), (724, 950), (662, 934)], (150, 162, 182),
               grad=((190, 200, 218), (120, 132, 156)))
    # crack zigzag on hammer head
    cv.polyline([(688, 910), (700, 926), (690, 938), (704, 950)], 5, INK)
    # snapped-off handle piece + splinters
    cv.capsule(486, 946, 540, 962, 17, INK)
    cv.capsule(486, 946, 540, 962, 10, (196, 140, 92))
    for (x1, y1, x2, y2) in ((548, 940, 576, 922), (556, 956, 588, 950),
                             (544, 930, 562, 908)):
        cv.capsule(x1, y1, x2, y2, 6, (222, 180, 130))
    # dent stars where the hammer bounced off the floor
    for (sx, sy) in ((768, 968), (896, 892)):
        cv.polygon([(sx, sy - 14), (sx + 4, sy - 4), (sx + 14, sy),
                    (sx + 4, sy + 4), (sx, sy + 14), (sx - 4, sy + 4),
                    (sx - 14, sy), (sx - 4, sy - 4)], (255, 230, 150))
    # scattered feathers (tickler casualties) + a bent spoon
    for (fx, fy, ang) in ((420, 956, 24), (640, 986, -18), (330, 986, 40)):
        cv.rot_ellipse(fx, fy, 34, 13, ang, (196, 150, 240), 225)
        cv.capsule(fx - 30, fy + 8, fx + 30, fy - 8, 4, (150, 104, 200), 200)
    # rug under bed front
    cv.ellipse(512, 1006, 470, 44, (150, 62, 84), 120)
    cv.arc(512, 1006, 470, 44, 8, 172, 6, (255, 190, 150), 140)

    # ---- vignette ------------------------------------------------------
    for i in range(46):
        a = int(3.2 * (46 - i))
        cv.rect(0, i, 1024, i + 1, (24, 14, 34), a // 3)
        cv.rect(0, 1023 - i, 1024, 1024 - i, (24, 14, 34), a // 3)
        cv.rect(i, 0, i + 1, 1024, (24, 14, 34), a // 3)
        cv.rect(1023 - i, 0, 1024 - i, 1024, (24, 14, 34), a // 3)


def encode_png(cv):
    # box downscale 2x2
    raw = bytearray()
    buf = cv.buf
    for y in range(H):
        raw.append(0)
        r0 = (2 * y) * IW * 3
        r1 = (2 * y + 1) * IW * 3
        for x in range(W):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            raw.append((buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3] + 2) >> 2)
            raw.append((buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1] + buf[i1 + 4] + 2) >> 2)
            raw.append((buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2] + buf[i1 + 5] + 2) >> 2)
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    cv = Canvas()
    draw(cv)
    png = encode_png(cv)
    with open(os.path.join(out_dir, "entry.png"), "wb") as f:
        f.write(png)


if __name__ == "__main__":
    main()
