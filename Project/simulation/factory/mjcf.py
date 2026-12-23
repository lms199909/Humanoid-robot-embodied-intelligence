"""Build a complete MuJoCo MJCF for the factory scene.

The robot model comes from the LimX HU_D04 (Oli) MJCF that ships with the
reference repo.  Two changes are applied so it matches the Isaac/URDF model
(``oli.py``) used for training:

* the parallel achilles / waist linkage bodies, equality constraints, sensors
  and actuators are removed;
* direct motors are added on ``*_ankle_pitch_joint``, ``*_ankle_roll_joint``,
  ``waist_roll_joint`` and ``waist_pitch_joint`` (31 actuators in total,
  matching ``OLI_JOINT_NAMES``).

It also appends the terrain from :class:`FactoryLayout` (steps, platform, ramp)
and, optionally, the visual-only workshop props from :mod:`scenery`.
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .layout import FactoryLayout
from .robot import mjcf_path
from .scenery import PLATFORM_TOP, RAMP, STEEL, prims

# Linkage bodies that are removed (their joints / rods are part of the linkage).
REMOVE_BODIES = [
    "left_A_achilles_link", "left_B_achilles_link",
    "right_A_achilles_link", "right_B_achilles_link",
    "waist_A_link", "waist_B_link",
]
# Equality (connect) constraints of the linkage.
REMOVE_EQS = [
    "A_achilles_connect_L", "B_achilles_connect_L",
    "A_achilles_connect_R", "B_achilles_connect_R",
    "waist_connect_A", "waist_connect_B",
]
# Joints whose actuators/sensors must go away with the linkage.
REMOVE_JOINTS = {
    "left_A_achilles_joint", "left_B_achilles_joint",
    "right_A_achilles_joint", "right_B_achilles_joint",
    "left_A_achilles_rod_joint", "left_B_achilles_rod_joint",
    "right_A_achilles_rod_joint", "right_B_achilles_rod_joint",
    "waist_A_joint", "waist_B_joint", "waist_A_rod_joint", "waist_B_rod_joint",
}
# Direct motors to add (name, joint, torque limit N*m).
NEW_MOTORS = [
    ("ankle_pitch_left", "left_ankle_pitch_joint", 42.0),
    ("ankle_roll_left", "left_ankle_roll_joint", 42.0),
    ("ankle_pitch_right", "right_ankle_pitch_joint", 42.0),
    ("ankle_roll_right", "right_ankle_roll_joint", 42.0),
    ("waist_roll", "waist_roll_joint", 42.0),
    ("waist_pitch", "waist_pitch_joint", 42.0),
]


def _rgba(rgb, alpha: float = 1.0) -> str:
    return f"{rgb[0]} {rgb[1]} {rgb[2]} {alpha}"


def _remove_named_children(root: ET.Element, tag: str, names: list[str] | set[str]) -> None:
    names = set(names)
    for parent in root.iter():
        for child in list(parent):
            if child.tag == tag and child.get("name") in names:
                parent.remove(child)


def _load_robot(path: Path | None = None) -> ET.Element:
    path = Path(path or mjcf_path())
    text = path.read_text(encoding="utf-8")
    # MuJoCo rejects commas inside quat="..." (the source has two of them).
    text = re.sub(r'quat="([^"]*)"', lambda m: 'quat="' + m.group(1).replace(",", " ") + '"', text)
    root = ET.fromstring(text)

    compiler = root.find("compiler")
    if compiler is None:
        compiler = ET.SubElement(root, "compiler")
    # path.stem is HU_D04_01 -> meshes/HU_D04_01 exists in the Oli description
    meshdir = (path.parent.parent / "meshes" / path.stem).resolve()
    compiler.set("meshdir", str(meshdir).replace("\\", "/"))

    # ---- remove the linkage ------------------------------------------------
    _remove_named_children(root, "body", REMOVE_BODIES)
    for eq_parent in root.findall("equality"):
        for eq in list(eq_parent):
            if eq.get("name") in REMOVE_EQS:
                eq_parent.remove(eq)

    actuator = root.find("actuator")
    if actuator is None:
        actuator = ET.SubElement(root, "actuator")
    for act in list(actuator):
        if act.get("joint") in REMOVE_JOINTS:
            actuator.remove(act)
    for name, joint, limit in NEW_MOTORS:
        ET.SubElement(actuator, "motor", {
            "name": name, "joint": joint, "gear": "1",
            "ctrllimited": "true", "ctrlrange": f"{-limit} {limit}",
        })

    sensor = root.find("sensor")
    if sensor is not None:
        for s in list(sensor):
            if s.get("joint") in REMOVE_JOINTS:
                sensor.remove(s)
    return root


def _add_terrain(root: ET.Element, layout: FactoryLayout) -> None:
    worldbody = root.find("worldbody")
    if worldbody is None:
        raise ValueError("robot MJCF has no <worldbody>")

    for i, (lo, hi) in enumerate(layout.boxes()):
        lo, hi = list(lo), list(hi)
        center = [(a + b) / 2 for a, b in zip(lo, hi)]
        half = [(b - a) / 2 for a, b in zip(lo, hi)]
        color = STEEL if i < layout.n_steps else PLATFORM_TOP
        ET.SubElement(worldbody, "geom", {
            "name": f"factory_box_{i}", "type": "box",
            "pos": " ".join(f"{v:.6f}" for v in center),
            "size": " ".join(f"{v:.6f}" for v in half),
            "rgba": _rgba(color), "friction": "1.0 0.3 0.3",
        })

    # Ramp: a rotated box whose top face is the ramp surface.
    y0, y1 = layout.ramp_y
    x0, x1 = layout.ramp_x0, layout.platform_x0
    run, h = x1 - x0, layout.height
    theta = math.atan2(h, run)
    thickness = 0.05
    center = [
        (x0 + x1) / 2 - (-math.sin(theta)) * thickness / 2,
        (y0 + y1) / 2,
        h / 2 - math.cos(theta) * thickness / 2,
    ]
    ET.SubElement(worldbody, "geom", {
        "name": "factory_ramp", "type": "box",
        "pos": " ".join(f"{v:.6f}" for v in center),
        "size": f"{math.hypot(run, h) / 2:.6f} {(y1 - y0) / 2:.6f} {thickness / 2:.6f}",
        "euler": f"0 {-theta:.6f} 0",
        "rgba": _rgba(RAMP), "friction": "1.0 0.3 0.3",
    })


def _add_props(root: ET.Element, layout: FactoryLayout) -> int:
    worldbody = root.find("worldbody")
    used = {g.get("name") for g in worldbody.iter("geom") if g.get("name")}
    count = 0
    for item in prims(layout):
        name = "prop_" + item["name"]
        base = name
        n = 0
        while name in used:
            n += 1
            name = f"{base}_{n}"
        used.add(name)
        attrs = {
            "name": name,
            "pos": " ".join(f"{v:.6f}" for v in item["center"]),
            "quat": " ".join(f"{v:.6f}" for v in item["quat"]),
            "rgba": _rgba(item["rgb"]),
            "contype": "0", "conaffinity": "0",
        }
        if item["kind"] == "box":
            attrs["type"] = "box"
            attrs["size"] = " ".join(f"{v / 2:.6f}" for v in item["size"])
        else:
            attrs["type"] = "cylinder"
            attrs["size"] = f"{item['radius']:.6f} {item['height'] / 2:.6f}"
        ET.SubElement(worldbody, "geom", attrs)
        count += 1
    return count


def build_scene_xml(
    layout: FactoryLayout | None = None,
    *,
    mjcf: str | Path | None = None,
    include_props: bool = True,
) -> str:
    """Return the MuJoCo XML string for ``layout`` + the Oli robot."""
    layout = layout or FactoryLayout()
    root = _load_robot(Path(mjcf) if mjcf else None)
    _add_terrain(root, layout)
    if include_props:
        _add_props(root, layout)

    # Enough off-screen framebuffer for the default 960x540 captures.
    visual = root.find("visual")
    if visual is None:
        visual = ET.SubElement(root, "visual")
    glob = visual.find("global")
    if glob is None:
        glob = ET.SubElement(visual, "global")
    glob.set("offwidth", "1280")
    glob.set("offheight", "720")
    return ET.tostring(root, encoding="unicode")


__all__ = ["build_scene_xml", "REMOVE_BODIES", "REMOVE_EQS", "REMOVE_JOINTS", "NEW_MOTORS"]
