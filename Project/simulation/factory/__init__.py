"""Factory scene package (symbolic layout + MuJoCo / Isaac backends).

Public entry points::

    from simulation.factory import FactoryLayout, build_scene_xml
    from simulation.factory.mujoco_backend import MuJoCoFactorySim

Run the local MuJoCo validation from ``Project/``::

    python -m simulation.factory.bench --mode all
"""
from __future__ import annotations

__all__ = [
    "FactoryLayout",
    "factory_terrain",
    "build_scene_xml",
    "MuJoCoFactorySim",
]


def __getattr__(name):
    # keep the package importable without mujoco/isaac installed
    if name in ("FactoryLayout", "factory_terrain"):
        from .layout import FactoryLayout, factory_terrain

        return {"FactoryLayout": FactoryLayout, "factory_terrain": factory_terrain}[name]
    if name == "build_scene_xml":
        from .mjcf import build_scene_xml

        return build_scene_xml
    if name == "MuJoCoFactorySim":
        from .mujoco_backend import MuJoCoFactorySim

        return MuJoCoFactorySim
    raise AttributeError(name)
