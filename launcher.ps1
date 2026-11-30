# CreatorWatch 启动器：找真实 Python → 建独立虚拟环境 → 装依赖 → 起服务
$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $root

Write-Host "================================================" -ForegroundColor DarkGray
Write-Host "   CreatorWatch  ·  B站 / 抖音 博主更新提醒" -ForegroundColor Cyan
Write-Host "================================================" -ForegroundColor DarkGray

function Test-Python([string]$exe) {
    if (-not $exe) { return $false }
    if (-not (Test-Path -LiteralPath $exe)) { return $false }
    if ($exe -match "WindowsApps|sandbox_runtime|hermes") { return $false }
    try {
        $out = & $exe -c "import sys;print(sys.version_info[0]*100+sys.version_info[1])" 2>$null
        if ($LASTEXITCODE -ne 0) { return $false }
        $line = ($out | Select-Object -First 1)
        if (-not $line) { return $false }
        return ([int]$line.Trim()) -ge 309
    } catch {
        return $false
    }
}

function Find-Python {
    $venvPy = Join-Path $root ".venv\Scripts\python.exe"
    if (Test-Python $venvPy) { return $venvPy }

    $candidates = New-Object System.Collections.ArrayList
    $patterns = @(
        "$env:LOCALAPPDATA\Python\pythoncore-*\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe",
        "$env:ProgramFiles\Python3*\python.exe",
        "${env:ProgramFiles(x86)}\Python3*\python.exe",
        "C:\Python3*\python.exe"
    )
    foreach ($p in $patterns) {
        Get-ChildItem -Path $p -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending |
            ForEach-Object { [void]$candidates.Add($_.FullName) }
    }

    foreach ($c in (Get-Command python -All -ErrorAction SilentlyContinue)) {
        if ($c.Source -match "WindowsApps|sandbox_runtime|hermes") { continue }
        [void]$candidates.Add($c.Source)
    }

    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            $real = (& py -3 -c "import sys;print(sys.executable)" 2>$null) | Select-Object -First 1
            if ($real) { [void]$candidates.Add($real.Trim()) }
        } catch { }
    }

    foreach ($c in $candidates) {
        if (Test-Python $c) { return $c }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Host ""
    Write-Host "[!] 没找到可用的 Python 3.9+" -ForegroundColor Red
    Write-Host "    去 python.org 装一个 Python（3.12 / 3.13 都行），安装时勾选 Add python.exe to PATH"
    Write-Host "    装完再双击一次 启动_Windows.bat 就好"
    Write-Host ""
    Read-Host "按回车关闭"
    exit 1
}
Write-Host "[1/3] 用这个 Python：$python"

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Python $venvPy)) {
    Write-Host "[2/3] 第一次运行，创建独立运行环境（不动系统里的 Python）……"
    & $python -m venv (Join-Path $root ".venv")
    if (-not (Test-Python $venvPy)) {
        Write-Host "[!] 创建虚拟环境失败，把上面的报错发我看看" -ForegroundColor Red
        Read-Host "按回车关闭"
        exit 1
    }
}

$needInstall = $true
try {
    & $venvPy -c "import flask, requests, playwright" 2>$null
    if ($LASTEXITCODE -eq 0) { $needInstall = $false }
} catch { $needInstall = $true }

if ($needInstall) {
    Write-Host "[2/3] 安装依赖（只有第一次，约 1～2 分钟）……"
    & $venvPy -m pip install -r (Join-Path $root "requirements.txt") -i https://pypi.tuna.tsinghua.edu.cn/simple
    if ($LASTEXITCODE -ne 0) {
        Write-Host ""
        Write-Host "[!] 依赖装不上，多半是网络问题。检查网络/代理后可重试" -ForegroundColor Red
        Read-Host "按回车关闭"
        exit 1
    }
} else {
    Write-Host "[2/3] 依赖已就绪"
}

Write-Host "[3/3] 启动服务，稍后会自动打开 http://127.0.0.1:5151"
Write-Host "      这个小窗口别关；要停止就按 Ctrl+C 或直接关掉窗口"
Write-Host ""

& $venvPy (Join-Path $root "app.py") --open
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "[!] 程序退出了（退出码 $LASTEXITCODE），把上面的报错发我看看" -ForegroundColor Red
    Read-Host "按回车关闭"
}
