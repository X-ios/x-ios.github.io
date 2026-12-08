#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Christmas Particle Light Show
=============================

一个 30 秒自动循环的圣诞粒子光效动画，实时渲染，目标 60 FPS。

依赖：
    pip install pygame

运行：
    python christmas_particles.py

作者说明：
    代码分为 CONFIG / 粒子类 / 发射器 / 时间轴 / 绘制光效 / 主循环 六个区块。
"""

import math
import random
import sys

import pygame

# ==========================================================================
# 1. CONFIG —— 全部可调参数集中在此
# ==========================================================================
CONFIG = {
    "WIDTH": 1280,
    "HEIGHT": 720,
    "FPS": 60,
    "CYCLE": 30.0,             # 一轮动画秒数
    "TRAIL_ALPHA": 30,         # 每帧覆盖黑矩形的 alpha（越小拖影越长）
    "BLOOM_DOWNSCALE": 4,      # bloom 降采样倍数
    "BLOOM_GAIN": 0.58,        # bloom 叠加增益
    "MAX_DT": 1.0 / 25.0,      # 单帧最大步长，防止卡顿后物理爆炸
    "CAPTION": "Christmas Particle Light Show  ~  30s loop",
    "SHOW_FPS": True,
}

W = CONFIG["WIDTH"]
H = CONFIG["HEIGHT"]
CX = W * 0.5
CY = H * 0.5
TAU = math.tau

# ---- 圣诞树几何 ----
TREE_CX = CX
TREE_TOP = 112.0
TREE_BASE = 596.0
TREE_HALF = 208.0

# ---- 圣诞老人位置 ----
SANTA_HOME = (238.0, 452.0)
SANTA_SCALE = 0.82

# ==========================================================================
# 2. 调色板 / 尺寸档位 / Sprite 缓存
# ==========================================================================
PAL = {
    "gold":    (255, 196, 92),
    "amber":   (255, 156, 48),
    "cream":   (255, 246, 222),
    "white":   (236, 246, 255),
    "red":     (240, 62, 62),
    "crimson": (198, 30, 44),
    "pink":    (255, 132, 122),
    "green":   (62, 198, 116),
    "pine":    (26, 148, 90),
    "emerald": (110, 234, 160),
    "skin":    (255, 214, 176),
    "ice":     (170, 220, 255),
}

SIZE_STEPS = (1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 17, 20, 24, 28, 34, 40)
BRIGHT_STEPS = (0.12, 0.24, 0.38, 0.54, 0.72, 0.88, 1.00)
_BASE_RADIUS = 32

_glow_base = {}     # (color, bright_idx) -> Surface
_glow_scaled = {}   # (color, size_idx, bright_idx) -> Surface
_core_cache = {}    # (color, size_idx, bright_idx) -> Surface


def qsize(v):
    """把尺寸量化到 SIZE_STEPS 索引。"""
    v = max(1.0, float(v))
    for i, s in enumerate(SIZE_STEPS):
        if v <= s:
            return i
    return len(SIZE_STEPS) - 1


def qbright(a):
    """把 alpha 量化到 BRIGHT_STEPS 索引。"""
    if a >= 0.94:
        return 6
    if a >= 0.80:
        return 5
    if a >= 0.63:
        return 4
    if a >= 0.45:
        return 3
    if a >= 0.30:
        return 2
    if a >= 0.17:
        return 1
    return 0


def _make_base_glow(color, bright):
    """生成一张黑底径向渐变光晕（加色混合用）。"""
    r = _BASE_RADIUS
    d = r * 2 + 1
    surf = pygame.Surface((d, d))
    surf.fill((0, 0, 0))
    cr = color[0] * bright
    cg = color[1] * bright
    cb = color[2] * bright
    steps = 26
    for j in range(steps, 0, -1):
        frac = j / steps
        inten = (1.0 - frac) ** 2.1
        rad = int(r * frac) + 1
        c = (int(cr * inten), int(cg * inten), int(cb * inten))
        pygame.draw.circle(surf, c, (r, r), rad)
    return surf


def get_glow(color, size_idx, bright_idx):
    key = (color, size_idx, bright_idx)
    s = _glow_scaled.get(key)
    if s is not None:
        return s
    bk = (color, bright_idx)
    base = _glow_base.get(bk)
    if base is None:
        base = _make_base_glow(color, BRIGHT_STEPS[bright_idx])
        _glow_base[bk] = base
    d = SIZE_STEPS[size_idx] * 2 + 1
    s = base if d == _BASE_RADIUS * 2 + 1 else pygame.transform.smoothscale(base, (d, d))
    _glow_scaled[key] = s
    return s


def get_core(color, size_idx, bright_idx):
    key = (color, size_idx, bright_idx)
    s = _core_cache.get(key)
    if s is not None:
        return s
    r = max(1, SIZE_STEPS[size_idx] // 2)
    d = r * 2 + 1
    surf = pygame.Surface((d, d))
    surf.fill((0, 0, 0))
    b = BRIGHT_STEPS[bright_idx]
    c = (min(255, int(color[0] * b)),
         min(255, int(color[1] * b)),
         min(255, int(color[2] * b)))
    pygame.draw.circle(surf, c, (r, r), r)
    _core_cache[key] = surf
    return s if s else surf


# ==========================================================================
# 3. 粒子类
# ==========================================================================
class Particle:
    """单个发光粒子：位置 / 速度 / 阻力 / 生命 / 尺寸 / 颜色 / 透明度。"""

    __slots__ = (
        "x", "y", "vx", "vy", "drag", "life", "max_life",
        "size", "color", "glow_idx", "core_idx", "alpha", "fade_pow",
        "target", "seek", "damp", "seek_delay",
        "turb", "tfreq", "tphase", "swirl",
        "alive", "extra",
    )

    def __init__(self, x, y, vx=0.0, vy=0.0, life=3.0, size=2.0,
                 color=(255, 255, 255), drag=0.4, seek=0.0, damp=0.0,
                 seek_delay=0.0, target=None, turb=0.0, tfreq=1.5,
                 swirl=0.0, fade_pow=0.45, glow_mul=3.2):
        self.x = float(x)
        self.y = float(y)
        self.vx = float(vx)
        self.vy = float(vy)
        self.drag = float(drag)
        self.life = float(life)
        self.max_life = float(life)
        self.size = float(size)
        self.color = color
        self.glow_idx = qsize(size * glow_mul)
        self.core_idx = qsize(max(1.0, size * 0.9))
        self.alpha = 0.0
        self.fade_pow = float(fade_pow)
        self.target = target
        self.seek = float(seek)
        self.damp = float(damp)
        self.seek_delay = float(seek_delay)
        self.turb = float(turb)
        self.tfreq = float(tfreq)
        self.tphase = random.uniform(0.0, TAU)
        self.swirl = float(swirl)
        self.alive = True
        self.extra = None

    def update(self, dt, t):
        if not self.alive:
            return

        self.life -= dt
        if self.life <= 0.0:
            self.alive = False
            return

        # ---- 近似湍流：两个不同频率的正弦叠加，避免直线运动 ----
        if self.turb > 0.0:
            self.vx += math.sin(t * self.tfreq + self.tphase) * self.turb * dt
            self.vy += math.cos(t * self.tfreq * 1.61 + self.tphase * 2.3) * self.turb * dt

        # ---- 旋涡力 ----
        if self.swirl:
            dx = self.x - CX
            dy = self.y - CY
            self.vx += -dy * self.swirl * dt
            self.vy += dx * self.swirl * dt

        # ---- 目标弹簧（临界阻尼）----
        if self.target is not None and self.seek > 0.0 and t >= self.seek_delay:
            ax = (self.target[0] - self.x) * self.seek - self.vx * self.damp
            ay = (self.target[1] - self.y) * self.seek - self.vy * self.damp
            self.vx += ax * dt
            self.vy += ay * dt

        # ---- 阻力 + 半隐式欧拉积分 ----
        f = self.drag ** dt
        self.vx *= f
        self.vy *= f
        self.x += self.vx * dt
        self.y += self.vy * dt

        # ---- 透明度：按生命值做 sin 淡入淡出 ----
        p = 1.0 - self.life / self.max_life
        a = math.sin(math.pi * p)
        if a < 0.0:
            a = 0.0
        self.alpha = a ** self.fade_pow


# ==========================================================================
# 4. 发射器（形状生成 + 各类粒子工厂）
# ==========================================================================
def _tree_color():
    r = random.random()
    if r < 0.30:
        return PAL["green"]
    if r < 0.58:
        return PAL["pine"]
    if r < 0.70:
        return PAL["emerald"]
    if r < 0.88:
        return PAL["gold"]
    if r < 0.96:
        return PAL["cream"]
    return PAL["red"]


def _santa_shape():
    """返回圣诞老人局部坐标点 (lx, ly, color_key, tag)。ly 向上为正。"""
    pts = []

    def blob(cx, cy, rx, ry, n, col, tag="body"):
        for _ in range(n):
            a = random.uniform(0.0, TAU)
            r = math.sqrt(random.random())
            pts.append((cx + math.cos(a) * rx * r,
                        cy + math.sin(a) * ry * r, col, tag))

    def line(x0, y0, x1, y1, n, col, tag="body", j=1.5):
        for i in range(n):
            f = i / max(1, n - 1)
            pts.append((x0 + (x1 - x0) * f + random.uniform(-j, j),
                        y0 + (y1 - y0) * f + random.uniform(-j, j), col, tag))

    # 红袍
    blob(0.0, -14.0, 52.0, 62.0, 120, "red")
    blob(0.0, -66.0, 46.0, 16.0, 24, "crimson")
    # 腰带 + 扣
    line(-50.0, -26.0, 50.0, -26.0, 28, "crimson", "body", 2.5)
    blob(0.0, -26.0, 9.0, 9.0, 10, "gold")
    # 脸
    blob(0.0, 60.0, 25.0, 25.0, 56, "skin")
    # 白胡子
    blob(0.0, 40.0, 30.0, 24.0, 66, "cream")
    blob(0.0, 20.0, 20.0, 12.0, 20, "cream")
    # 帽子
    line(-26.0, 78.0, 26.0, 78.0, 20, "red", "hat", 1.0)
    line(-26.0, 78.0, 10.0, 116.0, 22, "red", "hat", 1.0)
    line(26.0, 78.0, 10.0, 116.0, 22, "red", "hat", 1.0)
    blob(0.0, 79.0, 32.0, 8.0, 24, "cream")
    blob(10.0, 120.0, 10.0, 10.0, 14, "cream")
    # 挥手的手臂（绕肩旋转）
    line(-42.0, 14.0, -72.0, 40.0, 16, "red", "arm", 2.0)
    line(-72.0, 40.0, -96.0, 62.0, 14, "red", "arm", 2.0)
    blob(-100.0, 66.0, 9.0, 9.0, 10, "cream", "arm")
    # 另一只手
    line(42.0, 14.0, 66.0, -26.0, 16, "red", "body", 2.0)
    blob(70.0, -32.0, 9.0, 9.0, 10, "cream")
    # 靴子
    blob(-24.0, -82.0, 16.0, 10.0, 12, "crimson")
    blob(24.0, -82.0, 16.0, 10.0, 12, "crimson")

    return pts


def _deer_shape():
    """返回驯鹿局部坐标点 (lx, ly, color_key, tag)。"""
    pts = []

    def blob(cx, cy, rx, ry, n, col, tag="body"):
        for _ in range(n):
            a = random.uniform(0.0, TAU)
            r = math.sqrt(random.random())
            pts.append((cx + math.cos(a) * rx * r,
                        cy + math.sin(a) * ry * r, col, tag))

    def line(x0, y0, x1, y1, n, col, tag="body", j=1.2):
        for i in range(n):
            f = i / max(1, n - 1)
            pts.append((x0 + (x1 - x0) * f + random.uniform(-j, j),
                        y0 + (y1 - y0) * f + random.uniform(-j, j), col, tag))

    blob(0.0, 0.0, 40.0, 18.0, 50, "gold")
    line(28.0, 10.0, 46.0, 34.0, 10, "gold")
    blob(52.0, 38.0, 14.0, 10.0, 14, "gold")
    blob(64.0, 34.0, 7.0, 5.0, 8, "amber")
    # 鹿角
    line(50.0, 46.0, 44.0, 66.0, 8, "cream", "antler")
    line(44.0, 56.0, 34.0, 62.0, 5, "cream", "antler")
    line(50.0, 46.0, 58.0, 68.0, 8, "cream", "antler")
    line(58.0, 58.0, 68.0, 62.0, 5, "cream", "antler")
    # 尾巴
    blob(-42.0, 8.0, 8.0, 8.0, 8, "cream")
    # 四条腿（带摆动标签）
    for sx in (-24.0, -12.0, 14.0, 26.0):
        line(sx, -12.0, sx, -38.0, 7, "gold", "leg", 1.5)

    return pts


def _gift_points(w, h, body, rib):
    """礼物盒：外框描边 + 十字缎带 + 蝴蝶结。"""
    pts = []
    hw, hh = w * 0.5, h * 0.5

    per = 2.0 * (w + h)
    n = max(16, int(per / 9.0))
    for i in range(n):
        d = (i / n) * per
        if d < w:
            x, y = -hw + d, -hh
        elif d < w + h:
            x, y = hw, -hh + (d - w)
        elif d < 2 * w + h:
            x, y = hw - (d - w - h), hh
        else:
            x, y = -hw, hh - (d - 2 * w - h)
        pts.append((x, y, body))

    nv = max(3, int(h / 9.0))
    for i in range(nv):
        y = -hh + (i + 0.5) / nv * h
        pts.append((random.uniform(-2.0, 2.0), y, rib))

    nh = max(3, int(w / 9.0))
    for i in range(nh):
        x = -hw + (i + 0.5) / nh * w
        pts.append((x, random.uniform(-2.0, 2.0), rib))

    for _ in range(12):
        a = random.uniform(0.0, TAU)
        r = math.sqrt(random.random())
        pts.append((math.cos(a) * 14.0 * r, hh + math.sin(a) * 10.0 * r, rib))

    return pts


# ==========================================================================
# 5. 时间轴（Director）
# ==========================================================================
class Director:
    """管理 30 秒一轮的时间轴、各阶段发射与粒子列表。"""

    def __init__(self):
        self.reset()

    # ------------------------------------------------------------------
    def reset(self):
        self.t = 0.0
        self.particles = []
        self.tree = []
        self.santa = []
        self.deer = []
        self.gifts = []
        self.star = []
        self.spawn_queue = []
        self.done = set()
        self.whirl_acc = 0.0
        self.snow_acc = 0.0
        self.deer_acc = 0.0
        self.star_angle = 0.0
        self.collapsing = False
        self.global_fade = 1.0

        self._spawn_tree_burst()

    # ------------------------------------------------------------------
    # 阶段 1：0–4s 光点爆开成锥形，再回收成树形
    # 阶段 2：4–12s 自下而上长出圣诞树
    # ------------------------------------------------------------------
    def _spawn_tree_burst(self):
        # ---- 第一波：从中心炸开，然后收束成锥形 ----
        for _ in range(880):
            u = random.random() ** 0.70
            y = TREE_BASE - u * (TREE_BASE - TREE_TOP)
            rad = TREE_HALF * (1.0 - u) * math.sqrt(random.random())
            ang = random.uniform(0.0, TAU)
            tx = TREE_CX + math.cos(ang) * rad
            ty = y + random.uniform(-7.0, 7.0)

            a0 = random.uniform(0.0, TAU)
            sp = random.uniform(150.0, 580.0)

            p = Particle(
                x=TREE_CX + random.uniform(-24.0, 24.0),
                y=CY + random.uniform(-24.0, 24.0),
                vx=math.cos(a0) * sp,
                vy=math.sin(a0) * sp,
                life=34.0,
                size=random.uniform(1.1, 2.6),
                color=_tree_color(),
                drag=0.05,
                seek=95.0,
                damp=17.0,
                seek_delay=random.uniform(0.25, 1.70),
                target=(tx, ty),
                turb=38.0,
                tfreq=random.uniform(0.7, 2.0),
                fade_pow=0.22,
                glow_mul=3.4,
            )
            self.tree.append(p)

        # ---- 第二波：自下而上生长（延迟出生）----
        for _ in range(1120):
            u = random.random()
            y = TREE_BASE - u * (TREE_BASE - TREE_TOP)
            rad = TREE_HALF * (1.0 - u) * math.sqrt(random.random())
            ang = random.uniform(0.0, TAU)
            tx = TREE_CX + math.cos(ang) * rad
            ty = y + random.uniform(-6.0, 6.0)

            appear = 3.4 + u * 7.6

            p = Particle(
                x=tx + random.uniform(-14.0, 14.0),
                y=ty + random.uniform(18.0, 44.0),
                vx=random.uniform(-22.0, 22.0),
                vy=random.uniform(-70.0, -20.0),
                life=32.0,
                size=random.uniform(1.0, 2.4),
                color=_tree_color(),
                drag=0.08,
                seek=70.0,
                damp=15.0,
                target=(tx, ty),
                turb=22.0,
                tfreq=random.uniform(1.0, 2.6),
                fade_pow=0.22,
                glow_mul=3.4,
            )
            self.spawn_queue.append((appear, p))

        self.particles.extend(self.tree)

    # ------------------------------------------------------------------
    # 阶段 2：树顶旋转星光
    # ------------------------------------------------------------------
    def _spawn_star(self):
        sx, sy = TREE_CX, TREE_TOP - 14.0
        for _ in range(12):
            a = random.uniform(0.0, TAU)
            r = random.uniform(0.0, 10.0)
            p = Particle(
                x=sx, y=sy, life=30.0,
                size=random.uniform(2.0, 3.4),
                color=PAL["cream"] if random.random() < 0.5 else PAL["gold"],
                drag=0.9, seek=60.0, damp=14.0,
                target=(sx + math.cos(a) * r, sy + math.sin(a) * r),
                turb=6.0, tfreq=2.0, fade_pow=0.20, glow_mul=4.0,
            )
            p.extra = (a, r)
            self.star.append(p)

        for i in range(10):
            base_a = i / 10.0 * TAU
            for j in range(1, 9):
                d = j * 9.0
                p = Particle(
                    x=sx, y=sy, life=30.0,
                    size=max(0.9, 2.6 - j * 0.22),
                    color=PAL["gold"] if j < 6 else PAL["cream"],
                    drag=0.9, seek=55.0, damp=13.0,
                    target=(sx + math.cos(base_a) * d, sy + math.sin(base_a) * d),
                    turb=4.0, tfreq=2.0, fade_pow=0.20, glow_mul=3.0,
                )
                p.extra = (base_a, d)
                self.star.append(p)

        self.particles.extend(self.star)

    def _update_star(self, dt):
        if not self.star:
            return
        self.star_angle += dt * 0.35
        sx, sy = TREE_CX, TREE_TOP - 14.0
        for p in self.star:
            a, d = p.extra
            aa = a + self.star_angle
            p.target = (sx + math.cos(aa) * d, sy + math.sin(aa) * d)

    # ------------------------------------------------------------------
    # 阶段 2：暖白粒子旋涡上升
    # ------------------------------------------------------------------
    def _update_whirl(self, dt):
        if 3.0 < self.t < 12.5:
            self.whirl_acc += dt
            while self.whirl_acc > 0.022:
                self.whirl_acc -= 0.022
                self._emit_whirl()

    def _emit_whirl(self):
        ang = random.uniform(0.0, TAU)
        rad = random.uniform(130.0, 250.0)
        p = Particle(
            x=TREE_CX + math.cos(ang) * rad,
            y=TREE_BASE + random.uniform(-40.0, 20.0),
            vx=-math.sin(ang) * random.uniform(70.0, 130.0),
            vy=-random.uniform(70.0, 150.0),
            life=random.uniform(3.0, 6.5),
            size=random.uniform(0.9, 2.0),
            color=PAL["cream"] if random.random() < 0.65 else PAL["gold"],
            drag=0.55,
            turb=70.0,
            tfreq=random.uniform(1.4, 3.2),
            swirl=random.uniform(0.6, 1.4),
            fade_pow=0.35,
            glow_mul=3.0,
        )
        self.particles.append(p)

    # ------------------------------------------------------------------
    # 阶段 3：圣诞老人
    # ------------------------------------------------------------------
    def _spawn_santa(self):
        sx, sy = SANTA_HOME
        for (lx, ly, col, tag) in _santa_shape():
            p = Particle(
                x=sx + lx * SANTA_SCALE - 680.0,
                y=sy - ly * SANTA_SCALE - 240.0,
                vx=260.0,
                vy=150.0,
                life=12.0,
                size=random.uniform(1.4, 2.8),
                color=PAL[col],
                drag=0.5,
                seek=110.0,
                damp=17.0,
                target=(sx + lx * SANTA_SCALE, sy - ly * SANTA_SCALE),
                turb=10.0,
                tfreq=random.uniform(1.5, 3.0),
                fade_pow=0.30,
                glow_mul=3.2,
            )
            p.extra = (lx, ly, tag)
            self.santa.append(p)
        self.particles.extend(self.santa)

    def _update_santa(self, dt):
        if not self.santa:
            return
        sx, sy = SANTA_HOME
        wave = math.sin(self.t * 4.5) * 0.38
        ca = math.cos(wave)
        sa = math.sin(wave)
        for p in self.santa:
            lx, ly, tag = p.extra
            if tag == "arm":
                shx, shy = -42.0, 14.0
                dx = lx - shx
                dy = ly - shy
                rx = dx * ca - dy * sa
                ry = dx * sa + dy * ca
                p.target = (sx + (shx + rx) * SANTA_SCALE,
                            sy - (shy + ry) * SANTA_SCALE)
            else:
                p.target = (sx + lx * SANTA_SCALE, sy - ly * SANTA_SCALE)

    # ------------------------------------------------------------------
    # 阶段 3：金色驯鹿
    # ------------------------------------------------------------------
    def _spawn_deer(self):
        for k in range(2):
            for (lx, ly, col, tag) in _deer_shape():
                p = Particle(
                    x=1200.0 + k * 120.0,
                    y=470.0,
                    life=9.5,
                    size=random.uniform(1.2, 2.4),
                    color=PAL[col],
                    drag=0.5,
                    seek=130.0,
                    damp=18.0,
                    target=(1200.0, 470.0),
                    turb=8.0,
                    tfreq=random.uniform(1.5, 3.0),
                    fade_pow=0.30,
                    glow_mul=3.0,
                )
                p.extra = (lx, ly, tag, k)
                self.deer.append(p)
        self.particles.extend(self.deer)

    def _update_deer(self, dt):
        if not self.deer:
            return

        self.deer_acc += dt
        emit = self.deer_acc > 0.06
        if emit:
            self.deer_acc = 0.0

        for p in self.deer:
            lx, ly, tag, k = p.extra
            phase = k * 2.3
            base_x = 800.0 + k * 132.0 + (self.t - 12.6) * 32.0
            hop = abs(math.sin(self.t * 4.2 + phase)) * 48.0
            base_y = 470.0 - hop + k * 30.0

            if tag == "leg":
                sw = math.sin(self.t * 11.0 + phase + (0.0 if lx < 0.0 else 2.0)) * 9.0
                p.target = (base_x + lx + sw, base_y - ly)
            else:
                p.target = (base_x + lx, base_y - ly)

            if emit and tag == "antler" and random.random() < 0.25:
                tx, ty = p.target
                self.particles.append(Particle(
                    x=tx, y=ty,
                    vx=random.uniform(-25.0, 25.0),
                    vy=random.uniform(-15.0, 25.0),
                    life=random.uniform(0.6, 1.4),
                    size=random.uniform(0.8, 1.6),
                    color=PAL["cream"],
                    drag=0.3, turb=25.0, tfreq=3.0,
                    fade_pow=0.5, glow_mul=3.0,
                ))

    # ------------------------------------------------------------------
    # 阶段 4：礼物盒
    # ------------------------------------------------------------------
    def _spawn_gifts(self):
        layout = [
            (-172.0, 616.0, 86.0, 74.0, "red", "gold"),
            (-64.0, 640.0, 100.0, 86.0, "green", "gold"),
            (48.0, 622.0, 78.0, 70.0, "crimson", "cream"),
            (150.0, 636.0, 92.0, 78.0, "red", "gold"),
            (-266.0, 646.0, 70.0, 62.0, "green", "red"),
            (256.0, 650.0, 74.0, 66.0, "gold", "red"),
        ]
        for (dx, cy, w, h, body, rib) in layout:
            cx = TREE_CX + dx
            for (lx, ly, col) in _gift_points(w, h, body, rib):
                p = Particle(
                    x=cx + lx,
                    y=cy + ly,
                    life=9.0,
                    size=random.uniform(1.2, 2.2),
                    color=PAL[col],
                    drag=0.6,
                    seek=140.0,
                    damp=20.0,
                    target=(cx + lx, cy + ly),
                    fade_pow=0.30,
                    glow_mul=3.0,
                )
                p.extra = (cx, cy, lx, ly, random.uniform(0.0, TAU))
                self.gifts.append(p)
        self.particles.extend(self.gifts)

    def _update_gifts(self, dt):
        if not self.gifts:
            return
        for p in self.gifts:
            cx, cy, lx, ly, ph = p.extra
            s = 1.0 + 0.06 * math.sin(self.t * 2.2 + ph)
            p.target = (cx + lx * s, cy + ly * s)

    # ------------------------------------------------------------------
    # 阶段 5：收束 / 爆闪 / 雪花
    # ------------------------------------------------------------------
    def _start_collapse(self):
        self.collapsing = True
        self.spawn_queue.clear()
        cx, cy = CX, CY - 30.0
        for p in self.particles:
            p.target = (cx + random.uniform(-14.0, 14.0),
                        cy + random.uniform(-14.0, 14.0))
            p.seek = max(p.seek, 42.0)
            p.damp = max(p.damp, 10.0)
            p.seek_delay = 0.0
            p.turb *= 0.4

    def _flash(self):
        for _ in range(420):
            a = random.uniform(0.0, TAU)
            sp = random.uniform(200.0, 900.0)
            self.particles.append(Particle(
                x=CX, y=CY - 30.0,
                vx=math.cos(a) * sp,
                vy=math.sin(a) * sp,
                life=random.uniform(0.5, 1.6),
                size=random.uniform(1.5, 3.6),
                color=PAL["white"] if random.random() < 0.6 else PAL["gold"],
                drag=0.08, turb=30.0, tfreq=3.0,
                fade_pow=0.50, glow_mul=3.6,
            ))

    def _emit_snow(self):
        self.particles.append(Particle(
            x=random.uniform(-40.0, W + 40.0),
            y=-30.0,
            vx=random.uniform(-18.0, 18.0),
            vy=random.uniform(45.0, 105.0),
            life=random.uniform(2.0, 3.2),
            size=random.uniform(1.0, 2.2),
            color=PAL["white"] if random.random() < 0.7 else PAL["ice"],
            drag=0.95,
            turb=random.uniform(20.0, 46.0),
            tfreq=random.uniform(1.5, 3.5),
            fade_pow=0.50,
            glow_mul=2.6,
        ))

    # ------------------------------------------------------------------
    # 每帧推进
    # ------------------------------------------------------------------
    def tick(self, dt):
        self.t += dt
        if self.t >= CONFIG["CYCLE"]:
            self.reset()
            return

        t = self.t

        # ---- 关键时间点触发 ----
        if t >= 4.0 and "star" not in self.done:
            self.done.add("star")
            self._spawn_star()

        if t >= 12.0 and "santa" not in self.done:
            self.done.add("santa")
            self._spawn_santa()

        if t >= 12.6 and "deer" not in self.done:
            self.done.add("deer")
            self._spawn_deer()

        if t >= 20.0 and "gifts" not in self.done:
            self.done.add("gifts")
            self._spawn_gifts()

        if t >= 27.0 and "collapse" not in self.done:
            self.done.add("collapse")
            self._start_collapse()

        if t >= 28.6 and "flash" not in self.done:
            self.done.add("flash")
            self._flash()

        # ---- 延迟出生的树粒子 ----
        if self.spawn_queue:
            remain = []
            for (at, p) in self.spawn_queue:
                if t >= at:
                    self.tree.append(p)
                    self.particles.append(p)
                else:
                    remain.append((at, p))
            self.spawn_queue = remain

        # ---- 各阶段动态目标 ----
        if not self.collapsing:
            self._update_whirl(dt)
            if self.star:
                self._update_star(dt)
            if self.santa:
                self._update_santa(dt)
            if self.deer:
                self._update_deer(dt)
            if self.gifts:
                self._update_gifts(dt)

        # ---- 雪花 ----
        if 27.4 < t < 29.6:
            self.snow_acc += dt
            while self.snow_acc > 0.03:
                self.snow_acc -= 0.03
                self._emit_snow()

        # ---- 物理积分 ----
        for p in self.particles:
            p.update(dt, t)

        # ---- 剔除死亡粒子 ----
        self.particles = [p for p in self.particles if p.alive]
        if self.tree:
            self.tree = [p for p in self.tree if p.alive]
        if self.santa:
            self.santa = [p for p in self.santa if p.alive]
        if self.deer:
            self.deer = [p for p in self.deer if p.alive]
        if self.gifts:
            self.gifts = [p for p in self.gifts if p.alive]
        if self.star:
            self.star = [p for p in self.star if p.alive]

        # ---- 末段全局渐隐 ----
        if t > 29.0:
            self.global_fade = max(0.0, (CONFIG["CYCLE"] - t) / 1.0)
        else:
            self.global_fade = 1.0


# ==========================================================================
# 6. 绘制光效
# ==========================================================================
def draw_particles(scene, parts, fade_mul):
    """大光晕 + 小亮核 两层，全部 BLEND_ADD 叠加。"""
    blits = []
    for p in parts:
        a = p.alpha * fade_mul
        if a < 0.03:
            continue
        bi = qbright(a)

        gs = get_glow(p.color, p.glow_idx, bi)
        gw = gs.get_width() >> 1
        blits.append((gs, (int(p.x) - gw, int(p.y) - gw), None, pygame.BLEND_ADD))

        cs = get_core(p.color, p.core_idx, bi)
        cw = cs.get_width() >> 1
        blits.append((cs, (int(p.x) - cw, int(p.y) - cw), None, pygame.BLEND_ADD))

    if not blits:
        return
    try:
        scene.blits(blits, doreturn=False)
    except TypeError:
        for item in blits:
            scene.blit(item[0], item[1], None, item[3])


# ==========================================================================
# 7. 主循环
# ==========================================================================
def main():
    pygame.init()
    pygame.display.set_caption(CONFIG["CAPTION"])
    screen = pygame.display.set_mode((W, H))
    clock = pygame.time.Clock()

    font = None
    if CONFIG["SHOW_FPS"]:
        try:
            font = pygame.font.Font(None, 22)
        except Exception:
            font = None

    # ---- 拖影用：低 alpha 黑色矩形 ----
    scene = pygame.Surface((W, H))
    scene.fill((0, 0, 0))
    fade = pygame.Surface((W, H), pygame.SRCALPHA)
    fade.fill((0, 0, 0, CONFIG["TRAIL_ALPHA"]))

    bw = max(1, W // CONFIG["BLOOM_DOWNSCALE"])
    bh = max(1, H // CONFIG["BLOOM_DOWNSCALE"])
    gain = int(255 * CONFIG["BLOOM_GAIN"])

    director = Director()

    running = True
    while running:
        dt = clock.tick(CONFIG["FPS"]) / 1000.0
        if dt > CONFIG["MAX_DT"]:
            dt = CONFIG["MAX_DT"]

        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                running = False

        # ---- 时间轴推进 ----
        director.tick(dt)

        # ---- 拖影：用低 alpha 黑矩形覆盖全屏 ----
        scene.blit(fade, (0, 0))

        # ---- 粒子（光晕 + 亮核，BLEND_ADD）----
        draw_particles(scene, director.particles, director.global_fade)

        # ---- bloom：降采样 → 放大 → 叠加 ----
        small = pygame.transform.smoothscale(scene, (bw, bh))
        small.fill((gain, gain, gain), special_flags=pygame.BLEND_RGB_MULT)
        bloom = pygame.transform.smoothscale(small, (W, H))
        scene.blit(bloom, (0, 0), special_flags=pygame.BLEND_ADD)

        screen.blit(scene, (0, 0))

        if font is not None:
            txt = font.render("FPS %d" % clock.get_fps(), True, (90, 120, 100))
            screen.blit(txt, (12, 10))

        pygame.display.flip()

    pygame.quit()
    sys.exit(0)


if __name__ == "__main__":
    main()
