"""Factory scene / symbolic tasks / MuJoCo local backend tests."""
from __future__ import annotations

import math

import pytest

from simulation.factory.layout import FactoryLayout
from simulation.factory.scenery import check_clearance, prims
from simulation.symbolic.tasks import DEFAULT_TASKS, plan_edges, resolve_route, validate_tasks


def test_layout_ground_heights():
    layout = FactoryLayout()
    assert layout.ground_height(3.0, 8.0) == 0.0
    assert math.isclose(layout.ground_height(12.5, 4.0), layout.height, rel_tol=1e-6)
    assert math.isclose(layout.nodes["platform"][2], layout.height, rel_tol=1e-6)
    mid_x = (layout.ramp_x0 + layout.platform_x0) / 2
    assert math.isclose(layout.ground_height(mid_x, 1.5), layout.height / 2, rel_tol=1e-6)


def test_scenery_route_clearance():
    layout = FactoryLayout()
    assert check_clearance(layout, prims(layout)) == []


def test_tasks_resolve():
    layout = FactoryLayout()
    assert validate_tasks(layout) == []
    for task in DEFAULT_TASKS:
        route = resolve_route(layout, task)
        assert len(route) >= 2
        assert layout.route_length(route) > 0.0
    # explicit stairs task must go through the stairs nodes
    stair_task = next(t for t in DEFAULT_TASKS if t.name == "climb_stairs")
    assert [n for _, n in resolve_route(layout, stair_task) if n] == [
        "start", "stairs_bottom", "platform", "stairs_bottom", "start"
    ]


def test_shortest_path_uses_graph():
    layout = FactoryLayout()
    task = next(t for t in DEFAULT_TASKS if t.name == "parts_to_assembly")
    edges = plan_edges(layout, task)
    assert edges[0] == ("start", "shelf")
    assert edges[-1] == ("workbench", "assembly_station")


def test_mujoco_scene_loads_and_places_robot():
    pytest.importorskip("mujoco")
    from simulation.factory.mujoco_backend import MuJoCoFactorySim

    layout = FactoryLayout()
    sim = MuJoCoFactorySim(layout)
    assert sim.model.nu == 31
    assert sim.model.ngeom > 100  # terrain + props
    for node in layout.nodes:
        r = sim.static_check(node)
        assert abs(r["foot_clearance"]) <= 0.005, r
        assert r["tilt_deg"] <= 1.0, r
        assert r["com_in_support"], r
        assert r["contacts"] >= 2, r
    sim.close()
