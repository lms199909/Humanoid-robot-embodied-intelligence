# G1DWAQ 修改指南

> 审查对象：`G1DWAQ_Lab-main/`（1072 个文件，IsaacLab 复现 DreamWaQ + MuJoCo sim2sim + Unitree G1 实机部署）
> 审查日期：2026-11-23
> 阶段判定：**能跑通的科研原型**，不是可复现的实验平台，也不是"完整具身智能框架"

---

## 0. 怎么用这份文档

每条问题按 **问题 → 证据 → 改法 → 验收标准** 四段写，改完能直接对照验收。

| 优先级 | 含义 | 建议处理时点 |
|--------|------|--------------|
| **P0** | 会静默产生错误结果（实验白做 / 实机受伤） | 下次训练前必须改完 |
| **P1** | 会让结论站不住（审稿人会打回） | 下一轮实验设计时改 |
| **P2** | 工程债，不致命但拖慢迭代 | 有整块时间再做 |

**一句话结论**：代码里有 3 个会静默出错的 bug（P0-1/2/3），实验上缺 baseline 和评测指标（P1-4），工程上观测管线有三份独立实现（P2-1）。这三类里，**P0 和 P2-1 建议本周就做**，P1-4 决定你论文能不能立住。

---

## 1. 问题总览

| 编号 | 问题 | 位置 | 影响 | 工作量 |
|------|------|------|------|--------|
| P0-1 | 导出脚本静默加载部分权重 | `export_dwaq_policy.py:163-168` | 导出"能跑但半随机"的策略，实机抽搐 | 0.5h |
| P0-2 | 归一化键名对不上 + runner 从不使用归一化 | `dwaq_on_policy_runner.py:392-404` / `export_dwaq_policy.py:171` | 开关是死的，静默不一致 | 0.5h |
| P0-3 | `mean_autoenc_loss` 未除以 `num_updates` | `dwaq_ppo.py:369-376` | 日志虚高 N 倍，误判 VAE 收敛 | 5min |
| P0-4 | 注释与代码相反（gait_phase / terrain） | `g1_dwaq_config.py:268` / `:237-240` | 接手人踩坑，版本弄混 | 10min |
| P0-5 | checkpoint 不含观测维度元数据 | `dwaq_on_policy_runner.py:392-404` | 96/100 维靠人记，易错配 | 1h |
| P1-1 | KL 用 `sum`，β 随 batch size 漂移 | `dwaq_ppo.py:326-333` | 跨配置超参不可迁移 | 1h |
| P1-2 | 无 posterior collapse 监控，β 无 warmup | `dwaq_ppo.py:223, 326` | latent 死了看不出来，卖点失效 | 2h |
| P1-3 | 域随机化半开（延迟/摩擦/质心全注释） | `g1_dwaq_config.py:272-307` | sim2real 掉分，论文表述不实 | 2h |
| P1-4 | 无 baseline、无评测指标、无种子重复 | 全项目 | 结论不可发表 | 1-2d |
| P2-1 | 观测管线三份独立实现 | env / sim2sim / deploy | sim2real 静默错位 | 1d |
| P2-2 | 实机保护不足 | `deploy_dwaq.py` | 硬件风险 | 0.5d |
| P2-3 | 仓库卫生（pyc 入库、版本矛盾、无 lockfile） | 根目录 | 无法复现 | 0.5d |

---

# 第一部分：P0 — 会静默出错

## P0-1 导出脚本静默加载部分权重

### 问题

`G1DWAQ_Lab-main/TienKung-Lab/legged_lab/scripts/export_dwaq_policy.py:163-168`

```python
exporter_state = exporter.state_dict()
for key in exporter_state:
    if key in model_state_dict:
        exporter_state[key] = model_state_dict[key]
exporter.load_state_dict(exporter_state)
```

缺的键保留**随机初始化**，而且因为 `exporter_state` 本身是完整的，`load_state_dict` 不会报错。一旦 checkpoint 结构与 exporter 不一致（例如以后改 `cenet_out_dim`、改 encoder 隐层宽度、加层），你会得到一个"能跑但一半是噪声"的模型，实机表现是没有规律的抽搐，而且极难定位。

### 改法

```python
model_state_dict = checkpoint.get("model_state_dict", checkpoint)
exporter_state = exporter.state_dict()

# 1) 必须全部命中，缺一个就报错
missing = [k for k in exporter_state if k not in model_state_dict]
if missing:
    raise RuntimeError(
        "Checkpoint 缺少以下权重，导出中止：\n  " + "\n  ".join(missing) +
        "\n（常见原因：num_obs / cenet_out_dim / 网络宽度与训练时不一致）"
    )

# 2) shape 必须完全一致
bad_shape = [k for k in exporter_state if exporter_state[k].shape != model_state_dict[k].shape]
if bad_shape:
    raise RuntimeError("权重形状不一致：" + str({k: (exporter_state[k].shape, model_state_dict[k].shape) for k in bad_shape}))

# 3) 丢弃的键要有白名单（decoder/critic/std 推理不用）
ignored = set(model_state_dict) - set(exporter_state)
unexpected = [k for k in ignored if not k.startswith(("decoder.", "critic.", "std"))]
if unexpected:
    raise RuntimeError(f"发现未预期的多余权重：{unexpected}")

exporter.load_state_dict(model_state_dict, strict=False)
```

再加一步**数值对拍**，这是最有价值的一步：用同一份随机输入，比较 `ActorCritic_DWAQ.act_inference` 和 traced 模型的输出。

```python
from rsl_rl.modules import ActorCritic_DWAQ

ref_policy = ActorCritic_DWAQ(
    num_actor_obs=num_obs + cenet_out_dim,
    num_critic_obs=num_obs + 24 + 187,   # 若开启 height_scan；确切值见附录 A
    num_actions=num_actions,
    cenet_in_dim=num_obs * dwaq_obs_history_length,
    cenet_out_dim=cenet_out_dim,
    obs_dim=num_obs,
)
ref_policy.load_state_dict(model_state_dict)
ref_policy.eval()

hist = torch.randn(4, num_obs * dwaq_obs_history_length)
with torch.no_grad():
    ref = ref_policy.act_inference(hist[:, -num_obs:], hist)
    got = exporter(hist)
diff = (ref - got).abs().max().item()
print(f"[CHECK] max |ref - exported| = {diff:.3e}")
assert diff < 1e-5, "导出模型与训练策略不一致！"
```

### 验收标准

- 故意传错 `--num_obs`（比如 100 维模型传 96），脚本必须**报错退出**而不是生成文件。
- 对拍差值 `< 1e-5`，并把 `diff` 打印进导出日志。

---

## P0-2 归一化：键名对不上，而且 runner 根本没用

### 问题

保存侧（`dwaq_on_policy_runner.py:392-404`）：

```python
if self.empirical_normalization:
    saved_dict["obs_norm_state_dict"] = self.obs_normalizer.state_dict()
```

读取侧（`export_dwaq_policy.py:171`）：

```python
if "obs_norm_mean" in checkpoint and "obs_norm_var" in checkpoint:
```

**键名永远不匹配**，归一化永远被静默跳过。

更严重的是 `G1DWAQ_Lab-main/TienKung-Lab/rsl_rl/rsl_rl/runners/dwaq_on_policy_runner.py` 的 `learn()` 里**从未调用过 `self.obs_normalizer`**——`empirical_normalization` 这个开关从头到尾是死的。

当前默认 `empirical_normalization = False`（`base_env_config.py:186`），normalizer 是 `Identity`，所以**现在训练结果没受影响**。但这是一个定时炸弹：哪天你打开它，训练侧毫无变化、部署侧却以为做了归一化。

### 改法（二选一，别留中间态）

**方案 A（推荐，改动最小）：彻底删掉**

- 删 `dwaq_on_policy_runner.py` 里的 `empirical_normalization` 分支、`obs_norm_state_dict` 保存、以及 `export_dwaq_policy.py` 里那段 `obs_norm_mean` 代码。
- 在 README 里写一句："DWAQ 不使用经验归一化，观测缩放由 `obs_scales` 显式控制。"

**方案 B：真正实现**

在 `learn()` 里 `obs_hist` 进 encoder 前套 normalizer，且**归一化必须作用在历史展平后**，与导出侧一致：

```python
# 训练侧（runner.learn 内，obs 送入 alg.act 之前）
obs_hist_n = self.obs_normalizer(obs_hist) if self.empirical_normalization else obs_hist
obs_n = self.obs_normalizer(obs) if self.empirical_normalization else obs
```

导出侧改为从 `obs_norm_state_dict` 读 `mean`/`var`，并且**不要用 `repeat` 扩展**——如果 normalizer 的 shape 是 `[num_obs]`，展平后应该 `torch.tile(mean, (history_len,))`；如果训练时历史布局是「最新帧在末尾」（`CircularBuffer.buffer` 的语义），两种写法等价，但要在代码里注释清楚布局假设。

### 验收标准

- 全仓库 `grep "obs_norm_mean"` 无结果（方案 A）或两侧都有（方案 B）。
- 打开 `empirical_normalization=True` 跑 10 iter，日志里观测均值应接近 0；导出后对拍仍然 `< 1e-5`。

---

## P0-3 `mean_autoenc_loss` 没有平均

### 问题

`G1DWAQ_Lab-main/TienKung-Lab/rsl_rl/rsl_rl/algorithms/dwaq_ppo.py:369-376`

```python
mean_value_loss += value_loss.item()
mean_surrogate_loss += surrogate_loss.item()
mean_autoenc_loss += autoenc_loss.item()      # ← 累加

num_updates = self.num_learning_epochs * self.num_mini_batches
mean_value_loss /= num_updates
mean_surrogate_loss /= num_updates            # ← 平均
# mean_autoenc_loss 没有除以 num_updates
```

不影响训练，但 tensorboard 上 `Loss/autoencoder` 是**真实值的 `num_updates` 倍**（默认 epochs×minibatches）。你按这条曲线判断"VAE 收敛没收敛"会系统性误判。

### 改法

```python
mean_value_loss /= num_updates
mean_surrogate_loss /= num_updates
mean_autoenc_loss /= num_updates
```

### 验收标准

改完后 `Loss/autoencoder` 数值应下降一个数量级（与 `num_updates` 同倍），且与手算的单 batch 值一致。

---

## P0-4 注释与代码相反

### 问题 1：步态相位

`G1DWAQ_Lab-main/TienKung-Lab/legged_lab/envs/g1/g1_dwaq_config.py:264-270`

```python
# 注意: 2026-01-15_11-21-04 模型是无步态版本 (96维观测)
# Resume 该模型时必须保持 enable=False，否则维度不匹配
self.robot.gait_phase.enable = True  # 禁用步态相位 (与原模型匹配)
```

三句话互相矛盾。**代码执行的是 `True`（100 维）**，注释说的是 `False`（96 维）。

### 问题 2：地形

`g1_dwaq_config.py:236-240`

```python
# 高难度地形: 20cm 窄台阶 (Resume 训练用)
# 如需切换回普通难度，改为 ROUGH_TERRAINS_CFG
# self.scene.terrain_generator = ROUGH_TERRAINS_CFG
self.scene.terrain_generator = ROUGH_TERRAINS_CFG
```

实际赋值是 `ROUGH_TERRAINS_CFG`，高难度那行被注释了，而 `DWAQ_HARD_TERRAINS_CFG` 导入了但从未使用。

**补充事实**（已核对 `legged_lab/terrains/terrain_generator_cfg.py`）：`ROUGH_TERRAINS_CFG` 里确实含金字塔台阶，`step_height_range=(0.0, 0.23)`，配合 curriculum 能爬到 23cm。所以"能上台阶"这件事代码是支持的；只是"20cm 窄台阶"这个说法对应的是 `DWAQ_HARD_TERRAINS_CFG`（`step_height_range=(0.20, 0.25)`），当前没启用。

### 改法

把配置项抽成显式常量，注释只说事实：

```python
# 观测版本：True = 100 维（含 4 维步态相位），False = 96 维
# 改动此项必须重新训练；resume 旧模型时需与 checkpoint 记录的版本一致
self.robot.gait_phase.enable = True

# 地形：ROUGH_TERRAINS_CFG（台阶 0-23cm，课程学习，常规训练）
#      DWAQ_HARD_TERRAINS_CFG（台阶 20-25cm 窄台阶，冲刺实验用）
self.scene.terrain_generator = ROUGH_TERRAINS_CFG
```

删掉未使用的 `DWAQ_HARD_TERRAINS_CFG` 导入（或保留但加注释说明用途）。

### 验收标准

- `grep -n "禁用步态相位"` 无结果。
- 新起一次训练，启动日志里打印出 `num_obs=100, num_hist=5, terrain=ROUGH`，并且这个值来自配置而非硬编码。

---

## P0-5 checkpoint 应自带元数据

### 问题

96 维和 100 维的模型外观完全一样，只能靠人记 `model_9999.pt` 属于哪一版、导出时要传 `--num_obs 100`。README 里已经出现"示例命令用 96、推荐版本是 100"这种容易被抄错的组合。

### 改法

`dwaq_on_policy_runner.py` 的 `save()` 里加：

```python
saved_dict["meta"] = {
    "num_obs": self.env.num_obs,
    "num_obs_hist": self.env.num_obs_hist,
    "num_privileged_obs": self.env.num_privileged_obs,
    "num_actions": self.env.num_actions,
    "gait_phase_enable": bool(self.env.cfg.robot.gait_phase.enable),
    "cenet_out_dim": self.policy_cfg.get("cenet_out_dim", 19),
    "terrain": type(self.env.cfg.scene.terrain_generator).__name__,
    "git_commit": None,   # 取不到就写 None，能取到就填
}
```

导出脚本优先读 `meta`，`--num_obs` 只作为覆盖选项并在覆盖时打印警告：

```python
meta = checkpoint.get("meta", {})
num_obs = args.num_obs if args.num_obs is not None else meta.get("num_obs")
if args.num_obs is not None and meta.get("num_obs") not in (None, args.num_obs):
    print(f"[WARN] 命令行 num_obs={args.num_obs} 与 checkpoint 记录的 {meta['num_obs']} 不一致")
```

### 验收标准

- `torch.load(ckpt)["meta"]` 能读到全部维度信息。
- 导出时不传 `--num_obs` 也能导出正确维度的模型。

---

# 第二部分：P1 — 让实验可信

## P1-1 KL 尺度随 batch 漂移，β 不可迁移

### 问题

`G1DWAQ_Lab-main/TienKung-Lab/rsl_rl/rsl_rl/algorithms/dwaq_ppo.py:324-333`

```python
kl_divergence = -0.5 * torch.sum(
    1 + logvar_latent_clamped - mean_latent.pow(2) - logvar_latent_clamped.exp()
)                                            # ← 对 batch 求和，不是求均值
autoenc_loss = (
    nn.MSELoss()(code_vel, vel_target)       # ← 均值
    + nn.MSELoss()(decode, decode_target)    # ← 均值
    + beta * kl_divergence                   # ← 求和
) / self.num_mini_batches
```

后果：**有效 β 正比于 mini-batch 大小**。默认 `num_envs=4096`、`num_steps_per_env=24`（`base_env_config.py:184`），mini-batch 有几千到两万个 transition，KL 项在数值上绝对主导。你换 `num_envs`、换 `num_steps_per_env`、换 `num_mini_batches`，等于偷偷改了 β。

这是照抄 DreamWaQ 原实现的结果（所以"忠实复现"成立），但复现不等于可迁移。

顺带：`logvar_vel` 从未进入任何 KL 项，速度分支只靠重构路径里采样噪声隐式约束。是否与参考实现一致，建议对一遍。

### 改法

**最小改动（推荐先做）**：保持数学等价，但把规模显式化并记录

```python
kl_per_sample = -0.5 * torch.sum(
    1 + logvar_latent_clamped - mean_latent.pow(2) - logvar_latent_clamped.exp(),
    dim=-1,
).mean()                                     # [B] → 标量，与 MSE 同量纲
autoenc_loss = (
    nn.MSELoss()(code_vel, vel_target)
    + nn.MSELoss()(decode, decode_target)
    + beta * kl_per_sample
) / self.num_mini_batches
```

注意：**这会改变训练的数值行为**，不能和旧 checkpoint 直接续训。建议新旧两套都跑，对比后再决定主用哪套。

**若坚持用原式**：至少在 `run_meta.json` 里记下 `effective_beta = beta * mini_batch_size`，并在论文/README 里写明"β 与 batch 规模耦合，跨配置需重调"。

### 验收标准

- 固定 seed，同一 β 下把 `num_envs` 从 4096 改到 2048，`KL per sample` 曲线量级不变（新式），或 `effective_beta` 有显式记录（旧式）。

---

## P1-2 没有 posterior collapse 监控，β 没有 warmup

### 问题

DWAQ 的整个卖点是"16 维 latent 编码了地形/摩擦等隐藏状态"。如果 KL 正则把 latent 压成常数，`code` 退化成 3 维速度估计——**训练曲线看起来完全正常**（reward 照样涨），但方法的核心退化成了一个普通的 MLP 策略。

现在的监控项（`docs/DWAQ_vs_Standard_Analysis.md` 第 5 节）只有 `autoenc_loss` 和 `vel_error`，缺最关键的诊断。而且 `beta` 硬编码在 `update(self, beta: float = 1.0)`，runner 调用 `self.alg.update()` 从不传参，**永远是 1.0，没有 warmup**。

### 改法

**(1) 加三项诊断日志**（`dwaq_ppo.py` 的 `update()` 里累加，返回 `loss_dict`）

```python
# 1) 单位化 KL（每样本、每维），判断是否趋于 0
kl_unit = kl_per_sample / (cenet_out_dim - 3)

# 2) latent 的有效维度：对 batch 内 latent 做中心化后算各维方差
latent_centered = mean_latent - mean_latent.mean(dim=0, keepdim=True)
latent_std = latent_centered.std(dim=0)                  # [16]
active_dims = (latent_std > 0.1).sum().item()

# 3) 与地形标签的相关性（最强证据，需要 env 提供 friction/台阶高度标签）
#    corr = |corrcoef(latent[:, i], terrain_label)| 取最大
```

**(2) β 线性 warmup**

```python
def update(self, beta: float = 1.0, kl_warmup_iters: int = 1000, it: int = 0):
    beta_eff = beta * min(1.0, it / kl_warmup_iters)
```

**(3) 监控判据（写进 README）**

| 指标 | 健康 | 警告 | 结论 |
|------|------|------|------|
| `KL per sample` | 稳定在非零值 | 持续下降到 <0.01 | 后验坍缩，方法失效 |
| `active_dims` | ≥ 8 | 3-7 | latent 部分退化 |
| `latent↔地形相关性` | >0.3 | <0.1 | latent 没学到环境信息，卖点不成立 |

这三条是"能不能在论文里说 latent 编码了地形"的**唯一直接证据**。没有它们，那篇 `DWAQ_vs_Standard_Analysis.md` 就只能停留在推测层面。

### 验收标准

- tensorboard 出现 `Loss/kl_per_sample`、`Diag/active_dims`、`Diag/latent_terrain_corr` 三条曲线。
- 跑一次 3000 iter 的训练，能明确回答"latent 有没有死"。

---

## P1-3 域随机化半开

### 问题

`g1_dwaq_config.py:272-307` 当前实际生效的只有：

```python
self.domain_rand.events.randomize_actuator_gains = EventTerm(...)  # ±20% Kp/Kd
```

被注释掉的：

- 动作延迟 `action_delay.enable`（注释里写"0-3 步 = 0-60ms @ 50Hz"）
- 宽摩擦范围 `static (0.2, 1.25) / dynamic (0.15, 1.0)`
- 质心偏移 `±3cm`

而 `docs/DWAQ_vs_Standard_Analysis.md` 第 3 节明确建议加这三样。**动作延迟最关键**：实机 50Hz 控制链（DDS 收发 + PD + 总线）必然有 20-40ms 延迟，仿真里不建模，策略在实机上就会有相位滞后型振荡。

### 改法

按"先延迟、再摩擦、最后质心"的顺序逐步开，每次只开一项并跑完整评测，观察退化幅度：

```python
# 1) 动作延迟（最高优先级）
self.domain_rand.action_delay.enable = True
self.domain_rand.action_delay.params = {"max_delay": 2, "min_delay": 0}   # 先 0-40ms

# 2) 摩擦（次优先）
self.domain_rand.events.physics_material.params["static_friction_range"] = (0.3, 1.2)
self.domain_rand.events.physics_material.params["dynamic_friction_range"] = (0.2, 1.0)

# 3) 质心偏移（最后）
self.domain_rand.events.randomize_com = EventTerm(...)   # ±3cm 起步
```

**注意**：`action_delay` 打开后，`compute_current_observations()` 里 `action = self.action_buffer._circular_buffer.buffer[:, -1, :]` 取到的是**延迟后**的动作而非策略原始输出，与训练时的语义要一致。这里同时也暴露了一个设计问题——直接访问 `DelayBuffer` 的私有字段 `_circular_buffer`，应改为显式提供 `get_last_output()`。

### 验收标准

- 每次只加一项，记录"实机 / sim2sim 成功率变化"对照表。
- README 里有一张表：`配置 | 动作延迟 | 摩擦范围 | 质心 | 上台成功率`，并且写明当前主结果用的是哪一行。

---

## P1-4 评测协议：目前"更适合上台阶"没有证据

### 问题

`docs/DWAQ_vs_Standard_Analysis.md` 是**机制推测 + 配置对比**，结论是"预期效果应显著优于标准 AC"。README 里的"转向 +42%"是单个 run 的观察值。日志里只有 `mean_reward` 和 `mean_episode_length`。

审稿人会问三个问题：**几个 seed？和谁比？比什么指标？** 现在一个都答不上来。

### 改法：建一个独立的评测脚本 `eval_stairs.py`

**评测地形**（与训练地形解耦，固定生成）：

```python
# 每档高度单独一个 sub_terrain，覆盖 5/10/15/20/25 cm
# 每档 20 个起点，命令恒定 vx=0.3 m/s，跑 10 s（500 步）
```

**必须的 baseline**：

| 组 | 说明 | 目的 |
|----|------|------|
| A. 盲走标准 AC | 无 height_scan，无 VAE，MLP 直接吃 obs | 证明 DWAQ 结构本身有用 |
| B. DWAQ | 当前实现 | 主方法 |
| C. DWAQ + 完整域随机化 | P1-3 全开 | 证明鲁棒性来源 |
| D. （可选）带 height_scan 的 AC | 有地形感知 | 给出"盲走"的性能上界，说明差距 |

**指标**：

- **成功率**：走完 N 级台阶且不摔（主指标，按高度分档画曲线）
- **平均前进速度** / 速度追踪误差
- **摔倒率 & 摔倒方向分布**（前倾/后仰/侧倒，能指导硬件改进）
- **能耗** `CoT = E / (m·g·d)`（人形机器人论文常看这个）
- **步态对称性**：左右腿支撑相时长比

**统计**：至少 3 个 seed（0/1/2），报告 `mean ± std`。单个 seed 的差异在 RL 里经常大于方法差异。

### 验收标准

- 一张 `成功率 vs 台阶高度` 折线图，四条曲线（含误差带）。
- 一张汇总表，写进 README 和论文。

---

# 第三部分：P2 — 工程债

## P2-1 观测管线有三份独立实现（sim2real 最大隐患）

### 问题

同一套 96/100 维观测，在三个地方各写了一遍：

| 位置 | 函数 |
|------|------|
| 仿真 | `g1_dwaq_env.py:232` `compute_current_observations()` |
| MuJoCo sim2sim | `legged_lab/scripts/sim2sim_g1_dwaq.py` |
| 实机 | `LeggedLabDeploy/deploy_dwaq.py` |

顺序错了、缩放错了、坐标系错了，**维度还是对的**，仿真里也不会报错。实机走不好时，你无法区分是策略问题还是观测错位。这是 sim2real 掉分的第一大来源。

### 改法：单一 builder + golden test

**步骤 1**：把观测构建抽成纯函数，只依赖原始状态，不依赖仿真对象

```python
def build_actor_obs(
    ang_vel_b, proj_gravity_b, command, joint_pos, joint_vel, last_action,
    leg_phase, cfg, scales,
) -> torch.Tensor:
    """返回 [B, num_obs]。这是唯一的真相来源。"""
```

**步骤 2**：仿真里 dump 一份金标准

```python
# scripts/dump_obs_golden.py
# 固定 seed、固定动作序列跑 N 步，保存：
#   raw_state.pt  : 每步的 ang_vel_b / proj_gravity_b / command / joint_pos / joint_vel / last_action / leg_phase
#   obs_ref.pt    : 仿真侧产出的 [N, num_obs] 观测
```

**步骤 3**：测试用同一份 raw_state 重建观测并逐元素比对

```python
def test_deploy_obs_matches_sim():
    raw = torch.load("golden/raw_state.pt")
    ref = torch.load("golden/obs_ref.pt")
    hist = deque(maxlen=5)
    for t in range(len(ref)):
        o = build_actor_obs(**{k: v[t] for k, v in raw.items()})
        hist.append(o)
        if len(hist) == 5:
            flat = torch.cat(list(hist))            # 最新帧在末尾
            assert torch.allclose(flat, ref[t], atol=1e-6), f"t={t} 观测不一致"
```

**步骤 4**：历史帧顺序单独验证

`CircularBuffer.buffer` 的语义是**最新帧在末尾**，导出侧 `obs[:, -num_obs:]` 取当前帧依赖这个假设。测试里要显式断言顺序，否则某天有人改成 `appendleft`，全局静默错位。

### 验收标准

- `pytest tests/test_obs_consistency.py` 通过。
- 故意把 `joint_pos/joint_vel` 顺序调换，测试必须失败（验证测试本身有效）。

---

## P2-2 实机安全保护

### 问题

现有安全措施：悬挂架 + Select 急停 + 建议先 sim2sim。这是最低限度。RL 策略最危险的行为是**输出突变**（不是稳态走不好，而是突然一脚）。

### 改法（按性价比排序）

1. **启动增益斜坡**：策略输出在前 1 秒从 0 线性放大到 1，防止"策略接管瞬间"的跳变。
2. **动作斜率限幅**：`a_t = clip(a_t, a_{t-1} - Δ, a_{t-1} + Δ)`，`Δ` 按关节分档（髋/膝大、踝小）。
3. **状态看门狗**：`lowstate` 消息超过 2 个控制周期未更新 → 立即切阻尼模式，不要用旧数据外推。
4. **关节速度/力矩上限检查**：超限时该关节的 `kp` 降到 0，避免电机堵转烧毁。
5. **单步动作范数检查**：`||a_t||` 超过训练分布 3σ → 拒绝该帧，沿用上一帧动作（fail-safe）。

前 3 条建议一定做，第 4、5 条视实验条件。

### 验收标准

- 人为拔网线 / 暂停发布 `lowstate`，机器人在 100ms 内进入阻尼。
- 强制策略输出一个大值，被斜率限幅拦住，且日志有记录。

---

## P2-3 仓库卫生

| 问题 | 证据 | 改法 |
|------|------|------|
| `.pyc` 入库 | `unitree_sdk2_python/unitree_sdk2py/__pycache__/` 等 | 加 `.gitignore`，`git rm -r --cached **/__pycache__` |
| 版本说明矛盾 | 根 README：IsaacSim 5.1.0 + IsaacLab 2.3.0；`TienKung-Lab/README.md`：4.5.0 + 2.1.0 | 以实际训练环境为准，统一到一处，另一处删掉 |
| 无依赖锁定 | 无 `requirements.txt` / `environment.yml` / Dockerfile | 导出 `conda env export`，锁 IsaacLab 版本 |
| 引用占位符 | `author = {Your Name}` | 填真实信息 |
| 无 CI / 无测试 | 全项目 0 个测试 | 先加 P2-1 的 golden test，接 GitHub Actions |
| `eval()` 构造策略类 | `dwaq_on_policy_runner.py:90, 111` | 换成显式字典映射 `{"ActorCritic_DWAQ": ActorCritic_DWAQ}` |
| 死代码 | `prev_critic_obs` 全链路存储但 loss 里从未使用 | 二选一：删掉，或真的用它做速度监督（需先回答 P1-1 的时序问题） |

`prev_critic_obs` 这条值得单独说：`step()` 里每帧都算一遍、存进 rollout storage、minibatch generator 也吐出来，最后 `vel_target = critic_obs_batch[:, obs_dim:obs_dim+3]`（**当前** critic obs）——`prev_critic_obs_batch` 完全没参与计算。这是从旧版本改时序（注释说 "fixes 1-step time alignment issue"）留下的残骸，白占显存还误导读者。

另：`g1_dwaq_env.py:267` 把布尔张量 `feet_contact` 直接 `torch.cat` 进浮点列表，依赖 PyTorch 的类型提升。建议显式 `.float()`，并在注释里写明"1=接触"。另外 `feet_contact` 与 `enable_feet_contact_force` 的信息有重叠，是否需要保留值得再想。

---

# 第四部分：关于"完整具身智能框架"

## 现状定位

这个仓库是一个**质量不错的 50Hz 全身运动控制器**：obs → action，盲走、上台阶、sim2sim、实机部署，链路是完整的。

但它离"具身智能框架"差的不是几个模块，而是**一个抽象层**。目前项目里没有：操作（manipulation）、任务表示、语言/视觉输入（README 的 TODO 还挂着"视觉输入集成"）。

## 建议先写一页接口契约，再决定加什么

在堆模块之前，把下面这张表填完。填不完的地方，就是真正该做的工作。

| 层级 | 频率 | 输入 | 输出 | 失败处理 | 现有对应物 |
|------|------|------|------|----------|------------|
| 规划层 | 0.5 Hz | 任务描述、场景图 | 技能序列 | 重新规划 | 无 |
| 技能层 | 5-10 Hz | 目标位姿 / 目标物体 | 速度命令、步态切换请求 | 退回上一技能 / 停下 | 部分（`command_generator`） |
| 控制层 | 50 Hz | 速度命令 + 本体感知 | 29 维关节目标 | 阻尼保护 | ✅ `G1DwaqEnv` + policy |

**几个必须提前想清楚的问题**：

1. **技能切换时怎么不摔**：`walk → step_up → turn` 三套策略各自稳定，切换瞬间呢？建议所有技能共享同一个底层 policy，上层只切换 command 语义，避免策略间跳变。这是人形机器人实机最难的部分，比单个策略难。
2. **频率分层**：50Hz 控制 / 5Hz 技能 / 0.5Hz 规划，每层的观测和动作空间要独立定义，别最后全塞进一个网络端到端吃下去——那样既训不动也没法调试。
3. **任务层的数据从哪来**：你提到"纯 RL 自己训练"，那长时序任务的 reward 怎么设计？纯手工 reward 工程量大且容易被 hack，这里大概率要引入课程学习或示范引导，而不是稀疏 reward + RL 硬磨。

---

# 第五部分：建议的执行顺序

## 第 1 周：止损（P0 + P2-1）

| 天 | 任务 | 产出 |
|----|------|------|
| D1 | P0-1、P0-2、P0-3、P0-4 | 三个 bug 修复，注释对齐 |
| D2 | P0-5 checkpoint 元数据 | 导出不再靠人记维度 |
| D3-D4 | P2-1 单一 builder + golden test | `pytest` 通过，观测一致性有保障 |
| D5 | P2-3 仓库卫生 | 干净环境可复现 |

**本周不做任何算法改动**，只保证"现有结果是对的"。

## 第 2 周：让实验可信（P1）

| 天 | 任务 | 产出 |
|----|------|------|
| D1 | P1-2 诊断日志 + β warmup | 能判断 latent 死活 |
| D2 | P1-1 KL 尺度决策 | 明确新旧两套是否切换 |
| D3-D4 | P1-4 评测脚本 + baseline A/D | 成功率曲线雏形 |
| D5 | P1-3 逐项开域随机化 | 鲁棒性对照表 |

## 之后

- 补齐 baseline B/C 的 3 seed 重复实验
- 若 latent 健康（`active_dims ≥ 8`、`latent↔地形相关性 > 0.3`），可以开始写论文
- 若 latent 已死，先解决坍缩（β warmup 更长、latent 维度调小、加辅助地形预测头），再谈其他
- 框架层：填完第四部分的接口契约表，再决定加视觉还是加操作

---

# 附录 A：审查中确认的事实（供核对）

| 项 | 值 | 来源 |
|----|----|------|
| 物理步长 / 控制频率 | `dt=0.005`，`decimation=4` → **50 Hz** | `base_env_config.py:174` |
| rollout 长度 | `num_steps_per_env = 24` | `base_env_config.py:184` |
| 观测裁剪 | `clip_observations = 100.0` | `base_env_config.py:95` |
| 无步态观测维度 | 3+3+3+29+29+29 = **96** | `g1_dwaq_env.py:245-261` |
| 带步态观测维度 | 96 + 4（左右腿 sin/cos）= **100** | 同上 |
| critic 观测构成 | actor(96/100) + root_lin_vel(3) + feet_contact(2) + feet_pos(6) + feet_vel(6) + feet_force(6) + root_height(1) + height_scan(187) = **307 / 311** | `g1_dwaq_env.py:267-289` |
| 速度监督切片 | `critic_obs[:, num_obs:num_obs+3]` = body 系线速度 | `dwaq_ppo.py:306` |
| 历史帧顺序 | `CircularBuffer.buffer` → **最新帧在末尾** | `export_dwaq_policy.py:102` 依赖此假设 |
| 台阶高度（常规） | 0 - 0.23 m，带 curriculum | `terrain_generator_cfg.py:60-92` |
| 台阶高度（高难） | 0.20 - 0.25 m（`DWAQ_HARD_TERRAINS_CFG`，未启用） | `terrain_generator_cfg.py:294-350` |
| 域随机化实际生效项 | 仅 `randomize_actuator_gains` ±20% | `g1_dwaq_config.py:293-303` |

# 附录 B：改完自检清单

```
□ 传错 --num_obs 时导出脚本报错退出
□ 导出模型与训练策略对拍 < 1e-5，差值打印在日志里
□ tensorboard 有 Loss/kl_per_sample、Diag/active_dims
□ Loss/autoencoder 量级与手算单 batch 值一致
□ grep "禁用步态相位" 无结果
□ checkpoint["meta"] 包含 num_obs / gait_phase_enable
□ pytest tests/test_obs_consistency.py 通过
□ 故意调换 joint_pos/joint_vel 顺序，测试必须失败
□ 拔网线 100ms 内机器人进阻尼
□ 成功率 vs 台阶高度图有 3 条以上曲线 + 误差带
□ README 里有一张域随机化对照表，标明主结果用哪一行
```
