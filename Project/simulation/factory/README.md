# 仿真场景 — 工厂场景（Factory）

本目录是原来放在仓库根目录的 4 个 `factory_*.py` 的正式归位版本，并补上了
缺失的 backend / bench / symbolic tasks 与本地 **MuJoCo** 验证链路。

## 1. 文件归位对照

| 原文件（仓库根目录） | 新位置 | 说明 |
|---|---|---|
| `factory_layout.py` | `simulation/factory/layout.py` | 场景几何 + 导航图（节点、台阶、平台、坡道、路径） |
| `factory_scenery.py`（原 `factory_scenery(1).py`） | `simulation/factory/scenery.py` | 视觉道具（货架、工作台、料箱、围栏等）+ 路线净空检查 |
| `factory_isaac.py` | `simulation/factory/isaac_backend.py` | Isaac Lab 侧 helper + `Backend` |
| `factory_view.py` | `simulation/factory/isaac_view.py` | Isaac Sim 场景截图/查看脚本 |

新增：

| 文件 | 作用 |
|---|---|
| `simulation/symbolic/tasks.py` | 符号任务定义（6 个任务）+ 最短路径规划（原 layout 文档里提到但缺失） |
| `simulation/factory/robot.py` | Oli（HU_D04）关节名、默认站姿、PD 增益（与 `oli.py` 对齐） |
| `simulation/factory/mjcf.py` | 由 HU_D04 MJCF + 工厂布局生成完整 MuJoCo 场景 XML |
| `simulation/factory/mujoco_backend.py` | 本地 MuJoCo 后端（实现 `SimInterface`：复位/步进/静态检查/PD 站立/渲染） |
| `simulation/factory/bench.py` | 本地验收 CLI（static / routes / stand / 截图） |
| `simulation/factory/README.md` | 本文件 |

## 2. 运行

依赖：numpy、mujoco（`D:\Anaconda\envs\isaaclab` 已有）、scipy、Pillow。

```powershell
cd E:\Humanoid-robot-embodied-intelligence\Project
D:\Anaconda\envs\isaaclab\python.exe -m simulation.factory.bench --mode all --render
```

输出在 `Project/simulation/factory/out/`：
- `report.md` / `report.json`：验收结果
- `overview.png`、`start.png`、`stairs.png`、`platform.png` 等截图
- `factory_scene.xml`（加 `--dump-xml` 时）

常用参数：
```powershell
--mode static|routes|stand|all     默认 static
--nodes start platform             只检查部分节点
--seconds 3                        站立测试时长
--kp-scale 1.0                     调整 PD 刚度（仅验证用）
--balance K D                      踝关节俯仰平衡反馈
--no-props                         不生成视觉道具（更快）
--render                           生成截图（需要 OpenGL 桌面上下文）
--dump-xml                         导出生成的 MJCF
```

测试：
```powershell
cd Project
D:\Anaconda\envs\isaaclab\python.exe -m pytest tests/unit/test_factory_scene.py -v
```

## 3. 当前验收结果（本地 MuJoCo 3.3.2）

- **静态节点检查（8/8 通过）**：机器人被放到 `start / shelf / workbench /
  parts_bin / assembly_station / stairs_bottom / ramp_bottom / platform`，
  脚底与地面间隙 0.0000 m、倾角 0.00°、4 个脚接触、COM 都在支撑多边形内。
- **路线检查通过**：6 个默认任务全部解析出路径；`check_clearance` 无违规。
- **渲染通过**：960×540 截图正常（需 `offwidth/offheight` 1280×720 的离屏缓冲）。
- **PD 站立（仅供参考，不是平衡控制器）**：默认站姿 + Oli 增益下约 **1.7 s 摔倒**。
  这是预期现象——真正的站立/行走需要训练好的 DWAQ 策略，而不是纯 PD 保持。

## 4. 后端关系

```
symbolic/tasks.py       任务/路径规划（纯 Python，无仿真依赖）
        │
        ▼
factory/layout.py       物理布局 + 导航图
        │
        ├── factory/mjcf.py ──▶ MuJoCo XML（机器人 + 台阶/平台/坡道 + 道具）
        │                          │
        │                          ▼
        │                   factory/mujoco_backend.py  MuJoCoFactorySim
        │                          │  (teleport / static_check / stand_test / render)
        │                          ▼
        │                   factory/bench.py  本地验收
        │
        └── factory/isaac_backend.py / isaac_view.py   （Isaac Sim 5.1 路径，需驱动 580.88）
```

## 5. MuJoCo 模型怎么来的

本地的 `HU_D04_01.xml` 直接用 MuJoCo 加载会报两个问题；`mjcf.py` 在内存中修正：

1. `quat="0.707107, 0, 0.707107, 0"` 两个属性带逗号 → 去逗号；
2. 原 MJCF 的踝/腰是**并联连杆驱动**（`achilles A/B`、`waist A/B` + `connect` equality），
   而 Isaac 训练用的是 URDF 直驱（`ankle_pitch/roll`、`waist_roll/pitch` 执行器）。
   为了和 `oli.py` 的 31 个训练关节一致，删除连杆 body/equality/sensor/actuator，
   在 `ankle_pitch/ankle_roll/waist_roll/waist_pitch` 上补 6 个 motor（总共 31 个）。

地形由 `FactoryLayout.boxes()` / `ramp_*` 生成：台阶是 box，坡道是旋转 box，
平台是 box；`scenery.prims()` 的家具只做视觉（`contype=0 conaffinity=0`），
不改变物理。

## 6. 接训练好的策略

`MuJoCoFactorySim` 已实现 `SimInterface`：
- `step(JointCommand)`：`position`(31) + 可选 `kp/kd/effort`，按 `OLI_JOINT_NAMES` 顺序；
- `get_state()`：返回 `RobotState`（base_pose 为 xyzw、IMU、31 关节）；
- `sim.policy = fn`：一个 `fn(state) -> JointCommand` 的插件点，可把 DWAQ 的
  ONNX 推理接进来（尚未移植，观测构造需要按训练配置对齐）。

## 7. Isaac 侧

`isaac_view.py` 仍在，但只能在本机 Isaac Sim 5.1（Windows 驱动 ≥ 580.88）下运行。
运行目录建议保持 `G1DWAQ_Lab-main/TienKung-Lab`（`logs/` 相对路径按此解析）：

```powershell
cd G1DWAQ_Lab-main\TienKung-Lab
set PYTHONPATH=E:\Humanoid-robot-embodied-intelligence\Project
D:\Anaconda\envs\isaaclab\python.exe -m simulation.factory.isaac_view --task g1_dwaq ...
```

本机 6 GB 显存 / 546.30 驱动下，Isaac 训练/回放暂不可用（见
`G1DWAQ_Lab-main/ENVIRONMENT_SETUP.md`），本地验证以 MuJoCo 为准。

## 8. 统一后端入口（v0.1）

平台注册表 `simulation/backends.py` 同时登记两条路径，且不会在普通 Python 进程中
导入 Isaac：

| 名称 | 入口 | 用途 |
|---|---|---|
| `mujoco` | `simulation.factory.mujoco_backend:MuJoCoFactorySim` | 本地 31-DoF 工厂场景验证 |
| `mujoco_hand` | `model_training.envs.factory_hand_env:FactoryHandEnv` | 53-DoF 全身体 + 灵巧手训练环境 |
| `isaac` | `simulation.factory.isaac_backend:make_env_and_policy` | Isaac Lab 工厂地形训练/推理 |
| `isaac_view` | `simulation.factory.isaac_view:main` | Isaac Sim 场景查看/截图 |

```powershell
python -m simulation.backends
```

`mujoco` / `mujoco_hand` 直接实例化；`isaac*` 由 Isaac app 启动后使用。
当前工厂场景的 MuJoCo 与 Isaac 实现都保留，后续新增任务应通过
`common.platform.RobotSpec / TaskSpec` 接入，不要删除任一后端。
