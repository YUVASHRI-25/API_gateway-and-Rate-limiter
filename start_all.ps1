# Start all 4 backend services and API Gateway locally.
# PostgreSQL and Redis must already be running.

$root = $PSScriptRoot

# Use the project virtual environment
$Python = Join-Path $root ".venv\Scripts\python.exe"

# Verify virtual environment exists
if (-not (Test-Path $Python)) {
    Write-Host "ERROR: Virtual environment not found!" -ForegroundColor Red
    Write-Host "Create it first using: py -m venv .venv"
    exit 1
}

$processes = @(
    @{ Name = "User Service (8001)";    Dir = "backend\services\user_service";    Port = 8001; App = "main:app" },
    @{ Name = "Product Service (8002)"; Dir = "backend\services\product_service"; Port = 8002; App = "main:app" },
    @{ Name = "Order Service (8003)";   Dir = "backend\services\order_service";   Port = 8003; App = "main:app" },
    @{ Name = "Payment Service (8004)"; Dir = "backend\services\payment_service"; Port = 8004; App = "main:app" },
    @{ Name = "API Gateway (8000)";     Dir = "backend\gateway";                  Port = 8000; App = "app.main:app" }
)

foreach ($p in $processes) {
    $workDir = Join-Path $root $p.Dir

    if (-not (Test-Path $workDir)) {
        Write-Host "ERROR: Directory not found: $workDir" -ForegroundColor Red
        continue
    }

    Write-Host "Starting $($p.Name)..." -ForegroundColor Cyan

    $command = "Set-Location -LiteralPath '$workDir'; & '$Python' -m uvicorn $($p.App) --host 0.0.0.0 --port $($p.Port)"

    Start-Process powershell.exe -ArgumentList @(
        "-NoExit",
        "-Command",
        $command
    )
}

Write-Host "`nStartup commands sent!" -ForegroundColor Green
Write-Host "Gateway Health: http://localhost:8000/health"
Write-Host "Frontend: http://localhost:5173"
