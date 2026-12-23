"""Lazy backend registry for the lab platform.

Both simulation paths are first-class and retained:

* MuJoCo: local CPU validation + full-body hand training env.
* Isaac Sim / Isaac Lab: reference training/visualisation path (requires the
  Isaac runtime and a supported GPU driver).

The registry only imports a backend when ``create_backend`` is called, so the
platform (and its tests) can run on machines without Isaac Sim installed.
"""
from __future__ import annotations

import importlib
import importlib.util
from typing import Any

from common.platform import BackendDescriptor

BACKENDS: dict[str, BackendDescriptor] = {
    "mujoco": BackendDescriptor(
        name="mujoco",
        runtime="mujoco",
        entrypoint="simulation.factory.mujoco_backend:MuJoCoFactorySim",
        required_packages=("mujoco",),
        description="Local MuJoCo factory scene backend (31-DoF Oli, MuJoCoFactorySim).",
        notes="Implements SimInterface; supports static checks, routes, PD stand test and rendering.",
    ),
    "mujoco_hand": BackendDescriptor(
        name="mujoco_hand",
        runtime="mujoco",
        entrypoint="model_training.envs.factory_hand_env:FactoryHandEnv",
        required_packages=("mujoco", "torch"),
        description="Full-body Oli + 22-DoF dexterous hand training env (A1 walk / B1 reach).",
        notes="State-based observation (181), 53 action joints, local PPO.",
    ),
    "isaac": BackendDescriptor(
        name="isaac",
        runtime="isaaclab",
        entrypoint="simulation.factory.isaac_backend:make_env_and_policy",
        required_packages=("isaaclab", "isaacsim", "rsl_rl"),
        description="Isaac Lab factory scene training/inference backend (Oli assets).",
        notes="Import only after the Isaac Sim app is launched; local Windows needs driver >=580.88.",
    ),
    "isaac_view": BackendDescriptor(
        name="isaac_view",
        runtime="isaacsim",
        entrypoint="simulation.factory.isaac_view:main",
        required_packages=("isaacsim", "isaaclab"),
        description="Isaac Sim factory scene viewer / screenshot entry.",
        notes="Run from G1DWAQ_Lab-main/TienKung-Lab with PYTHONPATH including Project.",
    ),
}


def list_backends() -> list[BackendDescriptor]:
    return list(BACKENDS.values())


def get_backend(name: str) -> BackendDescriptor:
    try:
        return BACKENDS[name]
    except KeyError as exc:
        raise KeyError(f"unknown backend {name!r}; choose from {sorted(BACKENDS)}") from exc


def missing_packages(name: str) -> list[str]:
    """Return importable-missing dependencies (does not launch the runtime)."""
    desc = get_backend(name)
    missing = []
    for pkg in desc.required_packages:
        if importlib.util.find_spec(pkg) is None:
            missing.append(pkg)
    return missing


def create_backend(name: str, **kwargs: Any) -> Any:
    """Instantiate a registered backend lazily.

    Isaac backends are intentionally not instantiable from a plain Python
    process: Isaac Sim must be launched first (SimulationApp).  Use the
    existing ``isaac_view`` entry or the Isaac Lab launcher for those.
    """
    desc = get_backend(name)
    missing = missing_packages(name)
    if missing:
        raise RuntimeError(f"backend {name!r} missing packages: {missing}")
    if name.startswith("isaac"):
        raise RuntimeError(
            f"backend {name!r} must be imported inside an Isaac Sim/Isaac Lab app; "
            f"entrypoint: {desc.entrypoint}"
        )
    module_name, _, attr = desc.entrypoint.partition(":")
    obj = getattr(importlib.import_module(module_name), attr)
    return obj(**kwargs)


def main() -> None:  # pragma: no cover - manual inspection
    for desc in list_backends():
        print(f"{desc.name:12s} runtime={desc.runtime:10s} missing={missing_packages(desc.name)} -> {desc.entrypoint}")


if __name__ == "__main__":  # pragma: no cover
    main()


__all__ = ["BACKENDS", "list_backends", "get_backend", "missing_packages", "create_backend"]
