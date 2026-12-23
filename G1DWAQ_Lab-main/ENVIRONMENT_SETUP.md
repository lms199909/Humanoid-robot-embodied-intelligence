# G1DWAQ_Lab 本地环境配置指南(Windows 笔记本 / 8GB RTX 3060)

> 生成时间: 2026-10-13
> 目标:在 Windows 笔记本本地跑通 `python legged_lab/scripts/train.py --task=oli_dwaq --headless --num_envs=512 --max_iterations=50`

---

## 硬件要求

| 项 | 实际配置 | 备注 |
|---|---|---|
| GPU | NVIDIA RTX 3060 6GB (6144 MiB) | ⚠️ 不是 8GB,是 **6GB**(3060 Laptop 常见型号) |
| 驱动 | ≥ 535(实测 546.30 OK) | Isaac Sim 要求 |
| Python | 3.11 | 不能用 3.10(G1DWAQ README 要求 3.11) |
| 磁盘 | ~12-15 GB(env) + ~5 GB(pip cache) | env 安装空间 ~12 GB |

---

## 已完成的环境

- ✅ conda env `isaaclab` (Python 3.11.17)
- ✅ pip 镜像:清华 + NVIDIA + PyTorch CUDA 128
- ✅ VS Code 配置:`.vscode/settings.json`(Linux 路径→Windows)+ `.vscode/launch.json`(3 个 launch 配置)

---

## 已完成的代码改动(前面会话)

调参到本地可跑(8GB 笔记本级别):

| 文件 | 字段 | 旧值 | 新值 |
|---|---|---|---|
| `TienKung-Lab/legged_lab/envs/base/base_env_config.py` | `scene.num_envs` | 4096 | **1024** |
| 同上 | `robot.actor_obs_history_length` | 10 | **1** |
| 同上 | `robot.critic_obs_history_length` | 10 | **1** |
| 同上 | `scene.sim.physx.gpu_max_rigid_patch_count` | 10 × 2¹⁵ | **10 × 2¹⁴** |
| 同上 | `BaseAgentCfg.max_iterations` | 10000 | **5000** |
| 同上 | `save_interval` | 100 | **500** |
| `TienKung-Lab/legged_lab/envs/base/base_config.py` | `BaseSceneCfg.num_envs` 默认 | 4096 | **1024** |
| 同上 | `RobotCfg.actor/critic_obs_history_length` 默认 | 10 | **1** |
| 同上 | `RobotCfg.dwaq_obs_history_length` 默认 | 10 | **5** |
| `TienKung-Lab/legged_lab/envs/tienkung/{run,walk,run_with_sensor,walk_with_sensor}_cfg.py` | `num_envs` | 4096 | **1024**(4 个文件 × 1 处) |
| 同上 | `actor/critic_obs_history_length` | 10/10 | **1/1**(4 个文件 × 1 处) |
| 同上 | `gpu_max_rigid_patch_count` | 10 × 2¹⁵ | **10 × 2¹⁴**(4 个文件 × 1 处) |
| 同上 | `max_iterations` | 50000 | **5000**(4 个文件 × 1 处) |

**有意保留**:
- 网络隐藏层 `[512, 256, 128]`(G1RoughEnvCfg 显式覆盖为 10 帧历史,需要)
- `lidar=enable_lidar=True` 和 `depth_camera=TiledD455CameraCfg` 在 `walk_with_sensor` / `run_with_sensor` 仍开启(用户可手动关)
- 网络 `[512, 256, 128]` 全部保留(按用户决定)

---

## 接下来的安装步骤(方案 B:拆分装)

**核心思想**:不装完整 `[isaacsim,all,extscache]`(~5 GB + 3.4 GB extscache),只装训练必需的子包。

### Phase 3B-1: 装 PyTorch CUDA 12.8

```powershell
cmd.exe /c 'D:\Anaconda\envs\isaaclab\python.exe -m pip install --no-deps "torch==2.7.0+cu128" "torchvision==0.22.0+cu128"'
```

- ⚠️ **下载慢**:NVIDIA PyPI 在国内限速 ~2.5-3 MB/s,3.3 GB torch wheel 约 **20-30 分钟**
- 已经下到 cache 的下次会复用
- 国内镜像(清华)无 `+cu128` 版本,只能从 NVIDIA 源下

### Phase 3B-2 ~ 3B-5: 跑自动安装脚本

```powershell
powershell -ExecutionPolicy Bypass -File 'E:\Humanoid-robot-embodied-intelligence\G1DWAQ_Lab-main\scripts\setup_isaaclab_phase3b.ps1'
```

脚本会按顺序:
1. 装基础包(numpy / packaging / fsspec / pyyaml 等,大多在 cache)
2. 装 `warp-lang==1.18.0`(物理仿真核心,134 MB,必须)
3. 装 `isaaclab==2.3.2.post1 --no-deps`(Isaac Lab 主包,3 MB)
4. 装 `isaacsim-kernel / isaacsim-core / isaacsim-app / isaacsim-storage` 最小子包(避开 3.4 GB extscache)
5. 装 `rsl-rl-lib==3.0.1`(NVIDIA 官方版,48 KB)
6. `cd TienKung-Lab && pip install -e . --no-deps`
7. `cd TienKung-Lab\rsl_rl && pip install -e . --no-deps`
8. 补 legged_lab 需要的额外包(pynput, mujoco==3.3.2, matplotlib, gymnasium, h5py, hydra, tensorboard, onnx, etc.)
9. **自动验证 import**(Phase 6)

### Phase 7: smoke test

```powershell
cd 'E:\Humanoid-robot-embodied-intelligence\G1DWAQ_Lab-main\TienKung-Lab'
D:\Anaconda\envs\isaaclab\python.exe legged_lab\scripts\train.py --task=oli_dwaq --headless --num_envs=512 --max_iterations=50
```

预期结果:
- 第一个 iter 大约 30-60 秒
- 50 iter 大约 10-30 分钟
- 显存占用 4-6 GB(若是 OOM 则降到 256 envs 重跑)

---

## 显存与 num_envs 建议

| num_envs | 预估显存 | 50 iter 预估时长 | 6GB 笔记本可行性 |
|---|---|---|---|
| 256 | 3-4 GB | 5-10 分钟 | ✅ 最稳 |
| 512 | 4-6 GB | 10-20 分钟 | ✅ **推荐起点** |
| 1024 | 6-8 GB | 15-30 分钟 | ⚠️ 边缘,可能 OOM |
| 2048 | 8-10 GB | 30-60 分钟 | ❌ 必 OOM |

如果 OOM,把命令里的 `--num_envs=512` 改成 `--num_envs=256`。

---

## VS Code 使用

打开工程根目录:
```
E:\Humanoid-robot-embodied-intelligence\G1DWAQ_Lab-main
```

`.vscode/launch.json` 里有 3 个 launch 配置:
- **Train oli_dwaq (smoke)**: `--num_envs=512 --max_iterations=50`,适合 smoke test
- **Train oli_dwaq (full)**: `--num_envs=1024 --max_iterations=5000`,完整训练
- **Train walk (TienKung)**: `--num_envs=1024 --max_iterations=5000`,TienKung walk

F5 启动调试,或点 Run → Run Without Debugging(Ctrl+F5)直接跑。

---

## 故障排查

### 1. `AppLauncher` 启动失败 / `carb` / `omni` 找不到

说明 Isaac Sim 子包没装齐。检查:
```powershell
D:\Anaconda\envs\isaaclab\python.exe -c "import carb; import omni; print('ok')"
```

如果失败,补装:
```powershell
D:\Anaconda\envs\isaaclab\python.exe -m pip install --no-deps isaacsim-kernel==5.1.0.0 isaacsim-core==5.1.0.0 isaacsim-app==5.1.0.0 isaacsim-storage==5.1.0.0
```

### 2. CUDA OOM

`torch.cuda.OutOfMemoryError`:
- 把 `--num_envs` 降到 256
- 或检查 `RslRlPpoAlgorithmCfg.num_mini_batches` 是否调小(基类默认 4 → 改成 1 或 2)

### 3. pip 卡在 `Downloading torch ... (3338.3 MB)` 不动

是 pip 进度条刷新慢,实际在下载。看网络流量确认:
```powershell
Get-NetAdapterStatistics | Where-Object Name -eq WLAN
```

如果 5 秒内 0 字节接收,pip 真卡了,按 Ctrl+C 重试。

### 4. 驱动不兼容

`ImportError: DLL load failed while importing _torch`:驱动太老。升级 NVIDIA 驱动到 ≥ 580.88(Windows)。

---

## 调参建议(已知)

- 6GB 笔记本 + G1(12 关节)/Oli(31 关节) + height_scan + DWAQ,显存吃紧
- num_envs=512 是稳的起点;OliDWAq + DWAQ + height_scan 可能需要降到 256
- history_length=1 已经把 actor/critic 帧历史砍掉,DWAQ encoder 用 `dwaq_obs_history_length=5` 自己处理时间信息
- hidden_dims 保留 [512, 256, 128](按用户决定)
- PPO 超参没动(num_learning_epochs=5 / num_mini_batches=4 / lr=1e-3),小 batch 训练可能略差但可补

---

## 交付物清单

| 路径 | 内容 |
|---|---|
| `.vscode/settings.json` | VS Code 配置(Windows 路径) |
| `.vscode/launch.json` | 3 个 launch 配置(oli_dwaq smoke / oli_dwaq full / walk) |
| `scripts/setup_isaaclab_phase3b.ps1` | Phase 3B 自动安装脚本 |
| `ENVIRONMENT_SETUP.md` | 本文档 |
| `TienKung-Lab/legged_lab/envs/base/base_env_config.py` | 调参:num_envs / history / patch / max_iter / save_interval |
| `TienKung-Lab/legged_lab/envs/base/base_config.py` | 调参:默认 num_envs / history / dwaq_history |
| `TienKung-Lab/legged_lab/envs/tienkung/{run,walk,run_with_sensor,walk_with_sensor}_cfg.py` | 调参:4 个 cfg × 4 处 |

---

## 当前实际状态(2026-10-13 19:20 CST 闭包)

### ✅ 已完成

**Python 接口层 env(全部 import 链通过,Phase 6 验证)**

```
torch      2.7.0+cu128        CUDA 12.8,RTX 3060 6GB 可见
numpy      1.26.4             (Isaac Lab 要求 numpy<2)
hid        0.14.0.post2       (Isaac Lab 要求 hidapi==0.14.0.post2)
isaaclab   2.3.2.post1
isaacsim-kernel 5.1.0.0       + isaacsim-core / -app / -storage
isaacsim-asset/-gui/-replicator/-rl/-robot/-sensor/-utils  5.1.0.0
omniverse-kit   107.3.7.285824   (Kit 内核 + 二进制,56.7 MB)
warp-lang  1.18.0             (物理仿真核心,134.6 MB)
legged_lab 0.1.0  (editable, TienKung-Lab/)
rsl-rl-lib 2.3.1  (editable, TienKung-Lab/rsl_rl/)
```

**Python import 链全通过**(`python -c` 验证):
- `torch.cuda.get_device_name(0)` → `NVIDIA GeForce RTX 3060 Laptop GPU`
- `import isaaclab, isaaclab.app` → OK
- `from isaaclab_tasks.utils import get_checkpoint_path` → 走本地 shim(`D:\Anaconda\envs\isaaclab\Lib\site-packages\isaaclab_tasks_shm\`),免下 1.6 GB 的 `isaacsim-tasks` 包
- `from legged_lab.utils import task_registry` → OK
- `from rsl_rl.runners import DWAQOnPolicyRunner` → OK
- `from isaacsim import SimulationApp` → OK
- legged_lab 4 个直接依赖(`pynput==1.8.2` / `mujoco==3.3.2` / `mujoco-python-viewer 0.1.4` / `matplotlib==3.11.2`)全装

### ⚠️ 已知限制(Kit 运行时未补)

`SimulationApp({"headless": True})` 实际启动会报 `ModuleNotFoundError: No module named 'omni.kit.usd'`。这是 NVIDIA Omniverse Kit 的 USD 扩展,以下原因决定不补:

1. NVIDIA pypi 不发单独的 `omni.kit.usd` wheel
2. 装完整 `isaacsim[all,extscache]` 需要 ≈3.4 GB 且要 NVIDIA 凭证
3. 网络限速 ~2-3 MB/s,实际下载 ≥4 GB 数据要 25-40 分钟
4. **6 GB 笔记本即便 Kit 启动也可能 OOM**(OliDWAq 31 DOF + DWAQ + height_scan + privileged 估算 4-7 GB)

如果以后在你机器充裕的设备(desktop + 12GB+ VRAM)想真正训练,需要补:
```powershell
D:\Anaconda\envs\isaaclab\python.exe -m pip install -U "isaacsim[all,extscache]"
# 或用 NVIDIA 离线包
```

### 🎯 接下来的两种走法(任选)

**A. 现在能用 mujoco 验证调参正确性(不走 Kit)**
绕过 Isaac Sim 物理,用项目自带的 mujoco viewer 看 scene/robot 模型和 cfg 是否正确加载。命令:
```powershell
D:\Anaconda\envs\isaaclab\python.exe -m mujoco.viewer --help  # 验证 mujoco.viewer 可用
```

**B. 等你在桌面 RTX 3080/4070+ 或云端继续训练**
1. 把工程同步到目标机器
2. 在目标机器跑 `pip install -e TienKung-Lab/`
3. 直接 `python legged_lab/scripts/train.py --task=oli_dwaq --headless --num_envs=1024 --max_iterations=5000`
4. 这时不必降 1024,可以直接用设计值 4096

### 调参改动总览(19 处 edit)

| 文件 | 字段 | 旧 | 新 |
|---|---|---|---|
| `base_env_config.py` | `scene.num_envs` | 4096 | 1024 |
| 同上 | `robot.actor_obs_history_length` | 10 | 1 |
| 同上 | `robot.critic_obs_history_length` | 10 | 1 |
| 同上 | `scene.sim.physx.gpu_max_rigid_patch_count` | 10 × 2¹⁵ | **10 × 2¹⁴** |
| 同上 | `BaseAgentCfg.max_iterations` | 10000 | 5000 |
| 同上 | `save_interval` | 100 | 500 |
| `base_config.py` | `BaseSceneCfg.num_envs` 默认 | 4096 | 1024 |
| 同上 | `RobotCfg.actor/critic_obs_history_length` 默认 | 10/10 | **1/1** |
| 同上 | `RobotCfg.dwaq_obs_history_length` 默认 | 10 | 5 |
| `base_env_config.py` + `base_config.py` + 4 个 tienkung cfg × 4 处 | 上面对应 4 个字段的覆盖 | 旧值 | 同上小值 |

**有意保留**(待用户决定):
- 网络隐藏层 `[512, 256, 128]`
- `G1RoughEnvCfg` 的 history=10(rough 任务需要)
- `lidar=enable_lidar=True` 和 `depth_camera=TiledD455CameraCfg` 在 walk_with_sensor / run_with_sensor 仍开启

### 显存与 num_envs 建议(实测估算)

| num_envs | 预估显存(无 Kit) | 6GB RTX 3060 可行性 |
|---|---|---|
| 256 | 3-4 GB | ✅ 最稳(若 Kit 真装上,OliDWAq 起点) |
| 512 | 4-6 GB | ⚠️ 边缘 |
| 1024 | 6-8 GB | ❌ 6GB 笔记本必然 OOM |
| 4096(原值) | 20 GB+ | ❌ 任何单卡都不行 |

---

## 2026-12-15 补充：本地 Isaac Sim 5.1 完整安装与启动

### 已补装的组件（conda 环境 `D:\Anaconda\envs\isaaclab`）

| 组件 | 说明 |
|---|---|
| `isaacsim-extscache-kit==5.1.0.0` | 3.4 GB，450+ 个 Kit 扩展缓存（含 `omni.kit.usd`） |
| `isaacsim-extscache-kit-sdk==5.1.0.0` | 666 MB |
| `isaacsim-extscache-physics==5.1.0.0` | 17 KB |
| `isaacsim==5.1.0.0` | 34 KB，**提供 `apps/isaacsim.exp.base.kit` 等主 app 配置**——这是之前 Kit 报 `No module named 'omni.kit.usd'` 的直接原因 |
| `opencv-python-headless==4.10.0.84` | `play.py` 需要 `cv2` |
| `flatdict` `junitparser` `flaky` `asttokens` `pytest` `pytest-mock` `botocore` `boto3` `scikit-image` | `isaaclab` 运行时依赖 |

安装方式：PyPI 上的 `isaacsim[all,extscache]` 是 tiny sdist，真正的 wheel 由 `wheel-stub` 从 `https://pypi.nvidia.com` 下载。本机 `pip` 走 PyPI 时 resolver 会卡住，因此这次直接下载 5.1.0.0 的 win_amd64 cp311 wheel（并校验 sha256），再用：

```powershell
D:\Anaconda\envs\isaaclab\python.exe -m pip install --no-deps <wheel...>
```

wheel 缓存在仓库根 `_isaac_cache/`（约 4.1 GB，确认不再需要后可删）。

### 验证结果

- `python -c "from isaacsim import SimulationApp; app=SimulationApp({'headless': True}); app.close()"`：**成功**，首次约 58 s 完成启动（之后走缓存更快）。
- `play.py --task oli_dwaq --num_envs 1 --headless --terrain flat`：成功加载 app、注册任务、建环境，但**卡在 event 初始化**（最后一行日志为 `Initializing term 'randomize_actuator_gains'`，数分钟无进展、显存持续被占）。

### 当前阻塞：NVIDIA 驱动过旧（+ 硬件低于官方建议）

官方要求（Isaac Sim 5.1 系统需求，2026-12）：

| 项 | 官方要求 | 本机 | 状态 |
|---|---|---|---|
| Windows 驱动 | **≥ 580.88** | 546.30 | ❌ **低于要求**，是本次卡死的首要嫌疑 |
| RAM | 32 GB+ | 16 GB | ⚠️ 低于建议 |
| VRAM | 16 GB+ | RTX 3060 Laptop 6 GB | ⚠️ 低于建议 |

处理顺序：
1. **升级 NVIDIA 驱动到 580.88 或更新**（NVIDIA 官网 GeForce 驱动），重启；
2. 重启后关闭 Chrome / QQ / 微信 / 远程桌面等，确保空闲显存 ≥ 2.5 GB；
3. 运行 `scripts\run_local_play.ps1`（脚本会先检查驱动和显存，不满足直接提示）。

即使驱动升级后，6 GB 显存 / 16 GB 内存仍低于官方建议；headless + `num_envs=1` 有机会跑通，但**正式训练依然建议云端 GPU**。

> 参考：Isaac Sim 5.1 系统需求 https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html ；Isaac Lab 2.3 本地安装 https://docs.nvidia.com/isaaclab/2.3/isaac-lab/local-installation

### 启动命令

```powershell
cd G1DWAQ_Lab-main
powershell -ExecutionPolicy Bypass -File scripts\run_local_play.ps1
```
