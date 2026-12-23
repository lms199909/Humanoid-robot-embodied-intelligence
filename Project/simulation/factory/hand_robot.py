"""Oli + dexterous hand model metadata for the full-body MuJoCo env.

The hand description is ``HU_D04_01_with_hand.urdf``.  It has 63 revolute
joints: 31 body + 32 hand.  Five per hand are dummy ``*_tip`` joints with
zero range / effort; the effective actuated set is therefore 31 + 22 = 53.
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from common.platform import RobotSpec, TaskSpec

from .robot import DEFAULT_JOINT_POS, OLI_JOINT_NAMES, gains_for_actuator

REPO_ROOT = Path(__file__).resolve().parents[3]
HAND_URDF = (
    REPO_ROOT
    / "G1DWAQ_Lab-main"
    / "TienKung-Lab"
    / "legged_lab"
    / "assets"
    / "HU_D04_description"
    / "urdf"
    / "HU_D04_01_with_hand.urdf"
)
HAND_XML = Path(__file__).resolve().parent / "assets" / "hu_d04_hand" / "hu_d04_hand.xml"


def _parse_urdf():
    root = ET.parse(HAND_URDF).getroot()
    hand_joints: list[str] = []
    efforts: dict[str, float] = {}
    finger_keys = ("thumb", "index", "middle", "ring", "pinky")
    for j in root.findall("joint"):
        name = j.get("name") or ""
        lim = j.find("limit")
        effort = float(lim.get("effort", 0.0)) if lim is not None else 0.0
        efforts[name] = effort
        if j.get("type") != "revolute" or not any(k in name for k in finger_keys):
            continue
        if lim is None:
            continue
        upper = float(lim.get("upper", 0.0))
        lower = float(lim.get("lower", 0.0))
        # drop the 10 dummy *_tip joints (range 0..0 or 1..1, effort 0)
        if upper > lower and effort > 0.0:
            hand_joints.append(name)
    return hand_joints, efforts


HAND_JOINT_NAMES, _EFFORTS = _parse_urdf()
ACTIVE_JOINT_NAMES = list(OLI_JOINT_NAMES) + list(HAND_JOINT_NAMES)
EFFORT_LIMITS = {k: _EFFORTS.get(k, 0.0) for k in ACTIVE_JOINT_NAMES}
DEFAULT_ACTIVE_POS = [DEFAULT_JOINT_POS.get(n, 0.0) for n in ACTIVE_JOINT_NAMES]

# Per-joint action scaling: body follows Isaac's 0.25 rad scale; fingers need
# a larger range (joint limits ~1.5 rad).
ACTION_SCALE = [0.25] * len(OLI_JOINT_NAMES) + [0.60] * len(HAND_JOINT_NAMES)

# PD gains.  Body gains follow oli.py; hand gains are validation defaults
# (finger efforts are only 0.5-2 N·m, so the gains must stay small).
HAND_KP = 2.0
HAND_KD = 0.20
KP = []
KD = []
for name in ACTIVE_JOINT_NAMES:
    if name in OLI_JOINT_NAMES:
        kp, kd = gains_for_actuator(name)
    else:
        kp, kd = HAND_KP, HAND_KD
    KP.append(kp)
    KD.append(kd)


ROBOT_SPEC = RobotSpec(
    robot_id="oli_hand_53",
    display_name="LimX Oli (HU_D04) + dexterous hand",
    joint_names=tuple(ACTIVE_JOINT_NAMES),
    default_joint_positions=tuple(DEFAULT_ACTIVE_POS),
    action_scale=tuple(ACTION_SCALE),
    effort_limits=tuple(EFFORT_LIMITS[n] for n in ACTIVE_JOINT_NAMES),
    kp=tuple(KP),
    kd=tuple(KD),
    control_dt=0.02,
    observation_dim=181,
    metadata={
        "urdf": str(HAND_URDF),
        "mjcf": str(HAND_XML),
        "hand_dof": len(HAND_JOINT_NAMES),
        "body_dof": len(OLI_JOINT_NAMES),
    },
).validate()

#: Task metadata shared by envs, trainers and the evaluation logger.
TASK_SPECS: dict[str, TaskSpec] = {
    "walk": TaskSpec(
        task_id="factory_walk",
        display_name="A1 全身体平地行走",
        description="Full-body walk on flat ground with a 1.0 m/s forward command.",
        robot_id=ROBOT_SPEC.robot_id,
        max_steps=500,
        control_dt=0.02,
        success_metric="upright_and_no_fall",
        metadata={"command_vx": 1.0, "episode_seconds": 10.0},
    ).validate(),
    "reach": TaskSpec(
        task_id="factory_reach",
        display_name="B1 全身体 reach",
        description="Full-body stand + right index fingertip reach to a random target.",
        robot_id=ROBOT_SPEC.robot_id,
        max_steps=250,
        control_dt=0.02,
        success_metric="distance",
        success_threshold=0.05,
        metadata={"eef_body": "right_index_tip", "episode_seconds": 5.0},
    ).validate(),
}


def build_hand_xml() -> str:
    """Read the converted hand MJCF and add a floor for training."""
    text = HAND_XML.read_text(encoding="utf-8")

    # from_xml_string() has no XML base path, so resolve relative mesh files
    # against this asset's directory before loading.
    def _abs_mesh(match):
        p = match.group(1)
        if not os.path.isabs(p):
            p = str((HAND_XML.parent / p).resolve())
        return 'file="%s"' % p.replace("\\", "/")

    text = re.sub(r'file="([^"]+\.STL)"', _abs_mesh, text, flags=re.I)
    if 'name="training_floor"' not in text:
        floor = ('\n    <geom name="training_floor" type="plane" size="20 20 0.1" pos="0 0 0" '
                 'rgba="0.72 0.72 0.72 1" friction="1 0.005 0.0001" />')
        text = text.replace("<worldbody>", "<worldbody>" + floor, 1)
    return text


__all__ = [
    "HAND_URDF", "HAND_XML", "HAND_JOINT_NAMES", "ACTIVE_JOINT_NAMES",
    "EFFORT_LIMITS", "DEFAULT_ACTIVE_POS", "ACTION_SCALE", "KP", "KD",
    "ROBOT_SPEC", "TASK_SPECS", "build_hand_xml",
]
