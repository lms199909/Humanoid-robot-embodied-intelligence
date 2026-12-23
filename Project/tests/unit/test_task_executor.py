"""Task stack / plan validator / task executor (failure + replanning) tests."""
from __future__ import annotations

import pytest

from common.types import (
    FailureType,
    JointState,
    RobotState,
    Skill,
    SkillSequence,
    Trajectory,
)
from motion_control.control_node import ControlNode
from motion_control.feedback import FeedbackMonitor
from motion_control.skill_executor import SkillExecutor
from motion_control.task_executor import TaskExecutor
from task_planning.llm_client import LLMError
from task_planning.plan_validator import PlanValidator
from task_planning.replanner import Replanner
from task_planning.task_stack import TaskStack


class _FakeMPC:
    def plan(self, skill, state):
        return Trajectory(waypoints=[state.base_pose])


class _FailingLLM:
    def replan(self, failure, state):
        raise LLMError("mock")

    def understand_instruction(self, text):
        raise LLMError("mock")

    def decompose(self, goal, scene):
        raise LLMError("mock")

    def close(self):
        pass


def _executor(**kw):
    return TaskExecutor(skill_executor=SkillExecutor(mpc=_FakeMPC()), **kw)


def _state(z=1.0) -> RobotState:
    return RobotState(
        joint=JointState(position=[0.0] * 31, velocity=[0.0] * 31, effort=[0.0] * 31),
        base_pose=(0.0, 0.0, z, 0.0, 0.0, 0.0, 1.0),
    )


def test_task_stack_order_and_snapshot():
    stack = TaskStack()
    stack.push_sequence(SkillSequence(skills=[Skill("SK_STAND"), Skill("SK_WALK"), Skill("SK_GRASP")]))
    assert [f.skill.id for f in stack.frames] == ["SK_GRASP", "SK_WALK", "SK_STAND"]
    snap = stack.snapshot()
    assert stack.pop().skill.id == "SK_STAND"
    stack.restore(snap)
    assert [f.skill.id for f in stack.frames] == ["SK_GRASP", "SK_WALK", "SK_STAND"]


def test_plan_validator_rejects_bad_plans():
    v = PlanValidator()
    assert v.validate(SkillSequence(skills=[]))
    assert v.validate(SkillSequence(skills=[Skill("SK_UNKNOWN")]))
    assert v.validate(SkillSequence(skills=[Skill("SK_GRASP", {"force": -1})]))
    assert v.validate(SkillSequence(skills=[Skill("SK_REACH", {"target": [1, 2]})]))
    assert not v.validate(SkillSequence(skills=[
        Skill("SK_WALK", {"target": "shelf"}),
        Skill("SK_GRASP", {"force": 10}),
        Skill("SK_PLACE", {}),
    ]))


def test_executor_runs_sequence_in_order():
    ex = _executor()
    seq = SkillSequence(skills=[Skill("SK_STAND"), Skill("SK_WALK", {"target": "shelf"}), Skill("SK_GRASP")])
    assert ex.submit(seq) == []
    st = _state()
    _, status = ex.step(st)
    assert status.current_skill_id == "SK_STAND"
    assert ex.notify_success()
    _, status = ex.step(st)
    assert status.current_skill_id == "SK_WALK"
    assert ex.notify_success()
    _, status = ex.step(st)
    assert status.current_skill_id == "SK_GRASP"
    assert ex.notify_success()
    assert not ex.is_running
    assert ex.completed == 3
    assert ex.progress() == 1.0


def test_executor_replans_on_failure():
    replanner = Replanner(llm=_FailingLLM())  # LLM fails -> template fallback
    ex = _executor(replanner=replanner)
    assert ex.submit(SkillSequence(skills=[Skill("SK_WALK", {"target": "shelf"})])) == []
    st = _state()
    ex.step(st)
    assert ex.notify_failure(FailureType.F_GRASP, st)
    assert ex.replan_count == 1
    assert ex.failure_history[-1]["replan_used"] is True
    assert ex.stack.peek().skill.id == "SK_REACH"  # F_GRASP fallback: REACH + GRASP
    _, status = ex.step(st)
    assert status.current_skill_id == "SK_REACH"


def test_executor_retries_then_aborts():
    ex = _executor(replanner=None, max_retries=1)
    ex.submit(SkillSequence(skills=[Skill("SK_WALK", {"target": "shelf"})]))
    st = _state()
    ex.step(st)
    ex.notify_failure(FailureType.F_TIMEOUT, st)
    assert ex.stack.peek().retries == 1
    ex.step(st)
    ex.notify_failure(FailureType.F_TIMEOUT, st)
    assert ex.aborted
    assert not ex.is_running
    assert ex.failure_history[-1]["aborted"] is True


def test_executor_detects_feedback_failure():
    ex = _executor(feedback=FeedbackMonitor())
    ex.submit(SkillSequence(skills=[Skill("SK_STAND")]))
    _, status = ex.step(_state(z=0.1))
    assert status.failure == FailureType.F_STABILITY
    assert ex.failure_history[-1]["failure"] == FailureType.F_STABILITY


def test_executor_snapshot_restore():
    ex = _executor()
    ex.submit(SkillSequence(skills=[Skill("SK_STAND"), Skill("SK_WALK", {"target": "shelf"})]))
    ex.step(_state())
    snap = ex.snapshot()
    ex.reset()
    assert not ex.is_running
    ex.restore(snap)
    assert ex.is_running
    assert ex.current is not None and ex.current.skill.id == "SK_STAND"
    assert ex.stack.peek().skill.id == "SK_WALK"


def test_control_node_uses_task_stack():
    node = ControlNode(config={"robot": {"dof": 31}})
    errors = node.on_skill_sequence(SkillSequence(skills=[Skill("SK_STAND"), Skill("SK_WALK", {"target": "shelf"})]))
    assert errors == []
    status = node.step(_state())
    assert status.current_skill_id == "SK_STAND"
    assert status.task_id
    assert status.stack_depth == 1
    assert node.notify_skill_success() is True
    status = node.step(_state())
    assert status.current_skill_id == "SK_WALK"
