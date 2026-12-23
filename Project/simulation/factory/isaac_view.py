"""Look at the factory scene in Isaac Sim (no tasks are run).

Loads the factory terrain, puts one standing G1 (frozen DWAQ policy, zero command) on every location
node for scale, adds visual-only furniture / object markers (no collision), then saves screenshots
from a few fixed viewpoints. With --keep_open (e.g. together with --livestream 2) the app keeps running
so the scene can be inspected interactively.

Usage (from TienKung-Lab/, with Project on PYTHONPATH):
  python -m simulation.factory.isaac_view --headless --step_height 0.15 \
      --load_run 2026-01-16_00-46-00 --checkpoint model_9999.pt --out_dir /root/gpufree-data/exp/factory_view
"""
import argparse
import os
import sys
from pathlib import Path

from isaaclab.app import AppLauncher

import legged_lab.utils.cli_args as cli_args  # isort: skip

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(__file__).resolve().parents[3]
PROJECT_ROOT = REPO_ROOT / "Project"
for _p in (str(PROJECT_ROOT), str(REPO_ROOT / "G1DWAQ_Lab-main" / "TienKung-Lab")):
    if _p not in sys.path:
        sys.path.append(_p)

parser = argparse.ArgumentParser()
parser.add_argument("--task", type=str, default="g1_dwaq")
parser.add_argument("--seed", type=int, default=0)
parser.add_argument("--step_height", type=float, default=0.15)
parser.add_argument("--n_steps", type=int, default=5)
parser.add_argument("--step_width", type=float, default=0.30)
parser.add_argument("--ramp_slope_deg", type=float, default=12.0)
parser.add_argument("--robots", choices=["all", "start"], default="all", help="one robot per node, or only at start")
parser.add_argument("--settle_s", type=float, default=3.0)
parser.add_argument("--resolution", type=int, nargs=2, default=[1600, 900])
parser.add_argument("--out_dir", type=str, default="logs/factory_view")
parser.add_argument("--keep_open", action="store_true", help="keep simulating after the screenshots")
parser.add_argument("--no_capture", action="store_true", help="skip the screenshots (GUI viewing)")
cli_args.add_rsl_rl_args(parser)
AppLauncher.add_app_launcher_args(parser)
args_cli, _ = parser.parse_known_args()
args_cli.enable_cameras = True  # needed for headless rendering

app_launcher = AppLauncher(args_cli)
simulation_app = app_launcher.app

import numpy as np  # noqa: E402
import torch  # noqa: E402

import isaaclab.sim as sim_utils  # noqa: E402

from .isaac_backend import Backend, make_env_and_policy  # noqa: E402
from .layout import FactoryLayout  # noqa: E402
from .scenery import check_clearance, prims  # noqa: E402

def spawn_props(layout: FactoryLayout, origin: np.ndarray) -> int:
    """Spawn the visual-only workshop dressing (factory_scenery.py); returns the number of prims."""
    items = prims(layout)
    for it in items:
        mat = sim_utils.PreviewSurfaceCfg(diffuse_color=tuple(it["rgb"]), roughness=it["rough"], metallic=it["metal"])
        if it["kind"] == "box":
            cfg = sim_utils.CuboidCfg(size=it["size"], visual_material=mat)
        else:
            cfg = sim_utils.CylinderCfg(radius=it["radius"], height=it["height"], axis="Z", visual_material=mat)
        cfg.func(f"/World/factory_props/{it['name']}", cfg,
                 translation=tuple(float(v) for v in origin + np.array(it["center"])), orientation=it["quat"])
    return len(items)


def tone_down_lights(dome: float = 350.0, distant: float = 1600.0) -> None:
    """The default sky/sun lights wash out the workshop colors; dim them (visual only)."""
    import omni.usd

    stage = omni.usd.get_context().get_stage()
    for path, value in (("/World/skyLight", dome), ("/World/light", distant)):
        prim = stage.GetPrimAtPath(path)
        if prim.IsValid() and prim.GetAttribute("inputs:intensity"):
            prim.GetAttribute("inputs:intensity").Set(value)


def capture(views: dict, origin: np.ndarray, out_dir: Path, sim, n_render: int = 40):
    """One replicator camera + rgb annotator per view; frames are produced by plain sim.render() calls
    (rep.orchestrator.step can block forever while the timeline is playing)."""
    import omni.replicator.core as rep
    from PIL import Image

    annots = {}
    for name, (eye, target) in views.items():
        cam = rep.create.camera(position=tuple(origin + np.array(eye)), look_at=tuple(origin + np.array(target)))
        rp = rep.create.render_product(cam, tuple(args_cli.resolution))
        a = rep.AnnotatorRegistry.get_annotator("rgb")
        a.attach(rp)
        annots[name] = a
    print(f"[VIEW] rendering {n_render} frames for {len(annots)} cameras", flush=True)
    for _ in range(n_render):
        sim.render()
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, a in annots.items():
        data = np.asarray(a.get_data())
        if data.size == 0:
            print(f"[VIEW] empty image for {name}", flush=True)
            continue
        path = out_dir / f"{name}.png"
        Image.fromarray(data[..., :3].astype(np.uint8)).save(path)
        print(f"[VIEW] saved {path}", flush=True)


def main():
    layout = FactoryLayout(step_height=args_cli.step_height, n_steps=args_cli.n_steps,
                           step_width=args_cli.step_width, ramp_slope_deg=args_cli.ramp_slope_deg)
    nodes = list(layout.nodes) if args_cli.robots == "all" else ["start"]
    args_cli.num_envs = len(nodes)
    env, policy, resume_path = make_env_and_policy(args_cli, layout)
    print(f"[VIEW] policy {resume_path}")
    print(f"[VIEW] layout {layout.describe()}")
    backend = Backend(env, policy, layout, [0], 0.0, 0.0)
    origin = env.scene.env_origins[0].cpu().numpy()
    print(f"[VIEW] spawned {spawn_props(layout, origin)} visual props; "
          f"route clearance violations: {check_clearance(layout, prims(layout))}", flush=True)
    tone_down_lights()

    with torch.inference_mode():
        for i, node in enumerate(nodes):
            backend._teleport(i, node)
        obs, _ = env.get_observations()
        extras = env.extras
        env.command_generator.vel_command_b[:] = 0.0

        def step():
            nonlocal obs, extras
            env.command_generator.vel_command_b[:] = 0.0
            obs, _, dones, extras = env.step(policy(obs, extras["observations"]["obs_hist"]))
            return dones

        falls = 0
        for _ in range(int(args_cli.settle_s / env.step_dt)):
            falls += int(step().sum())
        print(f"[VIEW] robots fallen during settling: {falls}", flush=True)

        s, h = layout.size, layout.height
        views = {
            "overview": ((-3.0, -4.0, 9.0), (8.5, 7.0, 0.0)),
            "top_down": ((s / 2, s / 2, 24.0), (s / 2, s / 2 + 0.01, 0.0)),
            "stairs_ramp": ((2.0, 0.0, 2.2 + h), (8.5, 3.0, h / 2)),
            "work_area": ((1.0, 5.5, 3.5), (8.0, 12.0, 0.6)),
            "platform": ((15.5, 9.0, 3.0 + h), (9.0, 3.0, h)),
            "hero": ((14.5, -3.5, 4.0 + h), (6.0, 8.0, 0.6)),
            # perpendicular to the ramp / stairs axis (x), low elevation: the ramp profile shows its slope angle
            "ramp_side": ((5.0, -7.0, 3.0), (5.5, 3.0, 0.5)),
        }
        if not args_cli.no_capture:
            capture(views, origin, Path(args_cli.out_dir), env.sim)

        if args_cli.keep_open:
            eye, target = views["overview"]
            env.sim.set_camera_view(eye=tuple(origin + np.array(eye)), target=tuple(origin + np.array(target)))
            print("[VIEW] keep_open: simulating until the window is closed", flush=True)
            while simulation_app.is_running():
                step()
                env.sim.render()
    os._exit(0)


if __name__ == "__main__":
    main()
