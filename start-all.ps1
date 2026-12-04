# TenderOS — запуск локального окружения.
# PostgreSQL, stunnel и Memurai запускаются в отдельных окнах.
# Backend мигрируется и регистрирует источники ДО запуска API и Celery.
#
# Пути к локальным зависимостям можно переопределить параметрами:
# .\start-all.ps1 -PgBin "D:\PostgreSQL\bin" -PgData "D:\PostgreSQL\data" ...
# Каталоги backend/frontend определяются относительно расположения этого файла.

[CmdletBinding()]
param(
    [string]$PgBin = "C:\Users\tender.GK\Documents\pgsql\pgsql\bin",
    [string]$PgData = "C:\Users\tender.GK\Documents\pgsql\data",
    [string]$PgLog = "C:\Users\tender.GK\Documents\pgsql\postgres.log",
    [string]$TunnelDir = "C:\Users\tender.GK\Documents\eis-tunnel\stunnel-msspi\stunnel-msspi",
    [string]$TunnelConf = "C:\Users\tender.GK\Documents\eis-tunnel\stunnel.conf",
    [string]$RedisDir = "C:\Users\tender.GK\Documents\memurai-portable\tools",
    [string]$RedisConf = "C:\Users\tender.GK\Documents\memurai-portable\memurai.conf"
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"

function ConvertTo-PSLiteral([string]$Value) {
    return "'" + $Value.Replace("'", "''") + "'"
}

function Start-ConsoleWindow([string]$Title, [string]$WorkingDirectory, [string]$Command) {
    $dir = ConvertTo-PSLiteral $WorkingDirectory
    $script = "`$Host.UI.RawUI.WindowTitle = $(ConvertTo-PSLiteral $Title); Set-Location -LiteralPath $dir; $Command"
    Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $script
    ) | Out-Null
}

function Test-TcpPort([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $pending = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        if (-not $pending.AsyncWaitHandle.WaitOne(1000)) { return $false }
        $client.EndConnect($pending)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

function Wait-TcpPort([int]$Port, [int]$TimeoutSeconds, [string]$ServiceName) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-TcpPort $Port) { return }
        Start-Sleep -Seconds 1
    }
    throw "$ServiceName не открыл порт $Port за $TimeoutSeconds секунд."
}

# Проверяем пути до запуска процессов, чтобы не оставлять частично поднятое окружение.
$requiredPaths = @(
    (Join-Path $PgBin "pg_ctl.exe"),
    (Join-Path $PgBin "pg_isready.exe"),
    (Join-Path $PgData "PG_VERSION"),
    (Join-Path $TunnelDir "stunnel-msspi.exe"),
    $TunnelConf,
    (Join-Path $RedisDir "memurai.exe"),
    $RedisConf,
    (Join-Path $BackendDir "requirements.txt"),
    (Join-Path $FrontendDir "package.json")
)
foreach ($path in $requiredPaths) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Не найден обязательный файл: $path"
    }
}

$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $PythonExe)) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonCommand) { throw "Python не найден. Создайте backend\.venv или добавьте python в PATH." }
    $PythonExe = $pythonCommand.Source
}

Write-Host "1/7: PostgreSQL..." -ForegroundColor Cyan
$pgCtl = ConvertTo-PSLiteral (Join-Path $PgBin "pg_ctl.exe")
$pgDataLiteral = ConvertTo-PSLiteral $PgData
$pgLogLiteral = ConvertTo-PSLiteral $PgLog
Start-ConsoleWindow "TenderOS - PostgreSQL" $PgBin "& $pgCtl start -D $pgDataLiteral -l $pgLogLiteral"
Wait-TcpPort -Port 5432 -TimeoutSeconds 45 -ServiceName "PostgreSQL"

Write-Host "2/7: Миграции и регистрация источников..." -ForegroundColor Cyan
Push-Location $BackendDir
try {
    & $PythonExe -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Alembic завершился с кодом $LASTEXITCODE. Запуск остановлен." }

    & $PythonExe -m app.seed_sources
    if ($LASTEXITCODE -ne 0) { throw "Регистрация источников завершилась с кодом $LASTEXITCODE. Запуск остановлен." }
}
finally {
    Pop-Location
}

Write-Host "3/7: GOST-TLS туннель (stunnel-msspi)..." -ForegroundColor Cyan
$tunnelExe = ConvertTo-PSLiteral (Join-Path $TunnelDir "stunnel-msspi.exe")
$tunnelConfLiteral = ConvertTo-PSLiteral $TunnelConf
Start-ConsoleWindow "TenderOS - GOST TLS" $TunnelDir "& $tunnelExe $tunnelConfLiteral"

Write-Host "4/7: Redis (Memurai, брокер Celery)..." -ForegroundColor Cyan
$redisExe = ConvertTo-PSLiteral (Join-Path $RedisDir "memurai.exe")
$redisConfLiteral = ConvertTo-PSLiteral $RedisConf
Start-ConsoleWindow "TenderOS - Redis" $RedisDir "& $redisExe $redisConfLiteral"
Wait-TcpPort -Port 6379 -TimeoutSeconds 30 -ServiceName "Redis/Memurai"

Write-Host "5/7: Backend (uvicorn)..." -ForegroundColor Cyan
$pythonLiteral = ConvertTo-PSLiteral $PythonExe
Start-ConsoleWindow "TenderOS - Backend" $BackendDir "& $pythonLiteral -m uvicorn app.main:app --reload"

Write-Host "6/7: Celery worker и beat..." -ForegroundColor Cyan
Start-ConsoleWindow "TenderOS - Celery worker" $BackendDir "& $pythonLiteral -m celery -A app.celery_app.celery_app worker --loglevel=INFO --pool=solo"
Start-ConsoleWindow "TenderOS - Celery beat" $BackendDir "& $pythonLiteral -m celery -A app.celery_app.celery_app beat --loglevel=INFO"

Write-Host "7/7: Frontend (Vite)..." -ForegroundColor Cyan
Start-ConsoleWindow "TenderOS - Frontend" $FrontendDir "npm run dev"

Write-Host ""
Write-Host "Окружение запущено. Открой http://localhost:5173" -ForegroundColor Green
Write-Host "Проверь окна PostgreSQL, Redis, Backend, Celery worker и Celery beat." -ForegroundColor Yellow
Write-Host "Плановые задачи синхронизации выполняются Celery beat с интервалом 15 минут." -ForegroundColor Yellow
