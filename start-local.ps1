# TenderOS — локальный запуск на Windows.
# Docker: PostgreSQL + OpenSearch + Redis. Python на хосте: API + Celery.
# Frontend: Vite. При наличии stunnel-msspi автоматически подключается ЕИС.
[CmdletBinding()]
param(
    [string]$TunnelDir = "$($env:USERPROFILE)\\Documents\\eis-tunnel\\stunnel-msspi\\stunnel-msspi",
    [string]$TunnelConf = "$($env:USERPROFILE)\\Documents\\eis-tunnel\\stunnel.conf",
    [switch]$SkipEisTunnel,
    [switch]$CheckEis,
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python = Join-Path $Backend ".venv\\Scripts\\python.exe"

function Start-Console([string]$Title, [string]$Directory, [string]$Command) {
    $qDir = "'" + $Directory.Replace("'", "''") + "'"
    $qTitle = "'" + $Title.Replace("'", "''") + "'"
    $body = "`$Host.UI.RawUI.WindowTitle = $qTitle; Set-Location -LiteralPath $qDir; $Command"
    Start-Process powershell.exe -ArgumentList @(
        "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $body
    ) | Out-Null
}

function Wait-DockerHealthy([string[]]$Names, [int]$TimeoutSeconds = 150) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $states = @()
        foreach ($name in $Names) {
            $state = docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' $name 2>$null
            $states += "$name=$state"
        }
        if (($states | Where-Object { $_ -notmatch '=healthy$' }).Count -eq 0) { return }
        Start-Sleep -Seconds 3
    } while ((Get-Date) -lt $deadline)
    docker compose ps
    throw "Не все контейнеры перешли в healthy: $($states -join ', ')"
}

function Wait-Http([string]$Url, [int]$TimeoutSeconds = 90) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        try {
            $response = Invoke-RestMethod -Uri $Url -TimeoutSec 3
            if ($null -ne $response) { return }
        } catch { Start-Sleep -Seconds 2 }
    } while ((Get-Date) -lt $deadline)
    throw "Сервис не ответил: $Url"
}

if (-not (Test-Path (Join-Path $Root "docker-compose.yml"))) { throw "Не найден docker-compose.yml" }
if (-not (Test-Path (Join-Path $Backend ".env"))) { throw "Не найден backend\.env. Скопируйте backend\.env.example в backend\.env и задайте секреты." }
if (-not (Test-Path $Python)) { throw "Не найден backend\\.venv. Сначала создайте окружение и установите backend\\requirements.txt." }
if (-not (Test-Path (Join-Path $Frontend "package.json"))) { throw "Не найден frontend\\package.json" }

Write-Host "1/6 — проверка Docker Desktop" -ForegroundColor Cyan
docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker Engine недоступен. Запустите Docker Desktop и дождитесь состояния Engine running." }

Write-Host "2/6 — запуск PostgreSQL, OpenSearch и Redis" -ForegroundColor Cyan
Push-Location $Root
try {
    docker compose up -d postgres opensearch redis
    if ($LASTEXITCODE -ne 0) { throw "docker compose завершился с ошибкой." }
    Wait-DockerHealthy @("tender_postgres", "tender_opensearch", "tender_redis")
} finally { Pop-Location }

if (-not $SkipEisTunnel) {
    $tunnelRoot = Join-Path $env:USERPROFILE "Documents\eis-tunnel"
    $tunnelExe = Join-Path $TunnelDir "stunnel-msspi.exe"
    if (-not (Test-Path $tunnelExe) -and (Test-Path $tunnelRoot)) {
        $foundExe = Get-ChildItem -Path $tunnelRoot -Filter "stunnel-msspi.exe" -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($foundExe) { $tunnelExe = $foundExe.FullName; $TunnelDir = $foundExe.DirectoryName }
    }
    if (-not (Test-Path $TunnelConf) -and (Test-Path $tunnelRoot)) {
        $foundConf = Get-ChildItem -Path $tunnelRoot -Filter "stunnel.conf" -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($foundConf) { $TunnelConf = $foundConf.FullName }
    }

    if ((Test-Path $tunnelExe) -and (Test-Path $TunnelConf)) {
        Write-Host "3/6 — проверка GOST-TLS туннеля ЕИС" -ForegroundColor Cyan
        $connected = $false
        $probe = New-Object System.Net.Sockets.TcpClient
        try {
            $pending = $probe.BeginConnect("127.0.0.1", 8443, $null, $null)
            if ($pending.AsyncWaitHandle.WaitOne(700)) { $probe.EndConnect($pending); $connected = $true }
        } catch {} finally { $probe.Close() }

        if (-not $connected) {
            Start-Console "TenderOS — EIS tunnel" $TunnelDir "& '$tunnelExe' '$TunnelConf'"
            $deadline = (Get-Date).AddSeconds(30)
            do {
                $client = New-Object System.Net.Sockets.TcpClient
                try {
                    $pending = $client.BeginConnect("127.0.0.1", 8443, $null, $null)
                    if ($pending.AsyncWaitHandle.WaitOne(700)) { $client.EndConnect($pending); $connected = $true }
                } catch {} finally { $client.Close() }
                if (-not $connected) { Start-Sleep -Seconds 1 }
            } while (-not $connected -and (Get-Date) -lt $deadline)
        } else {
            Write-Host "Используется уже запущенный туннель на 127.0.0.1:8443."
        }
        if (-not $connected) { throw "stunnel-msspi не открыл 127.0.0.1:8443. Проверьте конфигурацию и сертификат." }
        $curl = (Get-Command curl.exe -ErrorAction Stop).Source
        $env:EIS_BASE_URL = "http://127.0.0.1:8443/eis-integration/services"
        $env:EIS_CURL_BINARY = $curl
        $env:EIS_CURL_EXTRA_ARGS = ""
    } else {
        Write-Warning "Туннель ЕИС не найден; API запустится, но синхронизация ЕИС будет недоступна. Пути: $tunnelExe ; $TunnelConf"
    }
} else {
    Write-Host "3/6 — туннель ЕИС пропущен" -ForegroundColor DarkGray
}

Write-Host "4/6 — миграции базы данных и реестр источников" -ForegroundColor Cyan
Push-Location $Backend
try {
    & $Python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Миграции Alembic завершились с ошибкой." }
    & $Python -m app.seed_sources
    if ($LASTEXITCODE -ne 0) { throw "Регистрация источников завершилась с ошибкой." }
} finally { Pop-Location }

Write-Host "5/6 — запуск API и фоновых задач" -ForegroundColor Cyan
$qPython = "'" + $Python.Replace("'", "''") + "'"
Start-Console "TenderOS — Backend" $Backend "& $qPython -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
Wait-Http "http://127.0.0.1:8000/api/health"
Start-Console "TenderOS — Celery worker" $Backend "& $qPython -m celery -A app.celery_app.celery_app worker --loglevel=INFO --pool=solo"
Start-Console "TenderOS — Celery beat" $Backend "& $qPython -m celery -A app.celery_app.celery_app beat --loglevel=INFO"

if (-not $SkipFrontend) {
    Write-Host "6/6 — запуск frontend" -ForegroundColor Cyan
    if (-not (Test-Path (Join-Path $Frontend "node_modules"))) {
        Push-Location $Frontend
        try { npm ci; if ($LASTEXITCODE -ne 0) { throw "npm ci завершился с ошибкой." } }
        finally { Pop-Location }
    }
    Start-Console "TenderOS — Frontend" $Frontend "npm run dev"
}

if ($CheckEis) {
    Write-Host "Проверка реального обмена с ЕИС 44-ФЗ/223-ФЗ" -ForegroundColor Cyan
    Push-Location $Backend
    try {
        & $Python "scripts/check_eis_connection.py" --include-protocols
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Проверка ЕИС завершилась с ошибками. Сервисы TenderOS продолжают работать; проверьте token, регионы и GOST-TLS."
        }
    } finally { Pop-Location }
}

Write-Host ""
Write-Host "TenderOS запущен: http://localhost:5173" -ForegroundColor Green
Write-Host "API: http://localhost:8000/docs | Health: http://localhost:8000/api/health" -ForegroundColor Green
Write-Host "Планировщик выполняет синхронизацию, мониторинг ключей и обработку документов автоматически." -ForegroundColor Green
Write-Host "Проверка ЕИС вручную: .\\start-local.ps1 -CheckEis" -ForegroundColor DarkGray
