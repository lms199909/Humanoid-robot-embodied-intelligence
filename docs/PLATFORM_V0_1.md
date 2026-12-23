# 可成长全身具身智能平台：v0.1 平台化改造记录

> **状态（2026-12-23 起）：已冻结，进入顾问模式。** 本项目不作为博士论文正文，仅保留第 1 章背景与第 7 章展望；不再新增功能、训练、LLM/VLM API 接入或 B2/C1/C2/装配。后续项目计划以 [具身智能框架项目重新规划](FRAMEWORK_PROJECT_REPLAN_20261223.md) 为准；本文档仅作为 v0.1 的技术记录。  
> 日期：2026-12-23  
> 范围：`Project/` 的通用契约层、训练环境配置化、 Episode 日志、后端注册表。  
> 原则：先把“可复用平台内核”做薄；MuJoCo 与 Isaac 两条仿真路径**同时保留**；具体科学问题由各课题任务插件完成。

## 1. 本次改动

| 改动 | 文件 | 说明 |
|---|---|---|
| 平台契约 | `Project/common/platform.py` | `RobotSpec` / `TaskSpec` / `EvalProtocol` / `BackendDescriptor` / `EpisodeRecord` / `EpisodeLogger` |
| 机器人/任务规格 | `Project/simulation/factory/hand_robot.py` | `ROBOT_SPEC`（53 关节）与 `TASK_SPECS`（`walk` / `reach`） |
| 环境配置化 | `Project/model_training/envs/factory_hand_env.py` | `FactoryHandEnv` 接受 `robot_spec` / `task_spec`，从 spec 读取关节、默认姿态、缩放、PD、力矩与 max_steps |
| 经验记录 | `Project/model_training/train_factory.py` | 评测时逐 episode 写 `episodes.jsonl`（task/robot/backend/seed/reward/success） |
| 后端注册 | `Project/simulation/backends.py` | 懒加载注册表：`mujoco`、`mujoco_hand`、`isaac`、`isaac_view` 四个入口 |
| 测试 | `Project/tests/unit/test_platform_contracts.py` | 契约校验、EpisodeLogger、双后端注册与网格检查 |

## 2. 平台分层

```
┌────────────────────────── 任务/技能层 ──────────────────────────┐
│ TaskSpec / SkillLibrary / TaskStack / TaskExecutor / PlanValidator │
└──────────────────────────────┬────────────────────────────────────┘
                               │ 统一 observation/action 语义
┌──────────────────────────────▼────────────────────────────────────┐
│ 机器人契约 RobotSpec（关节名、默认姿态、缩放、PD、力矩、控制周期）  │
└──────────────────────────────┬────────────────────────────────────┘
                               │ backend 选择（lazy）
        ┌──────────────────────┼─────────────────────────┐
        ▼                      ▼                         ▼
   MuJoCo（本地）         Isaac Sim/Lab（服务器）      Real Oli SDK（后续）
   mujoco / mujoco_hand   isaac / isaac_view           adapter 预留
        │                      │                         │
        └─────────────── EpisodeRecord / EpisodeLogger ──┘
                               │
                     评测协议 EvalProtocol
```

## 3. 平台契约

### `RobotSpec`
不可变描述：`joint_names`、`default_joint_positions`、`action_scale`、`effort_limits`、`kp`、`kd`、`control_dt`、`observation_dim`、`metadata`。  
`validate()` 检查长度、唯一性、非负限制。当前 Oli + 灵巧手：**53 个有效关节**，`observation_dim=181`。

### `TaskSpec`
任务标识、描述、机器人、`max_steps`、`control_dt`、`success_metric`、`success_threshold`、metadata。  
当前：
- `factory_walk`：全身平地行走，500 步（10 s @50 Hz），速度指令 1.0 m/s；
- `factory_reach`：全身站立 + 右手食指指尖 reach，250 步（5 s），成功阈值 0.05 m。

### `EvalProtocol`
成功 key、种子列表、每种子回合数、指标列表。为后续统一评测/多种子/公平对比预留。

### `EpisodeRecord` / `EpisodeLogger`
JSONL 追加日志，字段：`task_id, robot_id, backend, seed, steps, total_reward, success, metrics, protocol_id, created_at`。  
这是“经验层”的最小起点，后续可接回放、失败挖掘、持续学习。

## 4. 双后端注册表

`simulation/backends.py` 只保存描述符，`create_backend()` 时懒加载；不会因为本机没有 Isaac 而影响 MuJoCo。

| 名称 | 运行时 | 入口 | 说明 |
|---|---|---|---|
| `mujoco` | MuJoCo | `simulation.factory.mujoco_backend:MuJoCoFactorySim` | 31-DoF 工厂场景、静态检查/路线/PD 站立/渲染 |
| `mujoco_hand` | MuJoCo | `model_training.envs.factory_hand_env:FactoryHandEnv` | 53-DoF 全身体 + 灵巧手训练环境（A1/B1） |
| `isaac` | Isaac Lab | `simulation.factory.isaac_backend:make_env_and_policy` | Isaac Lab 工厂地形训练/推理后端 |
| `isaac_view` | Isaac Sim | `simulation.factory.isaac_view:main` | Isaac Sim 场景查看/截图入口 |

检查清单：

```powershell
cd Project
python -m simulation.backends
```

输出会列出每个后端的 runtime、缺失包和入口。当前本机 MuJoCo 可用；Isaac 需满足驱动/显存/内存要求，且必须在 Isaac Sim app 内启动。

### 运行方式

- MuJoCo 工厂验证（保留）：
```powershell
python -m simulation.factory.bench --mode all --render
```
- Isaac 视图（保留）：
```powershell
cd ..\G1DWAQ_Lab-main\TienKung-Lab
set PYTHONPATH=E:\Humanoid-robot-embodied-intelligence\Project
python -m simulation.factory.isaac_view --task oli_dwaq ...
```
- 带手全身体训练（本地 MuJoCo）：
```powershell
python -m model_training.train_factory --task reach --num_envs 4 --total_timesteps 4800
```

## 5. 使用示例

```python
from common.platform import EpisodeLogger, EpisodeRecord
from simulation.factory.hand_robot import ROBOT_SPEC, TASK_SPECS
from model_training.envs.factory_hand_env import FactoryHandEnv

env = FactoryHandEnv(
    task="reach",
    num_envs=2,
    robot_spec=ROBOT_SPEC,
    task_spec=TASK_SPECS["reach"],
)
obs, info = env.reset()
print(env.robot_spec.robot_id, env.task_spec.task_id, env.num_actions, env.num_obs)
```

## 6. 边界与下一步（历史计划，已冻结，不再执行）

本次只完成了“平台契约 + 配置化 + 双后端注册 + 评测日志”的最小基础，**不是完整平台**：

- 机器人只有 Oli-Hand 一个具体实现；Real SDK adapter、其他本体尚未接入；
- 环境仍有 Oli 专用逻辑（固定 181 维观测、53 个动作）；通用化需要 `RobotAdapter` 的 obs/action builder；
- 后端注册表只负责懒加载，未统一 `SimInterface` 与训练 `BaseEnv` 两种接口（`mujoco_hand` 是训练环境，不是单步 `SimInterface`）；
- 多进程向量环境、GPU/Isaac Lab 大规模训练、手部碰撞/物体/抓取任务、Episode 回放仍未做；
- `EvalProtocol` 已定义，但尚未跑多种子统一 benchmark。

以下为 2026-12-23 早先的候选计划，**现已冻结、不作为任务排期**：
1. 定义统一的 `RobotAdapter` / `TaskAdapter`（obs/action 构造、reset/step 协议），把 `FactoryHandEnv` 内专用逻辑抽出来；
2. 增加 multiprocessing vector env 和 `episodes.jsonl` 聚合/对比脚本；
3. 先补手部碰撞 + B2 抓取、A2 台阶地形，两条后端用同一 `TaskSpec` 对照；
4. 为每个 `TaskSpec` 绑定 `EvalProtocol`，形成平台 alpha benchmark。

## 7. 与课题组方向的接口

| 方向 | 平台可提供的接口 | 当前状态 |
|---|---|---|
| R1 长流程运动生成/行为基座 | TaskSpec、TaskStack、EpisodeLogger | 任务栈可用；缺长流程数据/任务族 |
| R2 全身协调与环境适应 | 53-DoF hand 环境、MuJoCo/Isaac 后端 | 起点已具备 |
| R3 任务规划、监测与重规划 | SkillLibrary、PlanValidator、Replanner、TaskExecutor | 通用逻辑可用；真实 LLM 未接 |
| R4 经验检索/持续学习 | EpisodeRecord/EpisodeLogger、model_storage | 只做了记录；无回放/更新 |
| P 公共平台 | RobotSpec/TaskSpec/EvalProtocol/backend registry | v0.1 内核 |
| X1 Agent Harness | LLM 客户端、任务分解 | 尚无代码即策略/仿真预检闭环 |
| X2 运行时验证/安全 | L1–L5 反馈、PlanValidator、TaskExecutor 恢复 | 框架有；无形式化保证 |

*本文件是工程说明，不构成任何论文实验结论。*
