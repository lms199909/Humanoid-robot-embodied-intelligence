"""Platform-level contracts shared by simulation, training and evaluation.

These lightweight dataclasses are the first layer of the lab platform:
robot metadata, task metadata, evaluation protocol, episode records and
backend descriptors.  They intentionally have no dependency on Isaac Sim or
MuJoCo so they can be imported by any task or backend.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Mapping

PLATFORM_VERSION = "0.1.0"


@dataclass(frozen=True)
class RobotSpec:
    """Immutable description of the action/state interface of a robot."""

    robot_id: str
    display_name: str
    joint_names: tuple[str, ...]
    default_joint_positions: tuple[float, ...]
    action_scale: tuple[float, ...]
    effort_limits: tuple[float, ...]
    kp: tuple[float, ...]
    kd: tuple[float, ...]
    control_dt: float = 0.02
    observation_dim: int | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def num_joints(self) -> int:
        return len(self.joint_names)

    def validate(self) -> "RobotSpec":
        n = len(self.joint_names)
        if n == 0:
            raise ValueError("robot must have at least one joint")
        if len(set(self.joint_names)) != n:
            raise ValueError("joint_names must be unique")
        for key in ("default_joint_positions", "action_scale", "effort_limits", "kp", "kd"):
            if len(getattr(self, key)) != n:
                raise ValueError(f"{key} has length {len(getattr(self, key))}, expected {n}")
        if self.control_dt <= 0:
            raise ValueError("control_dt must be positive")
        if any(v < 0 for v in self.effort_limits) or any(v < 0 for v in self.action_scale):
            raise ValueError("effort_limits and action_scale must be non-negative")
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TaskSpec:
    """Task metadata used by environments, evaluators and loggers."""

    task_id: str
    display_name: str
    description: str = ""
    robot_id: str = ""
    max_steps: int = 500
    control_dt: float = 0.02
    success_metric: str = "success"
    success_threshold: float | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def validate(self) -> "TaskSpec":
        if not self.task_id:
            raise ValueError("task_id is required")
        if self.max_steps <= 0:
            raise ValueError("max_steps must be positive")
        if self.control_dt <= 0:
            raise ValueError("control_dt must be positive")
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EvalProtocol:
    """How to decide whether a task was solved and how many trials to run."""

    protocol_id: str
    task_id: str
    success_key: str = "success"
    seeds: tuple[int, ...] = (0,)
    episodes_per_seed: int = 10
    metrics: tuple[str, ...] = ("success_rate",)
    notes: str = ""

    def validate(self) -> "EvalProtocol":
        if not self.protocol_id or not self.task_id:
            raise ValueError("protocol_id and task_id are required")
        if not self.seeds:
            raise ValueError("at least one seed is required")
        if self.episodes_per_seed <= 0:
            raise ValueError("episodes_per_seed must be positive")
        if not self.metrics:
            raise ValueError("at least one metric is required")
        return self


@dataclass(frozen=True)
class BackendDescriptor:
    """A registered simulation backend entry point (lazy, optional deps)."""

    name: str
    runtime: str
    entrypoint: str
    required_packages: tuple[str, ...] = ()
    description: str = ""
    notes: str = ""


@dataclass
class EpisodeRecord:
    """Single evaluation/training episode record for the experience layer."""

    task_id: str
    robot_id: str
    backend: str
    seed: int
    steps: int
    total_reward: float
    success: bool
    metrics: dict[str, Any] = field(default_factory=dict)
    protocol_id: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EpisodeLogger:
    """Append-only JSONL experience logger (portable, dependency-free)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, record: EpisodeRecord) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]


__all__ = [
    "PLATFORM_VERSION",
    "RobotSpec",
    "TaskSpec",
    "EvalProtocol",
    "BackendDescriptor",
    "EpisodeRecord",
    "EpisodeLogger",
]
