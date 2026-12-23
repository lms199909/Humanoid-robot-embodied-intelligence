"""Symbolic factory map: task definitions and route planning.

The physical layout lives in :mod:`simulation.factory.layout`; this module adds
the task semantics (which stations are visited, optional payloads) and resolves
each task to an ordered list of edges on the walkable graph.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Iterable

from ..factory.layout import FactoryLayout
from ..factory.scenery import ROUTE_EDGES, WALK_EDGES


@dataclass
class FactoryTask:
    name: str
    description: str
    waypoints: list[str] = field(default_factory=list)   # visited in order (shortest path between)
    edges: list[tuple[str, str]] = field(default_factory=list)  # explicit edge sequence (overrides waypoints)
    objects: list[str] = field(default_factory=list)


DEFAULT_TASKS: list[FactoryTask] = [
    FactoryTask(
        "tour",
        "Visit every station and return to start",
        waypoints=["start", "shelf", "workbench", "parts_bin", "assembly_station", "start"],
    ),
    FactoryTask(
        "parts_to_assembly",
        "Pick a light part from the shelf and bring it to the assembly station",
        waypoints=["start", "shelf", "assembly_station"],
        objects=["obj_box_light", "obj_base_plate"],
    ),
    FactoryTask(
        "bin_to_platform",
        "Pick a bolt from the parts bin and deliver it to the mezzanine platform",
        waypoints=["start", "parts_bin", "platform"],
        objects=["obj_bolt", "mezz_crates"],
    ),
    FactoryTask(
        "workbench_tool",
        "Fetch the wrench from the workbench",
        waypoints=["start", "workbench"],
        objects=["obj_tool"],
    ),
    FactoryTask(
        "climb_stairs",
        "Climb the stairs to the platform and come back down the stairs",
        edges=[("start", "stairs_bottom"), ("stairs_bottom", "platform"),
               ("platform", "stairs_bottom"), ("stairs_bottom", "start")],
    ),
    FactoryTask(
        "ramp_cycle",
        "Walk up the ramp to the platform and return via the stairs",
        edges=[("start", "ramp_bottom"), ("ramp_bottom", "platform"),
               ("platform", "stairs_bottom"), ("stairs_bottom", "start")],
    ),
]


def _adjacency(edges: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    adj: dict[str, list[str]] = {}
    for a, b in edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    return adj


def shortest_path(layout: FactoryLayout, edges: Iterable[tuple[str, str]], start: str, goal: str) -> list[tuple[str, str]]:
    """Dijkstra over the undirected walk graph (edge cost = segment length)."""
    adj = _adjacency(edges)
    dist = {start: 0.0}
    prev: dict[str, str] = {}
    pq = [(0.0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == goal:
            break
        if d > dist.get(u, float("inf")):
            continue
        for v in adj.get(u, []):
            w = layout.route_length(layout.segment(u, v))
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if goal not in dist:
        raise ValueError(f"no route from {start!r} to {goal!r}")
    out = []
    cur = goal
    while cur != start:
        p = prev[cur]
        out.append((p, cur))
        cur = p
    return out[::-1]


def plan_edges(layout: FactoryLayout, task: FactoryTask) -> list[tuple[str, str]]:
    if task.edges:
        return list(task.edges)
    if not task.waypoints:
        raise ValueError(f"task {task.name!r} has neither edges nor waypoints")
    edges: list[tuple[str, str]] = []
    for a, b in zip(task.waypoints[:-1], task.waypoints[1:]):
        edges += shortest_path(layout, ROUTE_EDGES, a, b)
    return edges


def resolve_route(layout: FactoryLayout, task: FactoryTask):
    """Ordered waypoints (x, y, node_or_None) for the task."""
    return layout.route(plan_edges(layout, task))


def validate_tasks(layout: FactoryLayout, tasks: list[FactoryTask] | None = None) -> list[str]:
    issues: list[str] = []
    tasks = tasks if tasks is not None else DEFAULT_TASKS
    valid_edges = set(map(tuple, ROUTE_EDGES)) | set(map(lambda e: (e[1], e[0]), ROUTE_EDGES))
    for task in tasks:
        for node in task.waypoints:
            if node not in layout.nodes:
                issues.append(f"{task.name}: unknown waypoint {node!r}")
        for a, b in task.edges:
            if a not in layout.nodes or b not in layout.nodes:
                issues.append(f"{task.name}: unknown edge {a!r}->{b!r}")
            elif (a, b) not in valid_edges:
                issues.append(f"{task.name}: edge {a!r}->{b!r} is not in ROUTE_EDGES")
        try:
            route = resolve_route(layout, task)
            if len(route) < 2:
                issues.append(f"{task.name}: empty route")
        except Exception as exc:
            issues.append(f"{task.name}: {type(exc).__name__}: {exc}")
    return issues


__all__ = ["FactoryTask", "DEFAULT_TASKS", "WALK_EDGES", "ROUTE_EDGES",
           "shortest_path", "plan_edges", "resolve_route", "validate_tasks"]
