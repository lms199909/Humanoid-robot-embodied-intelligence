# Local Isaac Lab replay helper (Windows / D:\Anaconda\envs\isaaclab)
# See ENVIRONMENT_SETUP.md for prerequisites.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\run_local_play.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\run_local_play.ps1 -Terrain stairs -NumEnvs 4
#
# Checks (Isaac Sim 5.1 on Windows):
#   - NVIDIA driver >= 580.88
#   - free VRAM >= 2500 MiB (headless, 1 env)

param(
    [int]$NumEnvs = 1,
    [string]$Terrain = "flat",
    [string]$Task = "oli_dwaq",
    [string[]]$ExtraArgs = @()
)

$ErrorActionPreference = "Stop"
$py = "D:\Anaconda\envs\isaaclab\python.exe"
if (-not (Test-Path $py)) { throw "Python not found: $py" }

$repo = Split-Path -Parent $PSScriptRoot
$work = Join-Path $repo "TienKung-Lab"

$env:OMNI_KIT_ACCEPT_EULA = "YES"

# --- driver check -----------------------------------------------------------
$drv = (nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>$null | Select-Object -First 1)
if ($drv) {
    Write-Host "NVIDIA driver: $($drv.Trim()) (Isaac Sim 5.1 requires >= 580.88 on Windows)"
    $v = [version]($drv.Trim())
    if ($v -lt [version]"580.88") {
        Write-Warning "Driver too old. Update to 580.88+ and reboot before running. Env init can hang on older drivers."
        exit 1
    }
}

# --- free VRAM check --------------------------------------------------------
$mem = (nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2>$null | Select-Object -First 1)
if ($mem) {
    $free = [int]$mem
    Write-Host "Free VRAM: $free MiB"
    if ($free -lt 2500) {
        Write-Warning "Not enough free VRAM (need >= 2500 MiB). Close browsers/chat/remote-desktop apps or reboot."
        exit 1
    }
}

Set-Location $work
& $py "legged_lab\scripts\play.py" --task $Task --num_envs $NumEnvs --headless --terrain $Terrain @ExtraArgs
