# G1DWAQ_Lab 拆分装脚本(Phase 3B)
# 必须在 torch==2.7.0+cu128 装完后执行
# 使用: powershell -ExecutionPolicy Bypass -File setup_isaaclab_phase3b.ps1

$ErrorActionPreference = 'Stop'
$pip = "D:\Anaconda\envs\isaaclab\python.exe -m pip"

function RunPip {
    param([string[]]$Args, [string]$Phase)
    Write-Host ""
    Write-Host "--- $Phase ---" -ForegroundColor Yellow
    $p = Start-Process -FilePath "D:\Anaconda\envs\isaaclab\python.exe" `
        -ArgumentList @("-m", "pip") + $Args `
        -NoNewWindow -PassThru -Wait `
        -RedirectStandardOutput "$env:TEMP\pip_${Phase}_stdout.log" `
        -RedirectStandardError "$env:TEMP\pip_${Phase}_stderr.log"
    if ($p.ExitCode -eq 0) {
        Write-Host "OK: $Phase" -ForegroundColor Green
    } else {
        Write-Host "FAILED: $Phase (exit $p.ExitCode)" -ForegroundColor Red
        Write-Host "  stderr (last 20 lines):"
        Get-Content "$env:TEMP\pip_${Phase}_stderr.log" -Tail 20 -ErrorAction SilentlyContinue
    }
}

# ==========================================
# Phase 3B-2: 装基础 + warp-lang
# ==========================================
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Phase 3B-2: 基础 + warp-lang"
Write-Host "==========================================" -ForegroundColor Cyan

RunPip -Args @("install", "--no-deps",
    "numpy==1.26.4",
    "packaging==23.2",
    "wheel==0.45.1",
    "filelock==4.1.1",
    "typing-extensions==4.16.0",
    "pyyaml==6.0.2",
    "fsspec==2024.6.1",
    "requests==2.32.3",
    "tqdm==4.67.1",
    "rich==13.9.4",
    "tomli==2.2.1",
    "toml"
) -Phase "base"

RunPip -Args @("install", "warp-lang==1.18.0") -Phase "warplang"

# ==========================================
# Phase 3B-3: 装 Isaac Lab + Isaac Sim 核心子包
# ==========================================
Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Phase 3B-3: Isaac Lab + Isaac Sim 核心子包"
Write-Host "==========================================" -ForegroundColor Cyan

# Isaac Lab 主包
RunPip -Args @("install", "--no-deps", "isaaclab==2.3.2.post1") -Phase "isaaclab"

# Isaac Sim 最小核心子包(避开 3.4 GB extscache)
RunPip -Args @("install", "--no-deps", "isaacsim-kernel==5.1.0.0") -Phase "isaacsim-kernel"
RunPip -Args @("install", "--no-deps", "isaacsim-core==5.1.0.0") -Phase "isaacsim-core"
RunPip -Args @("install", "--no-deps", "isaacsim-app==5.1.0.0") -Phase "isaacsim-app"
RunPip -Args @("install", "--no-deps", "isaacsim-storage==5.1.0.0") -Phase "isaacsim-storage"

# rsl-rl-lib(NVIDIA 官方版,被 isaaclab 依赖)
RunPip -Args @("install", "--no-deps", "rsl-rl-lib==3.0.1") -Phase "rsl-rl-lib"

# ==========================================
# Phase 3B-4: 装 legged_lab 和 rsl_rl editable
# ==========================================
Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Phase 3B-4: legged_lab + rsl_rl editable"
Write-Host "==========================================" -ForegroundColor Cyan

Push-Location 'E:\Humanoid-robot-embodied-intelligence\G1DWAQ_Lab-main\TienKung-Lab'
RunPip -Args @("install", "--no-deps", "-e", ".") -Phase "legged_lab-editable"
Pop-Location

Push-Location 'E:\Humanoid-robot-embodied-intelligence\G1DWAQ_Lab-main\TienKung-Lab\rsl_rl'
RunPip -Args @("install", "--no-deps", "-e", ".") -Phase "rsl_rl-editable"
Pop-Location

# ==========================================
# Phase 3B-5: 补必需的额外包
# ==========================================
Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Phase 3B-5: 补必需的额外包"
Write-Host "==========================================" -ForegroundColor Cyan

RunPip -Args @("install",
    "pynput",
    "mujoco==3.3.2",
    "mujoco-python-viewer",
    "matplotlib",
    "gymnasium==1.2.0",
    "h5py==3.16.0",
    "hydra-core==1.3.2",
    "tensorboard==2.21.0",
    "onnx==1.23.2",
    "onnxscript==0.7.2",
    "numba==0.68.0",
    "hidapi==0.14.0.post2",
    "tensordict==0.14.3",
    "GitPython==3.2.0",
    "jinja2==3.1.6",
    "prettytable==3.3.0",
    "flatdict==4.0.0",
    "junitparser==5.0.3",
    "flaky==3.8.1",
    "protobuf==7.36.2",
    "scipy",
    "transformers",
    "einops",
    "trimesh",
    "pyglet<2",
    "cloudpickle>=1.2.0",
    "moviepy",
    "asttokens",
    "pytest",
    "pytest-mock"
) -Phase "extras"

# ==========================================
# Phase 6: 验证 import
# ==========================================
Write-Host ""
Write-Host "==========================================" -ForegroundColor Green
Write-Host "Phase 6: 验证 import"
Write-Host "==========================================" -ForegroundColor Green

& 'D:\Anaconda\envs\isaaclab\python.exe' -c @'
import sys
print(f"Python: {sys.version}")

results = {}
for name in ["torch", "isaaclab", "isaacsim", "legged_lab", "rsl_rl", "warp", "omni", "carb"]:
    try:
        mod = __import__(name)
        ver = getattr(mod, "__version__", "(no __version__)")
        results[name] = f"OK ({ver})"
    except Exception as e:
        results[name] = f"FAIL: {e}"

for k, v in results.items():
    marker = "[+]" if v.startswith("OK") else "[-]"
    print(f"{marker} {k}: {v}")
'@

Write-Host ""
Write-Host "DONE" -ForegroundColor Green
