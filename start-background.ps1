$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$healthUrl = 'http://127.0.0.1:8020/api/health'
try {
    $existing = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
    if ($existing.status -eq 'ok' -and $existing.release -eq 1) {
        Write-Host '服务已经运行：http://127.0.0.1:8020'
        exit 0
    }
} catch {}
$portInUse = Get-NetTCPConnection -LocalPort 8020 -State Listen -ErrorAction SilentlyContinue
if ($portInUse) { throw '8020 端口被其他程序占用，请先核实占用进程。' }
$projectPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$workspacePython = Join-Path (Split-Path $PSScriptRoot -Parent) '.venv/Scripts/python.exe'
if (Test-Path -LiteralPath $projectPython) {
    $servicePython = $projectPython
} elseif (Test-Path -LiteralPath $workspacePython) {
    $servicePython = $workspacePython
} else {
    throw '找不到虚拟环境，请按 README 安装依赖。'
}
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'frontend/dist/index.html'))) {
    throw '网页尚未构建，请在 frontend 中执行 npm ci 和 npm run build。'
}
$serviceData = Join-Path $PSScriptRoot 'data'
New-Item -ItemType Directory -Force -Path $serviceData | Out-Null
$service = Start-Process -FilePath $servicePython -ArgumentList 'scripts/local_service.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $serviceData 'service.stdout.log') -RedirectStandardError (Join-Path $serviceData 'service.stderr.log') -PassThru
for ($attempt = 0; $attempt -lt 20; $attempt++) {
    Start-Sleep -Milliseconds 500
    $service.Refresh()
    if ($service.HasExited) { throw '服务启动失败，请查看 data/service.stderr.log。' }
    try {
        $health = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
        if ($health.status -eq 'ok' -and $health.release -eq 1) {
            Set-Content -LiteralPath (Join-Path $serviceData 'service.pid') -Value $service.Id
            Write-Host '服务已启动：http://127.0.0.1:8020'
            $loginFile = Join-Path $serviceData 'initial-login.txt'
            if (Test-Path -LiteralPath $loginFile) { Write-Host "首次登录信息：$loginFile" }
            exit 0
        }
    } catch {}
}
throw '未能在预期时间内验证服务，请查看 data/service.stderr.log。'
