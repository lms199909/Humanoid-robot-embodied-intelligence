"""Platform contracts: robot/task/eval metadata, episode log, backend registry."""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from common.platform import (
    EpisodeLogger,
    EpisodeRecord,
    EvalProtocol,
    PLATFORM_VERSION,
    RobotSpec,
    TaskSpec,
)
from simulation.factory.hand_robot import ROBOT_SPEC, TASK_SPECS

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_hand_robot_spec_is_53_joint_full_body_hand():
    spec = ROBOT_SPEC
    spec.validate()
    assert spec.robot_id == "oli_hand_53"
    assert spec.num_joints == 53
    assert len(spec.joint_names) == 53
    assert spec.observation_dim == 181
    assert spec.metadata["hand_dof"] == 22
    assert set(TASK_SPECS) == {"walk", "reach"}
    assert TASK_SPECS["reach"].success_threshold == 0.05


def test_spec_validation_rejects_mismatched_lengths():
    with pytest.raises(ValueError):
        RobotSpec(
            robot_id="bad", display_name="bad", joint_names=("a",),
            default_joint_positions=(0.0,), action_scale=(1.0, 1.0),
            effort_limits=(1.0,), kp=(1.0,), kd=(1.0,),
        ).validate()
    with pytest.raises(ValueError):
        TaskSpec(task_id="x", display_name="x", max_steps=0).validate()
    with pytest.raises(ValueError):
        EvalProtocol(protocol_id="p", task_id="x", seeds=()).validate()


def test_episode_logger_roundtrip():
    # Use a workspace-local file: the DSH sandbox temp directory is read-only
    # for pytest's tmp_path fixture.
    path = PROJECT_ROOT / f".episode_test_{uuid4().hex}.jsonl"
    logger = EpisodeLogger(path)
    try:
        rec = EpisodeRecord(
            task_id="factory_reach", robot_id="oli_hand_53", backend="mujoco",
            seed=0, steps=250, total_reward=-12.3, success=True,
            metrics={"last_distance": 0.03}, protocol_id="factory_eval",
        )
        logger.log(rec)
        rows = logger.load()
        assert len(rows) == 1
        assert rows[0]["task_id"] == "factory_reach"
        assert rows[0]["success"] is True
        assert rows[0]["metrics"]["last_distance"] == 0.03
        assert PLATFORM_VERSION
    finally:
        path.unlink(missing_ok=True)


def test_backend_registry_keeps_mujoco_and_isaac():
    from simulation.backends import get_backend, list_backends, missing_packages

    names = {b.name for b in list_backends()}
    assert {"mujoco", "mujoco_hand", "isaac", "isaac_view"} <= names
    for name in ("mujoco", "mujoco_hand", "isaac", "isaac_view"):
        desc = get_backend(name)
        module = desc.entrypoint.split(":", 1)[0]
        path = PROJECT_ROOT.joinpath(*module.split(".")).with_suffix(".py")
        assert path.exists(), f"module for backend {name} missing: {path}"
    # Never import/launch Isaac from a plain process.
    with pytest.raises(RuntimeError):
        from simulation.backends import create_backend
        create_backend("isaac")
    assert isinstance(missing_packages("mujoco"), list)
