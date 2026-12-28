$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$projectPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$workspacePython = Join-Path (Split-Path $PSScriptRoot -Parent) '.venv/Scripts/python.exe'
if (Test-Path -LiteralPath $projectPython) {
    & $projectPython run.py
} elseif (Test-Path -LiteralPath $workspacePython) {
    & $workspacePython run.py
} else {
    Write-Host '请先按 README 创建虚拟环境并安装 requirements.txt。'
    exit 1
}
