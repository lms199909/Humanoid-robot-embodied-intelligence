"""Oli (HU_D04) robot constants for the MuJoCo factory simulation.

Values are copied from the Isaac-side asset configuration
``G1DWAQ_Lab-main/TienKung-Lab/legged_lab/assets/HU_D04_description/oli.py``
so both simulators share joint names, the default standing pose and the PD
gains.  Kept dependency-free (no isaaclab import) so it can be used locally.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MJCF = (
    REPO_ROOT
    / "G1DWAQ_Lab-main"
    / "TienKung-Lab"
    / "legged_lab"
    / "assets"
    / "HU_D04_description"
    / "xml"
    / "HU_D04_01.xml"
)

# Canonical 31-DoF order (Isaac / URDF order, see oli.py OLI_31DOF_JOINTS).
OLI_JOINT_NAMES = [
    "left_hip_pitch_joint", "left_hip_roll_joint", "left_hip_yaw_joint",
    "left_knee_joint", "left_ankle_pitch_joint", "left_ankle_roll_joint",
    "right_hip_pitch_joint", "right_hip_roll_joint", "right_hip_yaw_joint",
    "right_knee_joint", "right_ankle_pitch_joint", "right_ankle_roll_joint",
    "waist_yaw_joint", "waist_roll_joint", "waist_pitch_joint",
    "left_shoulder_pitch_joint", "left_shoulder_roll_joint", "left_shoulder_yaw_joint",
    "left_elbow_joint", "left_wrist_yaw_joint", "left_wrist_pitch_joint", "left_wrist_roll_joint",
    "right_shoulder_pitch_joint", "right_shoulder_roll_joint", "right_shoulder_yaw_joint",
    "right_elbow_joint", "right_wrist_yaw_joint", "right_wrist_pitch_joint", "right_wrist_roll_joint",
    "head_yaw_joint", "head_pitch_joint",
]

# Joint-name -> standing angle (rad); unlisted joints are 0.
DEFAULT_JOINT_POS = {
    "left_hip_pitch_joint": -0.20,
    "right_hip_pitch_joint": -0.20,
    "left_knee_joint": 0.42,
    "right_knee_joint": 0.42,
    "left_ankle_pitch_joint": -0.23,
    "right_ankle_pitch_joint": -0.23,
    "left_elbow_joint": -0.87,
    "right_elbow_joint": -0.87,
    "left_shoulder_roll_joint": 0.16,
    "right_shoulder_roll_joint": -0.16,
    "left_shoulder_pitch_joint": 0.35,
    "right_shoulder_pitch_joint": 0.35,
}

# Isaac init_state pos z (m); the MuJoCo backend converts this into a
# foot-on-ground offset (feet are ~9 mm above z=0 at this height in the MJCF).
BASE_HEIGHT = 0.90

# Motor-spec-derived gains (oli.py: NATURAL_FREQ = 10 Hz * 2*pi, damping ratio 2).
_ARM = {"5020": 0.003609725, "7514": 0.010177520, "7522": 0.025101925, "4010": 0.00425}
_NATURAL_FREQ = 10.0 * 2.0 * math.pi
STIFFNESS = {k: a * _NATURAL_FREQ ** 2 for k, a in _ARM.items()}
DAMPING = {k: 4.0 * a * _NATURAL_FREQ for k, a in _ARM.items()}


def gains_for_actuator(name: str) -> tuple[float, float]:
    """PD (stiffness, damping) for an actuator name of the direct MJCF."""
    if "hip_yaw" in name or "hip_pitch" in name or "waist_yaw" in name:
        return STIFFNESS["7514"], DAMPING["7514"]
    if "hip_roll" in name or "knee" in name:
        return STIFFNESS["7522"], DAMPING["7522"]
    if "ankle" in name or name in ("waist_roll", "waist_pitch"):
        return 2 * STIFFNESS["5020"], 2 * DAMPING["5020"]
    if "wrist_pitch" in name or "wrist_yaw" in name or "head" in name:
        return STIFFNESS["4010"], DAMPING["4010"]
    return STIFFNESS["5020"], DAMPING["5020"]


def mjcf_path() -> Path:
    """Path to the HU_D04 MJCF (override with ``OLI_MJCF_PATH``)."""
    p = Path(os.environ.get("OLI_MJCF_PATH", str(DEFAULT_MJCF)))
    if not p.is_file():
        raise FileNotFoundError(
            f"HU_D04 MJCF not found: {p}\n"
            "Put the LimX Oli description there or set OLI_MJCF_PATH."
        )
    return p


__all__ = [
    "OLI_JOINT_NAMES",
    "DEFAULT_JOINT_POS",
    "BASE_HEIGHT",
    "gains_for_actuator",
    "mjcf_path",
]
