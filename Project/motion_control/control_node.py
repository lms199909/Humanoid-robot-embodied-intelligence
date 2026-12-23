"""动作执行 ROS 2 节点入口(完整实装)。

频率:MPC 100Hz / WBC 1kHz / 伺服 2kHz
"""
from __future__ import annotations
import time
from common.types import (
    SkillSequence, RobotState, Trajectory, JointCommand,
    ExecutionStatus, FailureType,
)
from common.logging import setup_logger
from .feedback import FeedbackMonitor
from .skill_executor import SkillExecutor
from .task_executor import TaskExecutor
from .mpc import MPCPlanner
from .wbc import WBCController
from .low_level_servo import LowLevelServo

_log = setup_logger("control_node")


class ControlNode:
    """动作执行节点。

    时序:
      tick_100hz:读 RobotState → executor.tick(state) → Trajectory
      tick_1khz:Trajectory + state → WBC → JointCommand
      tick_2khz:JointCommand → servo → Oli 电机
    """

    def __init__(self, config: dict | None = None, replanner=None):
        self.config = config or {}
        self.urdf_path = self.config.get("urdf_path", "")
        self.num_dof = int(self.config.get("robot", {}).get("dof", 31))

        self.mpc = MPCPlanner(urdf_path=self.urdf_path, config=self.config.get("mpc", {}))
        self.wbc = WBCController(urdf_path=self.urdf_path, config=self.config.get("wbc", {}))
        self.feedback = FeedbackMonitor(config=self.config.get("safety", {}))
        executor_cfg = self.config.get("executor", {})
        self.skill_executor = SkillExecutor(mpc=self.mpc, config=executor_cfg)
        # L2/L3 failures are detected in step() below and forwarded with
        # notify_failure(), so the task executor does not check feedback twice.
        self.task_executor = TaskExecutor(
            skill_executor=self.skill_executor,
            replanner=replanner,
            feedback=None,
            max_retries=int(executor_cfg.get("max_retries", 2)),
            max_replans=int(executor_cfg.get("max_replans", 3)),
        )
        self.executor = self.skill_executor  # backwards compatibility
        self.servo: LowLevelServo | None = None  # 部署时由外部注入

        # tick 频率
        self.mpc_freq_hz = int(self.config.get("mpc_freq_hz", 100))
        self.wbc_freq_hz = int(self.config.get("wbc_freq_hz", 1000))
        self.servo_freq_hz = int(self.config.get("servo_freq_hz", 2000))
        self.mpc_period_ns = int(1e9 / self.mpc_freq_hz)
        self.wbc_period_ns = int(1e9 / self.wbc_freq_hz)
        self.servo_period_ns = int(1e9 / self.servo_freq_hz)

        self._last_mpc_ns = 0
        self._last_wbc_ns = 0
        self._last_servo_ns = 0
        self._latest_traj: Trajectory | None = None
        self._latest_cmd: JointCommand | None = None

    def on_skill_sequence(self, seq: SkillSequence) -> list[str]:
        """收到新技能序列时校验并压入任务栈(按顺序执行)。"""
        if not seq.skills:
            return ["empty skill sequence"]
        errors = self.task_executor.submit(seq)
        if errors:
            _log.warning("skill sequence rejected: %s", errors)
        return errors

    def notify_skill_success(self) -> bool:
        """技能执行器判定当前技能完成时调用(由底层执行/仿真反馈触发)。"""
        return self.task_executor.notify_success()

    def step(self, state: RobotState) -> ExecutionStatus:
        """统一 step(从 ROS 节点定时器里调一次,内部按频率分摊)。"""
        now_ns = time.time_ns()
        status = ExecutionStatus()
        te = self.task_executor
        if te.is_running:
            status.task_id = te.task_id
            status.stack_depth = te.stack.depth
            status.replans = te.replan_count
            status.progress = te.progress()
            if te.current is not None:
                status.current_skill_id = te.current.skill.id
            elif te.stack:
                status.current_skill_id = te.stack.peek().skill.id
        elif self.skill_executor.current_skill:
            status.current_skill_id = self.skill_executor.current_skill.id

        # 1. MPC tick (task stack -> skill -> trajectory)
        if now_ns - self._last_mpc_ns >= self.mpc_period_ns:
            if self.task_executor.is_running:
                self._latest_traj, tstatus = self.task_executor.step(state)
                status.current_skill_id = tstatus.current_skill_id or status.current_skill_id
                status.progress = tstatus.progress
                status.failure = tstatus.failure
                status.error_msg = tstatus.error_msg
                status.task_id = tstatus.task_id
                status.stack_depth = tstatus.stack_depth
                status.replans = tstatus.replans
            elif self.skill_executor.is_running:
                self._latest_traj = self.skill_executor.tick(state)
            self._last_mpc_ns = now_ns

        # 2. WBC tick
        if now_ns - self._last_wbc_ns >= self.wbc_period_ns and self._latest_traj is not None:
            try:
                cmd = self.wbc.control(self._latest_traj, state)
            except Exception as e:
                _log.warning(f"WBC failed: {e}, using zero cmd")
                cmd = JointCommand(position=[0.0] * self.num_dof,
                                   velocity=[0.0] * self.num_dof,
                                   effort=[0.0] * self.num_dof)
            # L1 限位
            if not self.feedback.check_joint_limits(cmd):
                cmd = self.feedback.clamp(cmd)
                status.failure = "L1_LIMIT"
            self._latest_cmd = cmd
            self._last_wbc_ns = now_ns

        # 3. Servo tick
        if now_ns - self._last_servo_ns >= self.servo_period_ns and self._latest_cmd is not None:
            self.tick_2khz(self._latest_cmd)
            self._last_servo_ns = now_ns

        # 4. L2 稳定 + L3 碰撞 (任务层失败 → 重规划/重试)
        if not self.feedback.check_stability(state):
            status.failure = "L2_UNSTABLE"
            self.task_executor.notify_failure(FailureType.F_STABILITY, state)
        if not self.feedback.check_collision(state):
            status.failure = "L3_COLLISION"
            self.task_executor.notify_failure(FailureType.F_COLLISION, state)

        return status

    def tick_2khz(self, cmd: JointCommand) -> None:
        """2kHz 伺服下发。"""
        if self.servo is None:
            return
        try:
            self.servo.step(cmd)
        except Exception as e:
            _log.error(f"servo step failed: {e}")

    def shutdown(self) -> None:
        if self.servo is not None:
            self.servo.close()


__all__ = ["ControlNode"]
