# Project 代码框架

> **项目状态（2026-12-23）：暂停开发，转顾问模式。** 完整框架不作为博士论文正文，仅保留第 1 章背景与第 7 章展望；不再新增功能、训练、LLM/VLM API 接入或 B2/C1/C2/装配。详见 [具身智能框架项目重新规划](../docs/FRAMEWORK_PROJECT_REPLAN_20261223.md)。本文件保留为平台 v0.1 技术记录。

> 项目代码主目录。对齐 `Readme.md` 设计,具体实现按模块分布。
> 本目录最初由骨架脚本生成；当前已包含平台 v0.1 的部分可运行实现（详见第 9 节与 `docs/PLATFORM_V0_1.md`）。

## 1. 目录结构(7 大功能模块 + common + configs)

```
Project/
├── README.md                          # 本文件
├── QUESTIONS.md                       # 项目内问题清单(决策待你确认)
│
├── environment_perception/            # 环境感知(视觉/RGB-D/场景)
├── proprioception/                    # 本体感知(IMU/关节/力矩/状态估计)
├── task_planning/                     # 任务理解规划(LLM/任务分解/技能库)
├── motion_control/                    # 动作执行(MPC/WBC/伺服/反馈)
├── simulation/                        # 仿真调用(Isaac Sim + MuJoCo)
│   ├── isaac_sim/
│   └── mujoco/
├── model_storage/                     # 模型存储(注册表/版本/后端)
├── model_training/                    # 模型训练(env/算法/训练/导出)
│   ├── envs/
│   ├── algorithms/
│   └── configs/
│
├── common/                            # 通用基础(数据类型/配置/日志)
└── configs/                           # 全局配置
```

## 2. 每个模块的"角色"

| 模块 | 角色 | 频率 | ROS 2 入口 |
|---|---|---|---|
| `environment_perception` | 把 RGB-D → 场景图/物体位姿 | 30 Hz | `perception_node.py` |
| `proprioception` | IMU + 关节 → 全身状态(33 维) | 1 kHz | `proprioception_node.py` |
| `task_planning` | LLM → 任务分解 → 技能序列 | 1-10 Hz | `planning_node.py` |
| `motion_control` | 技能 → 轨迹 → 关节指令 | 100-1000 Hz | `control_node.py` |
| `simulation` | 统一 sim 接口,跟 real 共享 control/perception | — | — |
| `model_storage` | ONNX/TorchScript 模型注册与版本管理 | — | — |
| `model_training` | 训/评/导出(借鉴 TienKung-Lab 的 env/算法分离) | — | — |

## 3. 数据流

```
[Real/Sim 传感器] → environment_perception + proprioception
                  → common/types (SceneGraph, RobotState)
                  → task_planning (LLM 慢思考)
                  → motion_control (MPC/WBC 快系统)
                  → 关节指令
                  → 反馈 → proprioception (闭环)
```

## 4. 跟 Readme / G1DWAQ_Lab-main 的关系

- 跟 Readme 4 层架构一一对应:认知(task_planning)/规划+控制(motion_control)/执行(motion_control.low_level_servo)/感知(env+proprio)
- 跟 G1DWAQ_Lab-main 的对应详见 `docs/PROJECT_OUTLINE.md` §3
- `model_training/algorithms/` 调 `rsl_rl` 作为依赖,直接复用

## 5. 接下来要做的事

1. 看 `QUESTIONS.md` 把决策点过一遍,告诉我哪些调整
2. 按 M0 优先级落地 `proprioception` + `environment_perception`(机载先跑通)
3. 仿真场景先在 `simulation/isaac_sim/scene_loader.py` 留接口,M1 再填

## 6. Factory 场景（本地 MuJoCo 初步验证）

`simulation/factory/` 是工厂场景包（原仓库根的 4 个 `factory_*.py` 已归位），
`simulation/symbolic/tasks.py` 是符号任务与路径规划；本地 MuJoCo 验收：

```powershell
cd Project
D:\Anaconda\envs\isaaclab\python.exe -m simulation.factory.bench --mode all --render
```

结果写入 `simulation/factory/out/`（`report.md` / `report.json` / 场景截图）。
详见 `simulation/factory/README.md`。

## 7. 任务执行：TaskStack / TaskExecutor（失败检测 + 重规划闭环）

- `task_planning/task_stack.py`：`TaskStack` / `TaskFrame`，技能序列按 LIFO 执行，支持
  push/pop、重试、重规划序列叠栈、snapshot/restore；
- `task_planning/plan_validator.py`：执行前校验技能 id 与参数（LLM 输出不再直接进执行器）；
- `motion_control/task_executor.py`：`TaskExecutor` 串联 `SkillExecutor` + `FeedbackMonitor` +
  `Replanner`：失败 → 分类 → 重规划（LLM/兜底模板）→ 恢复序列压栈；失败次数与重规划次数有上限；
- `motion_control/control_node.py`：`on_skill_sequence()` 现在把整段序列压入任务栈并按顺序执行
  （不再只执行第一个技能）；L2/L3 失败通过 `notify_failure()` 触发重规划；
- 技能完成通过 `ControlNode.notify_skill_success()`（或 `TaskExecutor.success_predicate`）上报；
- `ExecutionStatus` 新增 `task_id / stack_depth / replans`，`progress` 按完成/待执行技能计算。

测试：`pytest tests/unit/test_task_executor.py`（任务栈、校验、顺序执行、失败重规划、重试/中止、
反馈触发、快照恢复、ControlNode 集成）。

## 8. 全身 + 灵巧手本地训练（MuJoCo / PPO）

之前只有 31-DoF 无手模型；现在使用 `HU_D04_01_with_hand.urdf` 的灵巧手版本：

- 有效动作空间 **53 DoF** = 31 身体 + 22 手指（每手 11 个；每手 5 个 `*_tip_joint`
  是 range 0 / effort 0 的占位关节，已排除）；
- 转换后的 MuJoCo 模型：`simulation/factory/assets/hu_d04_hand/hu_d04_hand.xml`
  （63 个 actuator，其中 10 个占位 tip 的 ctrl 恒为 0；`nq=70`）；
- 环境：[model_training/envs/factory_hand_env.py](model_training/envs/factory_hand_env.py)
  - `task="reach"`：全身站立 + 右手食指指尖 reach 随机目标（B1）
  - `task="walk"`：全身平地行走，速度指令 1.0 m/s（A1）
  - 观测 181 维（本体状态 + 命令 + 目标/末端位置 + 步态相位），无相机；
  - 动作 53 维关节位置目标，内部 PD 到力矩；控制 50 Hz、物理 1 kHz；
  - 动作/奖励均为无示教 RL；脚本自动重置。
- 训练入口：[model_training/train_factory.py](model_training/train_factory.py)

```powershell
cd Project
D:\Anaconda\envs\isaaclab\python.exe -m model_training.train_factory --task reach --num_envs 2 --total_timesteps 480
D:\Anaconda\envs\isaaclab\python.exe -m model_training.train_factory --task walk  --num_envs 2 --total_timesteps 480
```

当前只是**本地可行性冒烟**（480 步、未收敛），用来验证带手模型 + 训练链路；真正的策略训练
留给 GPU 服务器（Isaac Lab 或同样的 PPO 接口）。注意灵巧手力矩只有 0.5–2 N·m，
抓取任务需要后续加入物体/碰撞和更细的奖励设计。

当前已落地的任务：**A1 平地行走 + B1 全身 reach**。下一步是 B2 抓取（需要给手指/手掌补碰撞
几何体和物体）、C1 取放任务。转换后的手模型目前只有足底碰撞 box，手指/手掌尚无碰撞，所以
B2 之前必须先补手部碰撞。`urdf2mjcf` 只在重新生成 `hu_d04_hand.xml` 时需要，训练时不依赖。

## 9. 平台 v0.1：通用契约、经验日志与双后端注册

本轮平台化改造（详见 [docs/PLATFORM_V0_1.md](../docs/PLATFORM_V0_1.md)）：

- `common/platform.py`：`RobotSpec` / `TaskSpec` / `EvalProtocol` / `EpisodeRecord` /
  `EpisodeLogger` / `BackendDescriptor`；
- `simulation/factory/hand_robot.py`：导出 `ROBOT_SPEC`（53 有效关节，181 维观测）与
  `TASK_SPECS`（`walk` / `reach`）；`FactoryHandEnv` 从 spec 读取关节、动作缩放、PD、
  力矩和 max_steps；
- `model_training/train_factory.py`：评测时逐回合写 `episodes.jsonl`；
- `simulation/backends.py`：懒加载注册表，同时保留
  **MuJoCo**（`mujoco`、`mujoco_hand`）与 **Isaac**（`isaac`、`isaac_view`）四个入口。

```powershell
python -m simulation.backends        # 查看后端注册与缺失依赖
```

说明：`mujoco` / `mujoco_hand` 可在本地直接运行；`isaac` / `isaac_view` 必须在
Isaac Sim/Isaac Lab app 内启动，不会因为本地缺少 GPU 驱动而移除。平台契约只覆盖
“配置 + 注册 + 日志”，完整多进程训练、手部碰撞/抓取任务等仍在后续计划中。
