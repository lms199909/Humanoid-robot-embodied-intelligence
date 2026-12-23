"""Task stack for long-horizon skill execution.

A stack (LIFO) of :class:`TaskFrame` gives us:

* push a whole ``SkillSequence`` in execution order (first skill on top),
* push a *recovery* sequence on top of the remaining plan after a failure,
* retry the current skill without losing the rest of the plan,
* snapshot/restore the execution context (JSON-serializable).

The stack is deliberately tiny and dependency-free; ``TaskExecutor`` in
``task_executor.py`` owns the execution / failure logic.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from common.types import Skill, SkillSequence


@dataclass
class TaskFrame:
    skill: Skill
    task_id: str = ""
    source: str = "plan"          # plan | replan | retry | user
    max_retries: int = 2
    retries: int = 0
    status: str = "pending"       # pending | running | success | failed
    started_at_ns: int = 0
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "skill": {"id": self.skill.id, "params": dict(self.skill.params or {})},
            "task_id": self.task_id,
            "source": self.source,
            "max_retries": self.max_retries,
            "retries": self.retries,
            "status": self.status,
            "started_at_ns": self.started_at_ns,
            "meta": dict(self.meta),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TaskFrame":
        skill = data.get("skill", {})
        return cls(
            skill=Skill(id=skill.get("id", ""), params=dict(skill.get("params", {}))),
            task_id=data.get("task_id", ""),
            source=data.get("source", "plan"),
            max_retries=int(data.get("max_retries", 2)),
            retries=int(data.get("retries", 0)),
            status=data.get("status", "pending"),
            started_at_ns=int(data.get("started_at_ns", 0)),
            meta=dict(data.get("meta", {})),
        )


class TaskStack:
    """LIFO stack of skills/tasks with snapshot support."""

    def __init__(self, max_depth: int = 64) -> None:
        self._frames: list[TaskFrame] = []
        self.max_depth = max_depth

    # ------------------------------------------------------------------ push
    def push(
        self,
        skill: Skill,
        *,
        task_id: str = "",
        source: str = "plan",
        retries: int = 0,
        max_retries: int = 2,
        meta: Optional[dict] = None,
    ) -> TaskFrame:
        if len(self._frames) >= self.max_depth:
            raise RuntimeError(f"task stack overflow ({self.max_depth})")
        frame = TaskFrame(
            skill=skill, task_id=task_id, source=source, max_retries=int(max_retries),
            retries=int(retries), status="pending", started_at_ns=0, meta=dict(meta or {}),
        )
        self._frames.append(frame)
        return frame

    def push_sequence(
        self,
        sequence: SkillSequence,
        *,
        task_id: str = "",
        source: str = "plan",
        max_retries: int = 2,
        meta: Optional[dict] = None,
    ) -> list[TaskFrame]:
        """Push ``sequence`` so that ``skills[0]`` is executed first."""
        frames = []
        for skill in reversed(list(sequence.skills)):
            frames.append(self.push(skill, task_id=task_id, source=source,
                                    max_retries=max_retries, meta=meta))
        return frames

    # ------------------------------------------------------------------- pop
    def pop(self) -> Optional[TaskFrame]:
        return self._frames.pop() if self._frames else None

    def peek(self) -> Optional[TaskFrame]:
        return self._frames[-1] if self._frames else None

    def replace_top(self, frame: TaskFrame) -> None:
        if not self._frames:
            raise IndexError("replace_top on empty stack")
        self._frames[-1] = frame

    def clear(self) -> None:
        self._frames.clear()

    # -------------------------------------------------------------- snapshot
    def snapshot(self) -> list[dict]:
        return [f.to_dict() for f in self._frames]

    def restore(self, frames: list[dict]) -> None:
        self._frames = [TaskFrame.from_dict(d) for d in frames]

    # --------------------------------------------------------------- helpers
    @property
    def frames(self) -> list[TaskFrame]:
        return list(self._frames)

    @property
    def depth(self) -> int:
        return len(self._frames)

    def __len__(self) -> int:
        return len(self._frames)

    def __bool__(self) -> bool:
        return bool(self._frames)

    def __repr__(self) -> str:
        return f"TaskStack({[f.skill.id for f in self._frames]})"


__all__ = ["TaskFrame", "TaskStack"]
