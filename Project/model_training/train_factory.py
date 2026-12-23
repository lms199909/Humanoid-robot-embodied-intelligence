"""Local MuJoCo PPO training entry for the full-body Oli + dexterous hand.

Examples (from ``Project/``)::

    python -m model_training.train_factory --task reach --num_envs 2 --total_timesteps 480
    python -m model_training.train_factory --task walk  --num_envs 2 --total_timesteps 480

This is a *local prototype* trainer: it uses the project's native PPO and
MuJoCo on CPU.  Run larger jobs on a GPU server later with the same env
interfaces.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

_THIS = Path(__file__).resolve()
_PROJECT = _THIS.parents[1]
if str(_PROJECT) not in sys.path:
    sys.path.insert(0, str(_PROJECT))

from common.platform import EpisodeLogger, EpisodeRecord


def evaluate(env, trainer, steps: int = 500, logger: EpisodeLogger | None = None,
             seed: int = 0) -> dict:
    """Short deterministic rollout for a smoke report."""
    import torch

    obs, _ = env.reset()
    total_r = 0.0
    completed = 0
    episode_successes = 0
    success_steps = 0
    dists = []
    n = env.num_envs
    ep_reward = np.zeros(n, dtype=np.float64)
    ep_steps = np.zeros(n, dtype=np.int64)
    ep_success = np.zeros(n, dtype=bool)
    ep_last_distance = np.full(n, np.nan)
    with torch.no_grad():
        for _ in range(steps):
            o = torch.as_tensor(obs, dtype=torch.float32, device=trainer.device)
            a = trainer.ac.forward_actor(o).cpu().numpy()
            obs, r, done, info = env.step(a)
            total_r += float(np.sum(r))
            infos = info.get("env_infos", [])
            for j in range(n):
                ep_reward[j] += float(r[j])
                ep_steps[j] += 1
                inf = infos[j] if j < len(infos) else {}
                if inf.get("success"):
                    success_steps += 1
                    ep_success[j] = True
                if "distance" in inf:
                    dists.append(float(inf["distance"]))
                    ep_last_distance[j] = float(inf["distance"])
            for j in np.where(np.asarray(done, dtype=bool))[0]:
                completed += 1
                episode_successes += int(bool(ep_success[j]))
                if logger is not None:
                    metrics = {}
                    if np.isfinite(ep_last_distance[j]):
                        metrics["last_distance"] = float(ep_last_distance[j])
                    logger.log(EpisodeRecord(
                        task_id=env.task_spec.task_id,
                        robot_id=env.robot_spec.robot_id,
                        backend=getattr(env, "backend_name", "mujoco"),
                        seed=int(seed),
                        steps=int(ep_steps[j]),
                        total_reward=float(ep_reward[j]),
                        success=bool(ep_success[j]),
                        metrics=metrics,
                        protocol_id="factory_eval",
                    ))
                ep_reward[j] = 0.0
                ep_steps[j] = 0
                ep_success[j] = False
                ep_last_distance[j] = np.nan
    return {
        "mean_step_reward": total_r / max(1, steps * env.num_envs),
        "episodes": completed,
        "success_rate": (episode_successes / completed) if completed else None,
        "success_steps": success_steps,
        "mean_distance": float(np.mean(dists)) if dists else None,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--task", choices=["walk", "reach"], required=True)
    p.add_argument("--num_envs", type=int, default=2)
    p.add_argument("--total_timesteps", type=int, default=480)
    p.add_argument("--num_steps_per_env", type=int, default=24)
    p.add_argument("--device", default="cpu")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", default=None)
    p.add_argument("--log_dir", default=None)
    p.add_argument("--eval_steps", type=int, default=500)
    args = p.parse_args(argv)

    from model_training.algorithms.ppo_native import PPONativeImpl
    from model_training.envs.factory_hand_env import FactoryHandEnv

    env = FactoryHandEnv(task=args.task, num_envs=args.num_envs, seed=args.seed)
    cfg = {
        "device": args.device,
        "ppo": {
            "total_timesteps": args.total_timesteps,
            "num_steps_per_env": args.num_steps_per_env,
            "learning_rate": 3e-4,
            "gamma": 0.99,
            "gae_lambda": 0.95,
            "clip_eps": 0.2,
            "entropy_coef": 0.005,
            "vf_coef": 0.5,
            "max_grad_norm": 0.5,
            "update_epochs": 4,
            "minibatch_size": 64,
        },
    }
    out = Path(args.out) if args.out else _PROJECT / "model_training" / "policies" / f"factory_hand_{args.task}.pt"
    out.parent.mkdir(parents=True, exist_ok=True)
    trainer = PPONativeImpl(env, cfg, log_dir=str(out.parent))
    print(f"[train] task={args.task} envs={args.num_envs} obs={env.num_obs} act={env.num_actions} "
          f"timesteps={args.total_timesteps}")
    trainer.train()
    trainer.save(str(out))
    print(f"[train] saved {out}")
    log_path = (Path(args.log_dir) / "episodes.jsonl") if args.log_dir else (out.parent / "episodes.jsonl")
    logger = EpisodeLogger(log_path)
    print("[eval]", evaluate(env, trainer, steps=args.eval_steps, logger=logger, seed=args.seed))
    print(f"[log] {log_path}")
    env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
