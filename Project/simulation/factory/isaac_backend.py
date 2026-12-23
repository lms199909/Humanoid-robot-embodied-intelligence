"""Isaac-side helpers shared by isaac_view.py and the factory bench. Import only after the app is launched."""
from __future__ import annotations

import os

import isaaclab.sim as sim_utils
from isaaclab.terrains import SubTerrainBaseCfg, TerrainGeneratorCfg
from isaaclab.utils import configclass
from isaaclab_tasks.utils import get_checkpoint_path

from legged_lab.envs import *  # noqa: F401, F403
from legged_lab.utils import task_registry
from legged_lab.utils.cli_args import update_rsl_rl_cfg
from rsl_rl.runners import DWAQOnPolicyRunner

from . import layout as factory_layout
from .layout import FactoryLayout
from .scenery import CONCRETE


@configclass
class FactoryTerrainCfg(SubTerrainBaseCfg):
    function = factory_layout.factory_terrain
    step_height: float = 0.15
    n_steps: int = 5
    step_width: float = 0.30
    ramp_slope_deg: float = 12.0


def build_cfgs(args, layout: FactoryLayout):
    """Env/agent cfgs: factory terrain, no noise/pushes, commands fully controlled by the caller."""
    env_cfg, agent_cfg = task_registry.get_cfgs(args.task)
    env_cfg.noise.add_noise = False
    ev = env_cfg.domain_rand.events
    ev.push_robot = None
    if not getattr(args, "domain_rand", False):
        ev.add_base_mass.params["mass_distribution_params"] = (0.0, 0.0)
        ev.physics_material.params["static_friction_range"] = (0.8, 0.8)
        ev.physics_material.params["dynamic_friction_range"] = (0.6, 0.6)
        if getattr(ev, "randomize_actuator_gains", None) is not None:
            ev.randomize_actuator_gains.params["stiffness_distribution_params"] = (1.0, 1.0)
            ev.randomize_actuator_gains.params["damping_distribution_params"] = (1.0, 1.0)
    ev.reset_base.params["pose_range"] = {"x": (0.0, 0.0), "y": (0.0, 0.0), "yaw": (0.0, 0.0)}
    ev.reset_base.params["velocity_range"] = {k: (0.0, 0.0) for k in ("x", "y", "z", "roll", "pitch", "yaw")}
    ev.reset_robot_joints.params["position_range"] = (1.0, 1.0)

    c = env_cfg.commands
    c.resampling_time_range = (1e6, 1e6)
    c.rel_standing_envs = 0.0
    c.rel_heading_envs = 0.0
    c.heading_command = False
    c.debug_vis = False
    c.ranges.lin_vel_x = (0.0, 0.0)
    c.ranges.lin_vel_y = (0.0, 0.0)
    c.ranges.ang_vel_z = (0.0, 0.0)

    env_cfg.scene.terrain_type = "generator"
    env_cfg.scene.terrain_generator = TerrainGeneratorCfg(
        curriculum=False, size=(layout.size, layout.size), border_width=5.0, num_rows=1, num_cols=1,
        horizontal_scale=0.1, vertical_scale=0.005, slope_threshold=0.75, use_cache=False,
        difficulty_range=(1.0, 1.0),
        sub_terrains={"factory": FactoryTerrainCfg(
            proportion=1.0, step_height=layout.step_height, n_steps=layout.n_steps,
            step_width=layout.step_width, ramp_slope_deg=layout.ramp_slope_deg)},
    )
    env_cfg.scene.max_init_terrain_level = 0
    env_cfg.scene.terrain_visual_material = sim_utils.PreviewSurfaceCfg(diffuse_color=CONCRETE, roughness=0.9)
    env_cfg.scene.height_scanner.drift_range = (0.0, 0.0)
    env_cfg.scene.max_episode_length_s = 1e6
    env_cfg.scene.num_envs = args.num_envs
    agent_cfg = update_rsl_rl_cfg(agent_cfg, args)
    env_cfg.scene.seed = args.seed
    return env_cfg, agent_cfg


def make_env_and_policy(args, layout: FactoryLayout):
    env_cfg, agent_cfg = build_cfgs(args, layout)
    env = task_registry.get_task_class(args.task)(env_cfg, True)
    log_root = os.path.abspath(os.path.join("logs", agent_cfg.experiment_name))
    resume_path = get_checkpoint_path(log_root, agent_cfg.load_run, agent_cfg.load_checkpoint)
    runner = DWAQOnPolicyRunner(env, agent_cfg.to_dict(), log_dir=None, device=agent_cfg.device)
    runner.load(resume_path, load_optimizer=False)
    runner.eval_mode()

    def policy(obs, hist):
        return runner.alg.policy.act_inference(obs, hist.to(env.device))

    return env, policy, resume_path


def resolve_payload_bodies(robot, mode: str):
    candidates = {
        "hands": [[".*_wrist_yaw_link"], [".*_rubber_hand"], [".*_wrist.*_link"], [".*_elbow_link"]],
        "torso": [["torso_link"], [".*torso.*"]],
        "hug": [["torso_link"], [".*torso.*"]],
    }[mode]
    for keys in candidates:
        try:
            ids, names = robot.find_bodies(keys)
        except ValueError:
            continue
        if ids:
            return list(ids), list(names)
    raise RuntimeError(f"no payload bodies found for mode {mode!r}; bodies: {robot.body_names}")


class Backend:
    """Isaac-side backend used by ``isaac_view.py`` (teleport / reset helper).

    ``factory_view.py`` constructs it as ``Backend(env, policy, layout, [0], 0.0, 0.0)``:
    env_ids, lin_vel_x, ang_vel_z.  Only ``_teleport`` is required for the view script;
    route execution can reuse the same helper.
    """

    BASE_HEIGHT = 0.9

    def __init__(self, env, policy, layout: FactoryLayout, env_ids=None, lin_vel_x: float = 0.0, ang_vel_z: float = 0.0):
        import torch

        self.env = env
        self.policy = policy
        self.layout = layout
        self.env_ids = list(env_ids) if env_ids is not None else [0]
        self.lin_vel_x = float(lin_vel_x)
        self.ang_vel_z = float(ang_vel_z)
        self.device = env.device
        self._torch = torch

    def _teleport(self, i: int, node: str) -> None:
        """Put env ``i`` at a layout node (base height = node z + 0.9 m)."""
        torch = self._torch
        x, y, z = self.layout.nodes[node]
        ids = torch.tensor([i], device=self.device, dtype=torch.long)
        pose = torch.tensor([[x, y, z + self.BASE_HEIGHT, 1.0, 0.0, 0.0, 0.0]], device=self.device, dtype=torch.float32)
        robot = self.env.robot
        robot.write_root_pose_to_sim(pose, env_ids=ids)
        robot.write_root_velocity_to_sim(torch.zeros((1, 6), device=self.device), env_ids=ids)
        try:
            q = robot.data.default_joint_pos[i : i + 1].to(self.device)
            robot.write_joint_state_to_sim(q, torch.zeros_like(q), env_ids=ids)
        except Exception:
            pass
        self.env.sim.forward()

    def step(self, actions=None):
        """One env step; if actions is None, use the loaded policy."""
        if actions is None:
            obs, _ = self.env.get_observations()
            extras = self.env.extras
            actions = self.policy(obs, extras["observations"]["obs_hist"])
        return self.env.step(actions)
