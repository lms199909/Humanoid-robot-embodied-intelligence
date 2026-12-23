"""Local MuJoCo backend for the factory scene.

Implements :class:`simulation.sim_interface.SimInterface` so the factory scene
can be driven by the project's common types.  It is a *validation* simulator:

* ``teleport_to`` / ``static_check`` — put the robot on every layout node and
  verify heights/foot clearance/tilt/COM (no dynamics, always stable).
* ``stand_test`` — PD hold of the default standing pose with the Oli gains
  (an informational dynamic smoke test; it is NOT a walking controller).
* ``render`` — optional off-screen RGB capture (requires a working OpenGL
  context; on Windows the default WGL backend usually works with a desktop).

The action / observation space follows :data:`robot.OLI_JOINT_NAMES` and
``JointCommand`` (31 position targets + kp/kd).  A trained DWAQ policy is not
port of this module yet; ``set_policy`` is the plug-in point for it.
"""
from __future__ import annotations

import math
import time
from typing import Callable, Optional

import numpy as np

from common.types import (
    DetectedObject,
    IMUState,
    JointCommand,
    JointState,
    RobotState,
    SceneGraph,
)
from simulation.sim_interface import SimInterface

from .layout import FactoryLayout
from .mjcf import build_scene_xml
from .robot import (
    DEFAULT_JOINT_POS,
    OLI_JOINT_NAMES,
    gains_for_actuator,
    mjcf_path,
)


def _mujoco():
    try:
        import mujoco
    except ImportError as exc:  # pragma: no cover - only when mujoco is missing
        raise ImportError(
            "MuJoCo is not installed. In the isaaclab env: pip install mujoco==3.3.2"
        ) from exc
    return mujoco


def _quat_pitch_roll(wxyz: np.ndarray) -> tuple[float, float]:
    """Pitch / roll (rad) from a MuJoCo wxyz quaternion."""
    w, x, y, z = wxyz
    pitch = math.asin(max(-1.0, min(1.0, 2.0 * (w * y - z * x))))
    roll = math.atan2(2.0 * (w * x + y * z), 1.0 - 2.0 * (x * x + y * y))
    return pitch, roll


class MuJoCoFactorySim(SimInterface):
    """MuJoCo implementation of the factory scene (31-DoF Oli)."""

    def __init__(
        self,
        layout: Optional[FactoryLayout] = None,
        *,
        include_props: bool = True,
        mjcf: Optional[str] = None,
    ) -> None:
        self._mj = _mujoco()
        mujoco = self._mj
        self.layout = layout or FactoryLayout()
        self.include_props = include_props
        self.xml = build_scene_xml(self.layout, mjcf=mjcf or mjcf_path(), include_props=include_props)
        self.model = mujoco.MjModel.from_xml_string(self.xml)
        self.data = mujoco.MjData(self.model)
        self._renderer = None
        self._base_body = self.model.body("base_link").id
        self._build_index()
        self._current_node = "start"

        self._default_targets = np.array(
            [DEFAULT_JOINT_POS.get(n, 0.0) for n in OLI_JOINT_NAMES], dtype=np.float64
        )
        self._default_kp = np.empty(len(OLI_JOINT_NAMES))
        self._default_kd = np.empty(len(OLI_JOINT_NAMES))
        for i, name in enumerate(OLI_JOINT_NAMES):
            kp, kd = gains_for_actuator(self._act_name_for_canonical[i])
            self._default_kp[i], self._default_kd[i] = kp, kd

        self.kp_scale = 1.0          # validation-only gain multiplier (Isaac gains -> direct torque)
        self.gravity_comp = True
        self.ankle_balance = (0.0, 0.0)  # (K, D): ankle pitch pitch-error torque feedback
        self.policy: Optional[Callable] = None

        # Base z offset such that the lowest foot corner touches a node's ground.
        self._base_offset = self._compute_base_offset()
        self.teleport_to("start")

    # ------------------------------------------------------------------ index
    def _build_index(self) -> None:
        mujoco = self._mj
        m = self.model
        jname = lambda j: mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j)
        aname = lambda a: mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_ACTUATOR, a)

        self._qadr, self._dadr = {}, {}
        for j in range(m.njnt):
            n = jname(j)
            self._qadr[n] = int(m.jnt_qposadr[j])
            self._dadr[n] = int(m.jnt_dofadr[j])

        self._act_names = [aname(a) for a in range(m.nu)]
        self._act_joint = [jname(int(m.actuator_trnid[a, 0])) for a in range(m.nu)]
        self._joint_to_act = {jn: a for a, jn in enumerate(self._act_joint)}
        missing = [n for n in OLI_JOINT_NAMES if n not in self._joint_to_act]
        if missing:
            raise RuntimeError(f"model has no actuator for joints: {missing}")

        self._canon_qadr = np.array([self._qadr[n] for n in OLI_JOINT_NAMES], dtype=int)
        self._canon_dadr = np.array([self._dadr[n] for n in OLI_JOINT_NAMES], dtype=int)
        self._canon_act = np.array([self._joint_to_act[n] for n in OLI_JOINT_NAMES], dtype=int)
        self._act_name_for_canonical = [self._act_names[a] for a in self._canon_act]

        self._foot_geoms = []
        for g in range(m.ngeom):
            bn = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, int(m.geom_bodyid[g])) or ""
            if "ankle_roll_link" in bn and m.geom_type[g] == mujoco.mjtGeom.mjGEOM_BOX:
                self._foot_geoms.append(g)
        if not self._foot_geoms:
            raise RuntimeError("no foot box geoms found in the model")

    # ------------------------------------------------------------------- pose
    def _apply_default_qpos(self, x: float, y: float, z: float) -> None:
        self.data.qpos[:] = self.model.qpos0
        self.data.qvel[:] = 0.0
        self.data.qpos[0:7] = (x, y, z, 1.0, 0.0, 0.0, 0.0)
        self.data.qpos[7:] = 0.0
        for name, value in DEFAULT_JOINT_POS.items():
            self.data.qpos[self._qadr[name]] = value
        self._mj.mj_forward(self.model, self.data)

    def _foot_min_z(self) -> float:
        m, d = self.model, self.data
        zmin = float("inf")
        for g in self._foot_geoms:
            rot = d.geom_xmat[g].reshape(3, 3)
            half = m.geom_size[g]
            zmin = min(zmin, float(d.geom_xpos[g][2] - np.abs(rot[2, :]) @ half))
        return zmin

    def _compute_base_offset(self) -> float:
        """Base z above the ground so the lowest foot corner sits on the ground."""
        self._apply_default_qpos(0.0, 0.0, 0.0)
        return -self._foot_min_z()

    def teleport_to(self, node: str) -> None:
        x, y, z = self.layout.nodes[node]
        ground = self.layout.ground_height(x, y)
        self._apply_default_qpos(x, y, ground + self._base_offset)
        self._current_node = node

    # --------------------------------------------------------------- interface
    def load_robot(self, urdf_path: str) -> None:  # noqa: ARG002 - MJCF is used
        self.urdf_path = urdf_path

    def load_scene(self, scene_config) -> None:
        node = scene_config if isinstance(scene_config, str) else scene_config.get("node", "start")
        self.teleport_to(node)

    def reset(self) -> RobotState:
        self.teleport_to(self._current_node)
        return self.get_state()

    def step(self, cmd: JointCommand) -> RobotState:
        if self.policy is not None:
            cmd = self.policy(self.get_state())
        pos = np.asarray(cmd.position if len(cmd.position) == len(OLI_JOINT_NAMES) else self._default_targets, float)
        kp = np.asarray(cmd.kp if len(cmd.kp) == len(OLI_JOINT_NAMES) else self._default_kp * self.kp_scale, float)
        kd = np.asarray(cmd.kd if len(cmd.kd) == len(OLI_JOINT_NAMES) else self._default_kd, float)
        ff = np.asarray(cmd.effort if len(cmd.effort) == len(OLI_JOINT_NAMES) else np.zeros(len(OLI_JOINT_NAMES)), float)
        self._apply_pd(pos, kp, kd, ff)
        self._mj.mj_step(self.model, self.data)
        return self.get_state()

    def get_state(self) -> RobotState:
        d = self.data
        pos = [float(d.qpos[a]) for a in self._canon_qadr]
        vel = [float(d.qvel[a]) for a in self._canon_dadr]
        eff = [float(d.actuator_force[self._canon_act[i]]) for i in range(len(OLI_JOINT_NAMES))]
        q = d.qpos[3:7]  # MuJoCo wxyz
        state = RobotState(
            joint=JointState(
                name=list(OLI_JOINT_NAMES), position=pos, velocity=vel, effort=eff,
                timestamp_ns=time.time_ns(),
            ),
            imu=IMUState(
                orientation_xyzw=(float(q[1]), float(q[2]), float(q[3]), float(q[0])),
                angular_velocity=tuple(float(v) for v in d.qvel[3:6]),
                linear_acceleration=tuple(float(v) for v in d.qacc[0:3]),
            ),
            base_pose=(
                float(d.qpos[0]), float(d.qpos[1]), float(d.qpos[2]),
                float(q[1]), float(q[2]), float(q[3]), float(q[0]),
            ),
            timestamp_ns=time.time_ns(),
        )
        return state

    def get_ground_truth(self) -> dict:
        x, y, z = self.layout.nodes[self._current_node]
        return {
            "time": float(self.data.time),
            "node": self._current_node,
            "ground_z": float(self.layout.ground_height(x, y)),
            "base_z": float(self.data.qpos[2]),
            "contacts": int(self.data.ncon),
        }

    def get_scene_graph(self) -> SceneGraph:
        objs = [
            DetectedObject(name=n, pose_xyz_rpy=(float(x), float(y), float(z), 0.0, 0.0, 0.0))
            for n, (x, y, z) in self.layout.nodes.items()
        ]
        return SceneGraph(objects=objs, timestamp_ns=time.time_ns())

    def close(self) -> None:
        if self._renderer is not None:
            try:
                self._renderer.close()
            except Exception:
                pass
            self._renderer = None

    # ------------------------------------------------------------------- PD
    def _apply_pd(self, pos: np.ndarray, kp: np.ndarray, kd: np.ndarray, ff: Optional[np.ndarray] = None) -> None:
        d = self.data
        if ff is None:
            ff = np.zeros(len(pos))
        pitch, _ = _quat_pitch_roll(d.qpos[3:7])
        wb = d.qvel[3:6]
        K, D = self.ankle_balance
        for i in range(len(pos)):
            q = d.qpos[self._canon_qadr[i]]
            qd = d.qvel[self._canon_dadr[i]]
            tau = kp[i] * (pos[i] - q) - kd[i] * qd + ff[i]
            if self.gravity_comp:
                tau += d.qfrc_bias[self._canon_dadr[i]]
            if K or D:
                name = OLI_JOINT_NAMES[i]
                if "ankle_pitch" in name:
                    tau += K * pitch + D * wb[1]
            a = self._canon_act[i]
            lo, hi = self.model.actuator_ctrlrange[a]
            d.ctrl[a] = float(np.clip(tau, lo, hi))

    # ------------------------------------------------------------- validation
    def static_check(self, node: str) -> dict:
        """Kinematic placement check (does not advance the simulation)."""
        self.teleport_to(node)
        d = self.data
        x, y, z = self.layout.nodes[node]
        ground = self.layout.ground_height(x, y)
        pitch, roll = _quat_pitch_roll(d.qpos[3:7])
        foot_min = self._foot_min_z()
        # support polygon bbox from foot box corners (xy)
        pts = []
        for g in self._foot_geoms:
            rot = d.geom_xmat[g].reshape(3, 3)
            half = self.model.geom_size[g]
            for sx in (-1, 1):
                for sy in (-1, 1):
                    p = d.geom_xpos[g] + rot @ np.array([sx * half[0], sy * half[1], 0.0])
                    pts.append(p[:2])
        pts = np.array(pts)
        com = d.subtree_com[self._base_body][:2]
        in_support = bool(
            pts[:, 0].min() <= com[0] <= pts[:, 0].max() and pts[:, 1].min() <= com[1] <= pts[:, 1].max()
        )
        return {
            "node": node,
            "base_xyz": [float(v) for v in d.qpos[0:3]],
            "ground_z": float(ground),
            "base_height_err": float(d.qpos[2] - (ground + self._base_offset)),
            "foot_clearance": float(foot_min - ground),
            "tilt_deg": float(math.degrees(max(abs(pitch), abs(roll)))),
            "contacts": int(d.ncon),
            "com_xy": [float(com[0]), float(com[1])],
            "com_in_support": in_support,
        }

    def stand_test(self, node: str = "start", seconds: float = 3.0) -> dict:
        """PD hold at ``node``; informational dynamic smoke test (no balance policy)."""
        self.teleport_to(node)
        x, y, z = self.layout.nodes[node]
        ground = self.layout.ground_height(x, y)
        targets = self._default_targets
        kp = self._default_kp * self.kp_scale
        kd = self._default_kd
        nsteps = int(seconds / self.model.opt.timestep)
        fall_t = None
        min_z = float("inf")
        for i in range(nsteps):
            self._apply_pd(targets, kp, kd)
            self._mj.mj_step(self.model, self.data)
            min_z = min(min_z, float(self.data.qpos[2]))
            pitch, roll = _quat_pitch_roll(self.data.qpos[3:7])
            if self.data.qpos[2] - ground < 0.35 or max(abs(pitch), abs(roll)) > math.radians(45.0):
                fall_t = (i + 1) * self.model.opt.timestep
                break
        pitch, roll = _quat_pitch_roll(self.data.qpos[3:7])
        return {
            "node": node,
            "duration_s": float(seconds),
            "fall_time_s": None if fall_t is None else float(fall_t),
            "survived": fall_t is None,
            "final_base_z": float(self.data.qpos[2]),
            "min_base_z": float(min_z),
            "final_pitch_deg": float(math.degrees(pitch)),
            "final_roll_deg": float(math.degrees(roll)),
            "kp_scale": float(self.kp_scale),
            "ankle_balance": list(self.ankle_balance),
        }

    # --------------------------------------------------------------- rendering
    def render(self, width: int = 960, height: int = 540, *,
               lookat=(8.0, 8.0, 1.0), distance: float = 22.0,
               azimuth: float = 135.0, elevation: float = -35.0) -> np.ndarray:
        """Off-screen RGB image (H, W, 3), MuJoCo camera convention."""
        mujoco = self._mj
        if self._renderer is None:
            self._renderer = mujoco.Renderer(self.model, height=height, width=width)
        cam = mujoco.MjvCamera()
        cam.lookat[:] = lookat
        cam.distance = distance
        cam.azimuth = azimuth
        cam.elevation = elevation
        self._renderer.update_scene(self.data, camera=cam)
        return self._renderer.render()


__all__ = ["MuJoCoFactorySim"]
