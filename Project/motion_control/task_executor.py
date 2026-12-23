"""Long-horizon task executor: TaskStack + SkillExecutor + failure/replan loop.

Flow per tick::

    stack.pop() -> SkillExecutor.start(skill)
    SkillExecutor.tick(state) -> Trajectory
    FeedbackMonitor / timeout -> failure?
        yes -> Replanner.replan() -> push recovery sequence on top of the stack
               (or retry the same skill, or abort after the retry/replan budget)
        no  -> success_predicate? -> pop current skill and continue

The executor is deliberately independent of ROS 2 / Isaac / MuJoCo.  A skill
finishes either through an external ``notify_success()`` (skill executor / test
caller) or through an optional ``success_predicate(frame, state)``.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from common.logging import setup_logger
from common.types import (
    ExecutionStatus,
    FailureType,
    RobotState,
    SkillSequence,
    Trajectory,
)
from task_planning.plan_validator import PlanValidator
from task_planning.replanner import Replanner
from task_planning.skill_library import SkillLibrary
from task_planning.task_stack import TaskFrame, TaskStack

from .skill_executor import SkillExecutor

_log = setup_logger("task_executor")


class TaskExecutor:
    def __init__(
        self,
        skill_executor: Optional[SkillExecutor] = None,
        replanner: Optional[Replanner] = None,
        feedback=None,
        skill_library: Optional[SkillLibrary] = None,
        validator: Optional[PlanValidator] = None,
        max_retries: int = 2,
        max_replans: int = 3,
        success_predicate: Optional[Callable[[TaskFrame, RobotState], bool]] = None,
    ) -> None:
        self.skill_executor = skill_executor or SkillExecutor()
        self.replanner = replanner
        self.feedback = feedback
        self.skills = skill_library or SkillLibrary()
        self.validator = validator or PlanValidator(self.skills)
        self.max_retries = int(max_retries)
        self.max_replans = int(max_replans)
        self.success_predicate = success_predicate

        self.stack = TaskStack()
        self.current: Optional[TaskFrame] = None
        self.task_id = ""
        self.replan_count = 0
        self.completed = 0
        self.failure_history: list[dict] = []
        self._scene = None
        self._last_state = RobotState()
        self._aborted = False
        self._abort_failure = ""

    # ---------------------------------------------------------------- submit
    def submit(self, sequence: SkillSequence, task_id: Optional[str] = None, *, replace: bool = True) -> list[str]:
        """Validate and push a plan; returns validation errors (empty = accepted)."""
        errors = self.validator.validate(sequence)
        if errors:
            _log.warning("plan rejected: %s", errors)
            return errors
        if replace:
            self.stack.clear()
            self.current = None
            self.skill_executor.reset()
            self.replan_count = 0
            self.completed = 0
            self.failure_history = []
        self.task_id = task_id or self.task_id or "task"
        self.stack.push_sequence(sequence, task_id=self.task_id, source="plan",
                                 max_retries=self.max_retries)
        self._aborted = False
        self._abort_failure = ""
        return []

    # ------------------------------------------------------------------- run
    def step(self, state: RobotState, scene=None) -> tuple[Trajectory, ExecutionStatus]:
        self._last_state = state
        if scene is not None:
            self._scene = scene
        status = ExecutionStatus(task_id=self.task_id, stack_depth=self.stack.depth,
                                 replans=self.replan_count)

        if self.current is None:
            if not self.stack:
                status.progress = 1.0 if self.completed else 0.0
                if self._aborted:
                    status.failure = self._abort_failure
                    status.error_msg = "task aborted"
                return Trajectory(), status
            self._start_next(state)

        frame = self.current
        if frame is None:  # defensive
            return Trajectory(), status

        if not self.skill_executor.is_running:
            self._start_next_skill_only(frame, state)
        traj = self.skill_executor.tick(state)

        failure = self._detect_failure(state)
        if failure:
            self._handle_failure(failure, state, self._scene)
            status.failure = failure
            status.error_msg = f"skill {frame.skill.id} failed: {failure}"
        elif self.success_predicate is not None and self.success_predicate(frame, state):
            self._finish_success()

        status.current_skill_id = frame.skill.id
        status.progress = self.progress()
        status.stack_depth = self.stack.depth
        status.replans = self.replan_count
        if self._aborted and not status.failure:
            status.failure = self._abort_failure
        return traj, status

    def _start_next(self, state: RobotState) -> Optional[TaskFrame]:
        frame = self.stack.pop()
        if frame is None:
            return None
        frame.status = "running"
        frame.started_at_ns = time.time_ns()
        self.current = frame
        if self.skill_executor.is_running:
            self.skill_executor.reset()
        self.skill_executor.start(frame.skill, state)
        return frame

    def _start_next_skill_only(self, frame: TaskFrame, state: RobotState) -> None:
        """Restored/current frame exists but the low-level state machine is idle."""
        frame.started_at_ns = frame.started_at_ns or time.time_ns()
        self.skill_executor.start(frame.skill, state)

    def _detect_failure(self, state: RobotState) -> str:
        frame = self.current
        if frame is None:
            return ""
        if self.feedback is not None and hasattr(self.feedback, "check_state"):
            failure = self.feedback.check_state(state)
            if failure:
                return failure
        try:
            timeout_s = self.skills.get(frame.skill.id).timeout_s
        except KeyError:
            return ""
        elapsed = (time.time_ns() - frame.started_at_ns) * 1e-9
        if timeout_s is not None and elapsed > timeout_s:
            return FailureType.F_TIMEOUT
        return ""

    # ------------------------------------------------------------- failure
    def _handle_failure(self, failure: str, state: RobotState, scene=None) -> None:
        frame = self.current
        self.current = None
        try:
            self.skill_executor.complete(False)
        except Exception:
            pass
        try:
            self.skill_executor.reset()
        except Exception:
            pass
        record = {
            "time_ns": time.time_ns(),
            "skill": frame.skill.id if frame else "",
            "failure": failure,
            "replan_used": False,
            "retry": False,
            "aborted": False,
        }
        if frame is not None:
            frame.status = "failed"
            record["retries"] = frame.retries
        self.failure_history.append(record)
        _log.warning("task failure: %s", record)

        # 1) ask the replanner (LLM or fallback templates)
        recovery: Optional[SkillSequence] = None
        if frame is not None and self.replanner is not None and self.replan_count < self.max_replans:
            try:
                seq = self.replanner.replan(failure, frame.skill.id, state, scene)
                errors = self.validator.validate(seq)
                if seq is not None and getattr(seq, "skills", None) and not errors:
                    recovery = seq
                    self.replan_count += 1
                else:
                    record["replan_errors"] = errors
            except Exception as exc:  # noqa: BLE001
                record["replan_error"] = f"{type(exc).__name__}: {exc}"

        if recovery is not None:
            self.stack.push_sequence(recovery, task_id=self.task_id, source="replan",
                                     max_retries=self.max_retries)
            record["replan_used"] = True
            record["replan"] = [s.id for s in recovery.skills]
            return

        # 2) retry the failed skill if it has retry budget
        if frame is not None and frame.retries < frame.max_retries:
            self.stack.push(
                frame.skill, task_id=frame.task_id or self.task_id, source="retry",
                retries=frame.retries + 1, max_retries=frame.max_retries, meta=frame.meta,
            )
            record["retry"] = True
            return

        # 3) give up
        self.stack.clear()
        self._aborted = True
        self._abort_failure = failure
        record["aborted"] = True

    def notify_success(self) -> bool:
        """Mark the currently running skill as successful (external verifier)."""
        if self.current is None:
            return False
        self._finish_success()
        return True

    def notify_failure(self, failure: str, state: Optional[RobotState] = None, scene=None) -> bool:
        """Inject a failure (e.g. from ControlNode's L2/L3 monitor)."""
        if self.current is None:
            return False
        self._handle_failure(failure, state or self._last_state, scene if scene is not None else self._scene)
        return True

    def _finish_success(self) -> None:
        frame = self.current
        if frame is not None:
            frame.status = "success"
            try:
                self.skill_executor.complete(True)
            except Exception:
                pass
            try:
                self.skill_executor.reset()
            except Exception:
                pass
            self.completed += 1
        self.current = None

    # -------------------------------------------------------------- helpers
    @property
    def is_running(self) -> bool:
        return self.current is not None or bool(self.stack)

    @property
    def aborted(self) -> bool:
        return self._aborted

    def progress(self) -> float:
        pending = self.stack.depth + (1 if self.current is not None else 0)
        total = self.completed + pending
        if total == 0:
            return 1.0 if self.completed else 0.0
        return min(1.0, self.completed / total)

    def reset(self) -> None:
        self.stack.clear()
        self.current = None
        self.skill_executor.reset()
        self.replan_count = 0
        self.completed = 0
        self.failure_history = []
        self._aborted = False
        self._abort_failure = ""

    def snapshot(self) -> dict:
        return {
            "task_id": self.task_id,
            "replan_count": self.replan_count,
            "completed": self.completed,
            "aborted": self._aborted,
            "abort_failure": self._abort_failure,
            "stack": self.stack.snapshot(),
            "current": self.current.to_dict() if self.current else None,
            "failure_history": list(self.failure_history),
        }

    def restore(self, snapshot: dict) -> None:
        self.stack.restore(snapshot.get("stack", []))
        current = snapshot.get("current")
        self.current = TaskFrame.from_dict(current) if current else None
        self.task_id = snapshot.get("task_id", "")
        self.replan_count = int(snapshot.get("replan_count", 0))
        self.completed = int(snapshot.get("completed", 0))
        self._aborted = bool(snapshot.get("aborted", False))
        self._abort_failure = snapshot.get("abort_failure", "")
        self.failure_history = list(snapshot.get("failure_history", []))
        self.skill_executor.reset()
        if self.current is not None:
            self.current.started_at_ns = time.time_ns()


__all__ = ["TaskExecutor"]
