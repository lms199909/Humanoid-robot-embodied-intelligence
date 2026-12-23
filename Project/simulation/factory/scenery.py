"""Visual-only workshop dressing for the factory scene (pure python; no Isaac imports).

Everything here is decoration: it is spawned without collision under /World/factory_props, so it does
not change physics, the terrain mesh or the height scanner. `prims(layout)` returns primitive
descriptions; factory_view.py spawns them in Isaac, factory_preview.py draws their footprints, and
`check_clearance` verifies that no solid-looking prop is placed on a robot route.
"""
from __future__ import annotations

import math

import numpy as np

from .layout import FactoryLayout

# palette
CONCRETE = (0.50, 0.51, 0.53)
EPOXY = (0.33, 0.47, 0.38)
SAFETY_YELLOW = (0.95, 0.75, 0.08)
BLACK = (0.06, 0.06, 0.06)
STEEL = (0.45, 0.47, 0.50)
DARK_STEEL = (0.22, 0.24, 0.27)
STEEL_BLUE = (0.18, 0.30, 0.46)
PLATFORM_TOP = (0.30, 0.37, 0.46)
PLATFORM_SIDE = (0.20, 0.24, 0.30)
RAMP = (0.16, 0.42, 0.68)
RACK_ORANGE = (0.90, 0.42, 0.08)
WALL = (0.80, 0.81, 0.83)
WALL_BAND = (0.24, 0.31, 0.40)
WINDOW = (0.70, 0.82, 0.93)
CARDBOARD = (0.72, 0.55, 0.35)
WOOD = (0.55, 0.40, 0.24)
BIN_BLUE = (0.10, 0.35, 0.75)
MACHINE = (0.85, 0.86, 0.84)
RED = (0.80, 0.08, 0.06)
GREEN = (0.10, 0.75, 0.25)

ROUTE_CLEARANCE = 0.35   # min distance (m) between a solid prop footprint and any robot route


def _quat(yaw: float = 0.0, pitch: float = 0.0) -> tuple[float, float, float, float]:
    """(w, x, y, z) for R = Rz(yaw) * Ry(pitch)."""
    cy, sy, cp, sp = math.cos(yaw / 2), math.sin(yaw / 2), math.cos(pitch / 2), math.sin(pitch / 2)
    return (cy * cp, -sy * sp, cy * sp, sy * cp)


class _Builder:
    def __init__(self):
        self.items: list[dict] = []

    def box(self, name, center, size, rgb, yaw=0.0, pitch=0.0, solid=False, rough=0.6, metal=0.0):
        self.items.append(dict(kind="box", name=name, center=tuple(map(float, center)), size=tuple(map(float, size)),
                               rgb=rgb, quat=_quat(yaw, pitch), yaw=yaw, solid=solid, rough=rough, metal=metal))

    def cyl(self, name, center, radius, height, rgb, solid=False, rough=0.5, metal=0.0):
        self.items.append(dict(kind="cyl", name=name, center=tuple(map(float, center)), radius=float(radius),
                               height=float(height), rgb=rgb, solid=solid, rough=rough, metal=metal,
                               size=(2 * radius, 2 * radius, height), yaw=0.0, quat=_quat()))

    def bar(self, name, p0, p1, width, height, rgb, solid=False, metal=0.0):
        """Box spanning the 3D segment p0 -> p1 (cross-section width x height)."""
        p0, p1 = np.array(p0, float), np.array(p1, float)
        d = p1 - p0
        horiz = math.hypot(d[0], d[1])
        self.box(name, (p0 + p1) / 2, (float(np.linalg.norm(d)), width, height), rgb,
                 yaw=math.atan2(d[1], d[0]), pitch=-math.atan2(d[2], horiz), solid=solid, metal=metal)

    def railing(self, name, p0, p1, z0, rgb=SAFETY_YELLOW, height=1.0, spacing=1.2):
        (x0, y0), (x1, y1) = p0, p1
        length = math.hypot(x1 - x0, y1 - y0)
        n = max(1, round(length / spacing))
        for k in range(n + 1):
            t = k / n
            self.cyl(f"{name}_post{k}", (x0 + t * (x1 - x0), y0 + t * (y1 - y0), z0 + height / 2), 0.025, height,
                     rgb, solid=True, metal=0.3)
        for lvl, z in (("top", z0 + height), ("mid", z0 + height / 2)):
            self.bar(f"{name}_{lvl}", (x0, y0, z), (x1, y1, z), 0.04, 0.04, rgb, solid=True, metal=0.3)


WALK_EDGES = [("start", "shelf"), ("start", "workbench"), ("shelf", "workbench"), ("start", "stairs_bottom"),
              ("workbench", "parts_bin"), ("workbench", "assembly_station"), ("parts_bin", "assembly_station"),
              ("start", "ramp_bottom")]
ROUTE_EDGES = WALK_EDGES + [("ramp_bottom", "platform"), ("stairs_bottom", "platform")]


def prims(layout: FactoryLayout) -> list[dict]:
    L, b = layout, _Builder()
    S, H, h, w = L.size, L.height, L.step_height, L.step_width
    sx0, px0, px1 = L.stairs_x0, L.platform_x0, L.platform_x1
    (sy0, sy1), (ry0, ry1), (py0, py1) = L.stairs_y, L.ramp_y, L.platform_y
    rx0 = L.ramp_x0

    # ---------- building shell: two walls (north, east) with columns and roof beams ----------
    b.box("wall_n", (S / 2, S + 0.15, 2.5), (S + 0.6, 0.3, 5.0), WALL, solid=True)
    b.box("wall_n_band", (S / 2, S - 0.01, 0.6), (S + 0.6, 0.02, 1.2), WALL_BAND)
    b.box("wall_n_win", (S / 2, S - 0.01, 3.6), (S - 2.0, 0.02, 1.0), WINDOW, rough=0.1)
    b.box("wall_e", (S + 0.15, S / 2, 2.5), (0.3, S + 0.6, 5.0), WALL, solid=True)
    b.box("wall_e_band", (S - 0.01, S / 2, 0.6), (0.02, S + 0.6, 1.2), WALL_BAND)
    b.box("wall_e_win", (S - 0.01, S / 2, 3.6), (0.02, S - 2.0, 1.0), WINDOW, rough=0.1)
    for k, x in enumerate((0.2, 4.0, 8.0, 12.0, S - 0.2)):
        b.box(f"col_n{k}", (x, S - 0.2, 2.7), (0.35, 0.35, 5.4), STEEL_BLUE, solid=True, metal=0.4)
    for k, y in enumerate((0.2, 4.0, 8.0, 12.0)):
        b.box(f"col_e{k}", (S - 0.2, y, 2.7), (0.35, 0.35, 5.4), STEEL_BLUE, solid=True, metal=0.4)
    b.box("beam_n", (S / 2, S - 0.2, 5.3), (S, 0.3, 0.35), STEEL_BLUE, metal=0.4)
    b.box("beam_e", (S - 0.2, S / 2, 5.3), (0.3, S, 0.35), STEEL_BLUE, metal=0.4)
    b.cyl("extinguisher_0", (0.6, S - 0.5, 0.3), 0.1, 0.6, RED, solid=True)
    b.cyl("extinguisher_1", (S - 0.5, 7.0, 0.3), 0.1, 0.6, RED, solid=True)

    # ---------- floor markings: epoxy walkways, station pads, hazard stripes ----------
    for k, (a, c) in enumerate(WALK_EDGES):
        (x0, y0), (x1, y1) = L.node_xy(a), L.node_xy(c)
        b.bar(f"walkway_{a}_{c}", (x0, y0, 0.001 + 0.001 * k), (x1, y1, 0.001 + 0.001 * k), 1.2, 0.002, EPOXY)
    for name, (x, y, z) in L.nodes.items():
        b.box(f"pad_{name}", (x, y, z + 0.012), (1.2, 1.2, 0.002), (0.42, 0.44, 0.46) if z == 0 else PLATFORM_TOP)
        for j, (dx, dy, sxl, syl) in enumerate(((0, 0.6, 1.2, 0.06), (0, -0.6, 1.2, 0.06),
                                                (0.6, 0, 0.06, 1.2), (-0.6, 0, 0.06, 1.2))):
            b.box(f"pad_{name}_edge{j}", (x + dx, y + dy, z + 0.014), (sxl, syl, 0.002), SAFETY_YELLOW)
        b.cyl(f"node_{name}", (x, y, z + 0.016), 0.3, 0.002, GREEN if name == "start" else SAFETY_YELLOW)
    n_stripes = 10
    for k in range(n_stripes):
        y = sy0 + (k + 0.5) * (sy1 - sy0) / n_stripes
        b.box(f"hazard_stairs_{k}", (sx0 - 0.19, y, 0.016), (0.32, (sy1 - sy0) / n_stripes, 0.002),
              SAFETY_YELLOW if k % 2 == 0 else BLACK)

    # ---------- stairs: tread / riser cladding, nosing strips, handrails ----------
    for k in range(L.n_steps):
        x0, z = sx0 + k * w, (k + 1) * h
        b.box(f"tread_{k}", (x0 + w / 2, (sy0 + sy1) / 2, z + 0.003), (w, sy1 - sy0, 0.006), STEEL, metal=0.5)
        b.box(f"nosing_{k}", (x0 + 0.03, (sy0 + sy1) / 2, z + 0.007), (0.06, sy1 - sy0, 0.004), SAFETY_YELLOW)
        b.box(f"riser_{k}", (x0 - 0.003, (sy0 + sy1) / 2, z - h / 2), (0.006, sy1 - sy0, h), DARK_STEEL)
    for side, y in (("l", sy0 - 0.05), ("r", sy1 + 0.05)):
        b.bar(f"stair_rail_{side}", (sx0, y, 0.95), (px0, y, H + 0.95), 0.05, 0.05, SAFETY_YELLOW, solid=True, metal=0.3)
        b.cyl(f"stair_rail_{side}_post0", (sx0, y, 0.475), 0.03, 0.95, SAFETY_YELLOW, solid=True)

    # ---------- ramp: surface cladding, edge strips, handrails ----------
    run = px0 - rx0
    theta = math.atan2(H, run)
    nz = np.array([-math.sin(theta), 0.0, math.cos(theta)])
    mid = np.array([(rx0 + px0) / 2, (ry0 + ry1) / 2, H / 2])
    b.box("ramp_surface", mid + 0.004 * nz, (math.hypot(run, H), ry1 - ry0, 0.006), RAMP, pitch=-theta)
    for side, y in (("l", ry0 + 0.05), ("r", ry1 - 0.05)):
        c = np.array([mid[0], y, mid[2]]) + 0.008 * nz
        b.box(f"ramp_edge_{side}", c, (math.hypot(run, H), 0.08, 0.004), SAFETY_YELLOW, pitch=-theta)
        yr = ry0 - 0.05 if side == "l" else ry1 + 0.05
        b.bar(f"ramp_rail_{side}", (rx0, yr, 0.95), (px0, yr, H + 0.95), 0.05, 0.05, SAFETY_YELLOW, solid=True, metal=0.3)
        b.cyl(f"ramp_rail_{side}_post0", (rx0, yr, 0.475), 0.03, 0.95, SAFETY_YELLOW, solid=True)

    # ---------- mezzanine platform: deck, side cladding, guard rails ----------
    b.box("platform_deck", ((px0 + px1) / 2, (py0 + py1) / 2, H + 0.003), (px1 - px0, py1 - py0, 0.006),
          PLATFORM_TOP, metal=0.4)
    b.box("platform_side_back", (px1 + 0.003, (py0 + py1) / 2, H / 2), (0.006, py1 - py0, H), PLATFORM_SIDE)
    b.box("platform_side_s", ((px0 + px1) / 2, py0 - 0.003, H / 2), (px1 - px0, 0.006, H), PLATFORM_SIDE)
    b.box("platform_side_n", ((px0 + px1) / 2, py1 + 0.003, H / 2), (px1 - px0, 0.006, H), PLATFORM_SIDE)
    b.box("platform_side_front", (px0 - 0.003, (py0 + py1) / 2, H / 2), (0.006, py1 - py0, H), PLATFORM_SIDE)
    b.box("platform_edge_strip", (px0 + 0.04, (py0 + py1) / 2, H + 0.008), (0.08, py1 - py0, 0.004), SAFETY_YELLOW)
    e = 0.08
    b.railing("rail_back", (px1 - e, py0 + e), (px1 - e, py1 - e), H)
    b.railing("rail_s", (px0 + e, py0 + e), (px1 - e, py0 + e), H)
    b.railing("rail_n", (px0 + e, py1 - e), (px1 - e, py1 - e), H)
    b.railing("rail_front_mid", (px0 + e, ry1 + 0.05), (px0 + e, sy0 - 0.05), H, spacing=0.7)
    b.railing("rail_front_n", (px0 + e, sy1 + 0.05), (px0 + e, py1 - e), H, spacing=0.9)
    # storage on the mezzanine (destination area of the "send to platform" tasks)
    b.box("mezz_pallet", (14.4, 5.0, H + 0.075), (1.0, 1.2, 0.15), WOOD, solid=True)
    b.box("mezz_crates", (14.4, 5.0, H + 0.45), (0.9, 1.1, 0.6), CARDBOARD, solid=True)

    # ---------- stations ----------
    # shelf: pallet rack (orange uprights, steel shelves); task objects on the middle level
    def rack(name, cx, cy, wx, dy, levels=(0.1, 0.8, 1.5), top=2.2):
        for i, sx in enumerate((-1, 1)):
            for j, sy in enumerate((-1, 1)):
                b.box(f"{name}_up{i}{j}", (cx + sx * (wx / 2 - 0.04), cy + sy * (dy / 2 - 0.04), top / 2),
                      (0.08, 0.08, top), RACK_ORANGE, solid=True, metal=0.3)
        for k, z in enumerate(levels):
            b.box(f"{name}_shelf{k}", (cx, cy, z), (wx, dy, 0.05), STEEL, solid=True, metal=0.5)
            b.box(f"{name}_beam{k}", (cx, cy - dy / 2, z - 0.05), (wx, 0.05, 0.1), BIN_BLUE, metal=0.3)

    sx, sy, _ = L.nodes["shelf"]
    rack("shelf_rack", sx, sy + 0.85, 1.6, 0.6)
    lvl = 0.825
    b.box("obj_box_light", (sx - 0.5, sy + 0.85, lvl + 0.125), (0.25, 0.25, 0.25), (0.95, 0.85, 0.40))
    b.box("obj_box_heavy", (sx, sy + 0.85, lvl + 0.15), (0.30, 0.30, 0.30), (0.85, 0.45, 0.15))
    b.box("obj_crate_big", (sx + 0.5, sy + 0.85, lvl + 0.225), (0.36, 0.45, 0.45), WOOD)
    for k, dx in enumerate((-0.45, 0.0, 0.45)):
        b.box(f"shelf_stock_top{k}", (sx + dx, sy + 0.85, 1.525 + 0.2), (0.4, 0.5, 0.4), CARDBOARD)
    rack("rack_west", 1.0, sy + 0.85, 1.2, 0.6)
    for k, dx in enumerate((-0.3, 0.3)):
        for lv, z in enumerate((0.125, 0.825, 1.525)):
            b.box(f"rack_west_stock{k}{lv}", (1.0 + dx, sy + 0.85, z + 0.2), (0.45, 0.5, 0.4), CARDBOARD)

    # workbench: steel table with legs, pegboard, the wrench on top
    wx, wy, _ = L.nodes["workbench"]
    ty = wy + 0.85
    b.box("bench_top", (wx, ty, 0.85), (1.6, 0.8, 0.05), (0.60, 0.50, 0.38), solid=True)
    for i, dx in enumerate((-0.75, 0.75)):
        for j, dy in enumerate((-0.35, 0.35)):
            b.box(f"bench_leg{i}{j}", (wx + dx, ty + dy, 0.41), (0.05, 0.05, 0.82), DARK_STEEL, solid=True)
    b.box("bench_pegboard", (wx, ty + 0.38, 1.3), (1.6, 0.03, 0.85), (0.35, 0.38, 0.42))
    b.box("bench_vise", (wx + 0.55, ty, 0.95), (0.2, 0.15, 0.15), STEEL_BLUE, metal=0.5)
    b.box("obj_tool", (wx - 0.2, ty - 0.1, 0.89), (0.30, 0.06, 0.03), (0.75, 0.75, 0.78), metal=0.8)

    # parts bin: low rack with blue bins (bolt / bracket inside the front bins)
    bx, by, _ = L.nodes["parts_bin"]
    rack("parts_rack", bx, by + 0.75, 1.0, 0.5, levels=(0.1, 0.55), top=1.0)
    for k, dx in enumerate((-0.25, 0.25)):
        for lv, z in enumerate((0.125, 0.575)):
            b.box(f"parts_bin_{k}{lv}", (bx + dx, by + 0.75, z + 0.1), (0.4, 0.42, 0.2), BIN_BLUE)
    b.box("obj_bolt", (bx - 0.25, by + 0.75, 0.80), (0.04, 0.04, 0.08), (0.85, 0.85, 0.85), metal=0.8)
    b.box("obj_bracket", (bx + 0.25, by + 0.75, 0.80), (0.15, 0.08, 0.05), (0.65, 0.65, 0.70), metal=0.8)

    # assembly station: fixture table with the base plate + a machine tool behind it
    ax, ay, _ = L.nodes["assembly_station"]
    b.box("fixture_table", (ax + 0.85, ay, 0.4), (0.9, 1.2, 0.8), DARK_STEEL, solid=True, metal=0.4)
    b.box("obj_base_plate", (ax + 0.85, ay, 0.825), (0.5, 0.5, 0.05), (0.30, 0.30, 0.34), metal=0.6)
    b.box("machine_body", (ax + 2.3, ay, 1.0), (1.4, 1.8, 2.0), MACHINE, solid=True)
    b.box("machine_door", (ax + 1.59, ay, 1.1), (0.02, 1.0, 1.0), STEEL_BLUE, rough=0.2)
    b.box("machine_window", (ax + 1.58, ay, 1.25), (0.02, 0.6, 0.5), WINDOW, rough=0.05)
    b.box("machine_panel", (ax + 1.59, ay + 0.7, 1.4), (0.04, 0.25, 0.4), DARK_STEEL)
    b.cyl("machine_lamp", (ax + 1.75, ay + 0.75, 2.15), 0.04, 0.3, GREEN)

    # ---------- background equipment (away from routes) ----------
    cy = S - 1.1
    b.box("conveyor_belt", (9.0, cy, 0.8), (8.0, 0.6, 0.06), BLACK, solid=True, rough=0.9)
    b.box("conveyor_frame_s", (9.0, cy - 0.32, 0.75), (8.0, 0.05, 0.15), STEEL, solid=True, metal=0.5)
    b.box("conveyor_frame_n", (9.0, cy + 0.32, 0.75), (8.0, 0.05, 0.15), STEEL, solid=True, metal=0.5)
    for k, x in enumerate(np.linspace(5.2, 12.8, 6)):
        for j, dy in enumerate((-0.3, 0.3)):
            b.box(f"conveyor_leg{k}{j}", (x, cy + dy, 0.36), (0.06, 0.06, 0.72), DARK_STEEL, solid=True)
    for k, x in enumerate((6.0, 8.3, 10.9)):
        b.box(f"conveyor_box{k}", (x, cy, 0.98), (0.4, 0.35, 0.3), CARDBOARD)
    for k, y in enumerate((12.2, 13.9)):
        b.box(f"pallet_{k}", (14.6, y, 0.075), (1.0, 1.2, 0.15), WOOD, solid=True)
        b.box(f"pallet_{k}_load", (14.6, y, 0.15 + 0.4 + 0.2 * k), (0.9, 1.1, 0.8 + 0.4 * k), CARDBOARD, solid=True)
    b.box("cabinet_0", (S - 0.55, 10.4, 1.0), (0.5, 1.0, 2.0), (0.78, 0.76, 0.70), solid=True)
    b.box("cabinet_1", (S - 0.55, 9.3, 1.0), (0.5, 1.0, 2.0), (0.78, 0.76, 0.70), solid=True)
    b.box("agv_body", (0.9, 5.8, 0.2), (1.0, 0.7, 0.3), (0.95, 0.55, 0.10), solid=True)
    b.box("agv_top", (0.9, 5.8, 0.36), (0.9, 0.6, 0.02), DARK_STEEL)
    stx, sty, _ = L.nodes["start"]
    b.box("charging_dock", (stx - 1.25, sty, 0.5), (0.35, 0.6, 1.0), DARK_STEEL, solid=True)
    b.box("charging_dock_led", (stx - 1.07, sty, 0.85), (0.01, 0.4, 0.05), GREEN, rough=0.1)
    return b.items


def footprint(item: dict) -> np.ndarray:
    """Corners (4, 2) of the item's xy footprint."""
    cx, cy, _ = item["center"]
    sx, sy, _ = item["size"]
    c, s = math.cos(item["yaw"]), math.sin(item["yaw"])
    pts = np.array([[-sx / 2, -sy / 2], [sx / 2, -sy / 2], [sx / 2, sy / 2], [-sx / 2, sy / 2]])
    return pts @ np.array([[c, s], [-s, c]]) + np.array([cx, cy])


def check_clearance(layout: FactoryLayout, items: list[dict], min_dist: float = ROUTE_CLEARANCE) -> list[str]:
    """Names of solid props whose footprint comes closer than min_dist to any robot route."""
    route_pts = []
    for a, c in ROUTE_EDGES:
        pts = np.array([p for p, _ in layout.segment(a, c)])
        for p, q in zip(pts[:-1], pts[1:]):
            n = max(2, int(np.linalg.norm(q - p) / 0.05))
            route_pts.append(p + (q - p) * np.linspace(0, 1, n)[:, None])
    route_pts = np.concatenate(route_pts)
    bad = []
    for it in items:
        if not it["solid"]:
            continue
        cx, cy, _ = it["center"]
        sx, sy, _ = it["size"]
        c, s = math.cos(it["yaw"]), math.sin(it["yaw"])
        local = (route_pts - np.array([cx, cy])) @ np.array([[c, -s], [s, c]])
        d = np.hypot(np.maximum(np.abs(local[:, 0]) - sx / 2, 0), np.maximum(np.abs(local[:, 1]) - sy / 2, 0))
        if d.min() < min_dist:
            bad.append(f"{it['name']} ({d.min():.2f} m)")
    return bad


__all__ = ["prims", "footprint", "check_clearance", "CONCRETE", "ROUTE_CLEARANCE"]
