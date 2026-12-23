"""Full-body Oli + dexterous-hand MuJoCo environment (local PPO training).

Two tasks are provided:

* ``walk``  — full-body walking with a forward velocity command (A1).
* ``reach`` — full-body standing + right index fingertip reaching a random target (B1).

The action space is the 53 effective joints (31 body + 22 hand).  The
observation is state-based (no camera): angular/linear base velocity,
projected gravity, command, joint positions/velocities, previous action,
target / end-effector position in the base frame and (for walking) a gait
clock.  No demonstrations are used; learning is pure PPO.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from common.logging import setup_logger
from common.platform import RobotSpec, TaskSpec
from model_training.envs.base_env import BaseEnv
from simulation.factory.hand_robot import (
    ACTIVE_JOINT_NAMES,
    ROBOT_SPEC,
    TASK_SPECS,
    build_hand_xml,
)

_log = setup_logger("factory_hand_env")

try:
    import mujoco
except ImportError:  # pragma: no cover
    mujoco = None


class FactoryHandEnv(BaseEnv):
    """Vectorized (sequential) MuJoCo env for the full-body hand model."""

    def __init__(
        self,
        task: str = "walk",
        num_envs: int = 4,
        *,
        seed: int = 0,
        physics_dt: float = 0.001,
        control_dt: float = 0.02,
        max_steps: Optional[int] = None,
        include_props: bool = False,  # reserved; hand scene has no kit props
        robot_spec: Optional[RobotSpec] = None,
        task_spec: Optional[TaskSpec] = None,
    ):
        if mujoco is None:
            raise ImportError("mujoco is required: pip install mujoco")
        if task not in ("walk", "reach"):
            raise ValueError(f"unknown task: {task!r} (expected 'walk' or 'reach')")
        super().__init__({"task": task})
        self.task = task
        self.robot_spec = (robot_spec or ROBOT_SPEC).validate()
        self.task_spec = (task_spec or TASK_SPECS[task]).validate()
        if tuple(self.robot_spec.joint_names) != tuple(ACTIVE_JOINT_NAMES):
            raise ValueError("FactoryHandEnv requires the Oli-hand joint order")
        if self.task_spec.robot_id and self.task_spec.robot_id != self.robot_spec.robot_id:
            raise ValueError("task_spec.robot_id does not match robot_spec.robot_id")
        self.num_envs = int(num_envs)
        self.physics_dt = float(physics_dt)
        self.control_dt = float(control_dt)
        self.substeps = max(1, int(round(self.control_dt / self.physics_dt)))
        self.max_steps = int(max_steps if max_steps is not None else self.task_spec.max_steps)
        self.rng = np.random.default_rng(seed)

        self.model = mujoco.MjModel.from_xml_string(build_hand_xml())
        self.model.opt.timestep = self.physics_dt
        # Keep the solver modest for local CPU training.
        self.model.opt.iterations = 30
        self.data = [mujoco.MjData(self.model) for _ in range(self.num_envs)]

        self._build_index()
        if self.robot_spec.observation_dim is not None and self.robot_spec.observation_dim != 181:
            raise ValueError("FactoryHandEnv currently implements the 181-dim observation")
        self.num_obs = 181
        self.num_actions = len(ACTIVE_JOINT_NAMES)
        self._default = np.asarray(self.robot_spec.default_joint_positions, dtype=np.float64)
        self._action_scale = np.asarray(self.robot_spec.action_scale, dtype=np.float64)
        self._kp = np.asarray(self.robot_spec.kp, dtype=np.float64)
        self._kd = np.asarray(self.robot_spec.kd, dtype=np.float64)
        self._effort = np.asarray(self.robot_spec.effort_limits, dtype=np.float64)
        self.backend_name = "mujoco"
        self._leg_slice = slice(0, 12)  # left leg 6 + right leg 6

        self._last_action = np.zeros((self.num_envs, self.num_actions), dtype=np.float64)
        self._prev_action = np.zeros_like(self._last_action)
        self._episode_steps = np.zeros(self.num_envs, dtype=np.int64)
        self._command = np.zeros((self.num_envs, 3), dtype=np.float64)
        self._target_world = np.zeros((self.num_envs, 3), dtype=np.float64)
        self._start_xy = np.zeros((self.num_envs, 2), dtype=np.float64)
        self._done_last = np.zeros(self.num_envs, dtype=bool)

        self.reset()

    # ------------------------------------------------------------------ setup
    def _build_index(self) -> None:
        m = self.model
        self._qadr = {mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j): int(m.jnt_qposadr[j]) for j in range(m.njnt)}
        self._dadr = {mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j): int(m.jnt_dofadr[j]) for j in range(m.njnt)}
        self._joint_to_act = {}
        for a in range(m.nu):
            jn = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, int(m.actuator_trnid[a, 0]))
            self._joint_to_act[jn] = a
        missing = [n for n in ACTIVE_JOINT_NAMES if n not in self._joint_to_act]
        if missing:
            raise RuntimeError(f"no actuator for joints: {missing}")
        self._qidx = np.array([self._qadr[n] for n in ACTIVE_JOINT_NAMES], dtype=int)
        self._didx = np.array([self._dadr[n] for n in ACTIVE_JOINT_NAMES], dtype=int)
        self._aidx = np.array([self._joint_to_act[n] for n in ACTIVE_JOINT_NAMES], dtype=int)
        self._tip_aidx = np.array([a for a in range(m.nu) if a not in set(self._aidx.tolist())], dtype=int)
        # Small rotor armature keeps the direct-torque PD stable at 1 ms,
        # especially for the very light finger links.
        self.model.dof_armature[self._didx] = np.maximum(self.model.dof_armature[self._didx], 0.01)
        # The dummy *_tip joints have range 0..0 and zero armature; give them a
        # tiny armature so the solver does not report QACC NaN on contact.
        tip_dofs = []
        for a in self._tip_aidx:
            j = int(m.actuator_trnid[a, 0])
            tip_dofs.append(int(m.jnt_dofadr[j]))
        self.model.dof_armature[np.array(tip_dofs, dtype=int)] = 1e-3
        self._base_body = m.body("base_link").id
        self._right_tip_body = m.body("right_index_tip").id

    # ------------------------------------------------------------------ reset
    def _reset_env(self, i: int) -> None:
        d = self.data[i]
        d.qpos[:] = self.model.qpos0
        d.qvel[:] = 0.0
        d.qpos[0:7] = (0.0, 0.0, 0.90, 1.0, 0.0, 0.0, 0.0)  # base x,y,z + wxyz
        d.qpos[self._qidx] = self._default
        mujoco.mj_forward(self.model, d)
        self._last_action[i] = 0.0
        self._prev_action[i] = 0.0
        self._episode_steps[i] = 0
        self._start_xy[i] = d.qpos[0:2]
        if self.task == "walk":
            self._command[i] = (1.0, 0.0, 0.0)
            self._target_world[i] = 0.0
        else:
            self._command[i] = (0.0, 0.0, 0.0)
            # reachable workspace of the right hand, in the base frame at the start pose
            self._target_world[i] = (
                self.rng.uniform(0.25, 0.55) + d.qpos[0],
                self.rng.uniform(-0.35, 0.05) + d.qpos[1],
                self.rng.uniform(0.85, 1.35),
            )

    def reset(self, env_ids=None):
        ids = range(self.num_envs) if env_ids is None else list(env_ids)
        for i in ids:
            self._reset_env(i)
        obs = np.stack([self._obs(i) for i in range(self.num_envs)]).astype(np.float32)
        return obs, {}

    # --------------------------------------------------------------- dynamics
    def _apply_action(self, i: int, action: np.ndarray) -> None:
        d = self.data[i]
        a = np.clip(action, -1.0, 1.0)
        targets = self._default + self._action_scale * a
        for _ in range(self.substeps):
            q = d.qpos[self._qidx]
            qd = d.qvel[self._didx]
            tau = self._kp * (targets - q) - self._kd * qd
            tau = np.clip(tau, -self._effort, self._effort)
            d.ctrl[self._aidx] = tau
            d.ctrl[self._tip_aidx] = 0.0
            mujoco.mj_step(self.model, d)
        mujoco.mj_forward(self.model, d)
        self._prev_action[i] = self._last_action[i]
        self._last_action[i] = a

    # ------------------------------------------------------------ observation
    def _base_kinematics(self, i: int):
        d = self.data[i]
        R = d.xmat[self._base_body].reshape(3, 3)
        vel = np.zeros(6)
        mujoco.mj_objectVelocity(self.model, d, mujoco.mjtObj.mjOBJ_BODY, self._base_body, vel, 1)
        ang_vel, lin_vel = vel[:3], vel[3:6]
        proj_grav = R.T @ np.array([0.0, 0.0, -1.0])
        return R, ang_vel, lin_vel, proj_grav

    def _obs(self, i: int) -> np.ndarray:
        d = self.data[i]
        R, ang_vel, lin_vel, proj_grav = self._base_kinematics(i)
        base_pos = d.qpos[0:3]
        target_rel = R.T @ (self._target_world[i] - base_pos) if self.task == "reach" else np.zeros(3)
        eef_world = d.xpos[self._right_tip_body]
        eef_rel = R.T @ (eef_world - base_pos)
        q = d.qpos[self._qidx] - self._default
        qd = d.qvel[self._didx]
        if self.task == "walk":
            t = (self._episode_steps[i] * self.control_dt) % 0.8
            phase = t / 0.8
            gait = np.array([
                math.sin(2 * math.pi * phase), math.sin(2 * math.pi * ((phase + 0.5) % 1.0)),
                math.cos(2 * math.pi * phase), math.cos(2 * math.pi * ((phase + 0.5) % 1.0)),
            ])
        else:
            gait = np.zeros(4)
        obs = np.concatenate([
            ang_vel * 0.25, lin_vel * 0.5, proj_grav, self._command[i],
            q, qd * 0.1, self._last_action[i], target_rel, eef_rel, gait,
        ])
        return np.clip(obs, -10.0, 10.0)

    # ---------------------------------------------------------------- reward
    def _reward_and_done(self, i: int, action: np.ndarray) -> tuple[float, bool, dict]:
        d = self.data[i]
        R, ang_vel, lin_vel, proj_grav = self._base_kinematics(i)
        base = d.qpos[0:3]
        upright = float(-proj_grav[2])  # 1.0 when the base is upright
        fallen = bool(base[2] < 0.45 or upright < 0.3)
        if self.task == "walk":
            cmd = float(self._command[i, 0])
            vx = float(lin_vel[0])
            r = 1.5 * math.exp(-((vx - cmd) ** 2) / 0.25) + 0.6 * upright + 0.2
            r -= 0.5 * lin_vel[1] ** 2 + 0.05 * ang_vel[2] ** 2
            r -= 0.5 * max(0.0, 0.75 - base[2])
            r -= 0.002 * float(np.sum(d.qvel[self._didx] ** 2))
            r -= 0.001 * float(np.sum(action ** 2))
            r -= 0.001 * float(np.sum((action - self._prev_action[i]) ** 2))
            r -= 0.002 * float(np.sum(d.qpos[self._qidx][31:] ** 2))  # keep fingers relaxed
            info = {"success": False, "distance": 0.0}
        else:
            eef_world = d.xpos[self._right_tip_body]
            dist = float(np.linalg.norm(eef_world - self._target_world[i]))
            r = -dist + 0.6 * upright + 0.1 + (1.0 if dist < 0.05 else 0.0)
            r -= 0.5 * float(np.sum((base[:2] - self._start_xy[i]) ** 2))
            r -= 0.1 * float(np.sum(lin_vel[:2] ** 2))
            r -= 0.5 * max(0.0, 0.75 - base[2])
            r -= 0.002 * float(np.sum(d.qvel[self._didx] ** 2))
            r -= 0.001 * float(np.sum(action ** 2))
            r -= 0.001 * float(np.sum((action - self._prev_action[i]) ** 2))
            # keep the legs close to the standing pose while manipulating
            r -= 0.002 * float(np.sum((d.qpos[self._qidx][self._leg_slice] -
                                      self._default[self._leg_slice]) ** 2))
            info = {"success": bool(dist < 0.05), "distance": dist}
        self._episode_steps[i] += 1
        timeout = bool(self._episode_steps[i] >= self.max_steps)
        return float(r), bool(fallen or timeout), info

    def step(self, actions):
        actions = np.asarray(actions, dtype=np.float64)
        if actions.shape != (self.num_envs, self.num_actions):
            raise ValueError(f"actions shape {actions.shape} != {(self.num_envs, self.num_actions)}")
        obs = np.zeros((self.num_envs, self.num_obs), dtype=np.float32)
        rewards = np.zeros(self.num_envs, dtype=np.float32)
        dones = np.zeros(self.num_envs, dtype=bool)
        infos = []
        for i in range(self.num_envs):
            a = np.clip(actions[i], -1.0, 1.0)
            self._apply_action(i, a)
            r, done, info = self._reward_and_done(i, a)
            rewards[i] = r
            dones[i] = done
            infos.append(info)
            if done:
                self._reset_env(i)
            obs[i] = self._obs(i)
        return obs, rewards, dones, {"env_infos": infos}

    # --------------------------------------------------------------- spaces
    @property
    def observation_space(self):
        return (self.num_obs,)

    @property
    def action_space(self):
        return (self.num_actions,)

    def close(self) -> None:
        pass


__all__ = ["FactoryHandEnv"]
