"""Physical layout of the symbolic factory map (Project/simulation/symbolic/tasks.py) for Isaac Sim.

Pure python (numpy; trimesh only for `meshes()`), so it can be imported before the Isaac app starts
and unit-tested without Isaac. All coordinates are in the tile-local frame: x, y in [0, size], ground
at z = 0; the env origin returned to the terrain generator is the tile corner (0, 0, 0).

Top view (size = 16 m, defaults: 5 steps x 0.30 m, step height h, ramp slope 12 deg):

  y=12.5   shelf ---- workbench ---- parts_bin
             |      /           \\       |
  y= 9.0     |    /              assembly_station
  y= 8.0   start
             |  \\
  y= 4.0     |   stairs_bottom ==stairs==> [ platform (height H = n*h) ]   platform node (12.5, 4)
  y= 1.5   ramp_bottom ======= ramp =====> [                         ]

Walk edges are straight segments over flat ground, except the ramp edge (ramp_bottom <-> platform)
which goes over the ramp; the climb edge (stairs_bottom <-> platform) goes over the stairs.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

ROBOT_START_YAW = 0.0


@dataclass
class FactoryLayout:
    step_height: float = 0.15
    n_steps: int = 5
    step_width: float = 0.30
    ramp_slope_deg: float = 12.0
    size: float = 16.0
    stairs_x0: float = 6.5
    stairs_y: tuple[float, float] = (3.0, 5.0)
    ramp_y: tuple[float, float] = (0.7, 2.3)
    platform_x1: float = 15.5
    platform_y: tuple[float, float] = (0.5, 6.0)
    nodes: dict[str, tuple[float, float, float]] = field(init=False)

    def __post_init__(self):
        self.height = self.n_steps * self.step_height
        self.platform_x0 = self.stairs_x0 + self.n_steps * self.step_width
        self.ramp_x0 = self.platform_x0 - self.height / math.tan(math.radians(self.ramp_slope_deg))
        if self.ramp_x0 < 1.5:
            raise ValueError(f"ramp too long for the tile (starts at x={self.ramp_x0:.2f}); "
                             f"increase ramp_slope_deg or reduce step_height * n_steps")
        sy, ry = sum(self.stairs_y) / 2, sum(self.ramp_y) / 2
        self.nodes = {
            "start": (3.0, 8.0, 0.0),
            "shelf": (3.0, 12.5, 0.0),
            "workbench": (7.0, 12.5, 0.0),
            "parts_bin": (11.0, 12.5, 0.0),
            "assembly_station": (11.0, 9.0, 0.0),
            "stairs_bottom": (self.stairs_x0 - 1.0, sy, 0.0),
            "ramp_bottom": (self.ramp_x0 - 0.7, ry, 0.0),
            "platform": (12.5, sy, self.height),
        }
        # intermediate waypoints (xy) between two nodes, listed in the a -> b direction
        self._via = {
            ("stairs_bottom", "platform"): [(self.stairs_x0 - 0.4, sy), (self.platform_x0 + 0.6, sy)],
            ("ramp_bottom", "platform"): [(self.ramp_x0 - 0.2, ry), (self.platform_x0 + 0.6, ry)],
        }

    # ---------------- navigation ----------------

    def node_xy(self, name: str) -> tuple[float, float]:
        x, y, _ = self.nodes[name]
        return x, y

    def segment(self, a: str, b: str) -> list[tuple[tuple[float, float], str | None]]:
        """Waypoints from node a to node b (inclusive). Each item is ((x, y), node_name_or_None)."""
        if (a, b) in self._via:
            via = self._via[(a, b)]
        elif (b, a) in self._via:
            via = self._via[(b, a)][::-1]
        else:
            via = []
        return [(self.node_xy(a), a)] + [(p, None) for p in via] + [(self.node_xy(b), b)]

    def route(self, edges: list[tuple[str, str]]) -> list[tuple[tuple[float, float], str | None]]:
        """Concatenate the segments of consecutive edges [(a, b), (b, c), ...]."""
        out: list = []
        for a, b in edges:
            seg = self.segment(a, b)
            out += seg if not out else seg[1:]
        return out

    @staticmethod
    def route_length(route) -> float:
        pts = np.array([p for p, _ in route], dtype=float)
        return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()) if len(pts) > 1 else 0.0

    # ---------------- geometry ----------------

    def boxes(self) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
        """Axis-aligned solid boxes as (min_xyz, max_xyz); excludes the ground and the ramp wedge."""
        y0, y1 = self.stairs_y
        out = []
        for k in range(self.n_steps):
            x0 = self.stairs_x0 + k * self.step_width
            out.append(((x0, y0, -0.05), (self.platform_x0, y1, (k + 1) * self.step_height)))
        py0, py1 = self.platform_y
        out.append(((self.platform_x0, py0, -0.05), (self.platform_x1, py1, self.height)))
        return out

    def ramp_vertices(self) -> np.ndarray:
        y0, y1 = self.ramp_y
        x0, x1, h = self.ramp_x0, self.platform_x0, self.height
        return np.array([
            [x0, y0, 0.0], [x1, y0, 0.0], [x1, y0, h],
            [x0, y1, 0.0], [x1, y1, 0.0], [x1, y1, h],
            [x0, y0, -0.05], [x1, y0, -0.05], [x0, y1, -0.05], [x1, y1, -0.05],
        ])

    def ground_height(self, x: float, y: float) -> float:
        """Terrain height at (x, y); used for sanity checks and teleports."""
        h = 0.0
        for (x0, y0, _), (x1, y1, z1) in self.boxes():
            if x0 <= x <= x1 and y0 <= y <= y1:
                h = max(h, z1)
        ry0, ry1 = self.ramp_y
        if ry0 <= y <= ry1 and self.ramp_x0 <= x <= self.platform_x0:
            h = max(h, self.height * (x - self.ramp_x0) / (self.platform_x0 - self.ramp_x0))
        return h

    def meshes(self) -> list:
        import trimesh

        s = self.size
        meshes = [trimesh.creation.box(extents=(s, s, 0.5),
                                       transform=trimesh.transformations.translation_matrix((s / 2, s / 2, -0.25)))]
        for lo, hi in self.boxes():
            lo, hi = np.array(lo), np.array(hi)
            meshes.append(trimesh.creation.box(extents=hi - lo,
                                               transform=trimesh.transformations.translation_matrix((lo + hi) / 2)))
        meshes.append(trimesh.convex.convex_hull(self.ramp_vertices()))
        return meshes

    def describe(self) -> dict:
        return {
            "step_height": self.step_height, "n_steps": self.n_steps, "step_width": self.step_width,
            "platform_height": self.height, "ramp_slope_deg": self.ramp_slope_deg,
            "ramp_length": self.platform_x0 - self.ramp_x0, "nodes": self.nodes,
        }


def factory_terrain(difficulty: float, cfg) -> tuple[list, np.ndarray]:
    """Isaac Lab sub-terrain function: (difficulty, cfg) -> (meshes, origin). `difficulty` is unused;
    the geometry is fully determined by the cfg fields so that one run = one fixed scene."""
    layout = FactoryLayout(step_height=cfg.step_height, n_steps=cfg.n_steps, step_width=cfg.step_width,
                           ramp_slope_deg=cfg.ramp_slope_deg, size=cfg.size[0])
    return layout.meshes(), np.zeros(3)
