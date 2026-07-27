# Development startup script
# Starts both backend and frontend in separate terminals

Write-Host "Starting Multimodal AI Tutor..." -ForegroundColor Cyan
Write-Host ""

# Check if Redis is running
try {
    $redisCheck = redis-cli ping 2>&1
    if ($redisCheck -ne "PONG") {
        Write-Host "⚠ Warning: Redis is not responding. Please start Redis server." -ForegroundColor Yellow
        Write-Host "Run: redis-server" -ForegroundColor White
        Write-Host ""
    }
} catch {
    Write-Host "⚠ Warning: Cannot check Redis status. Ensure Redis is running." -ForegroundColor Yellow
    Write-Host ""
}

# Start backend in new terminal
Write-Host "Starting Backend (FastAPI)..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\backend'; .\venv\Scripts\Activate.ps1; Write-Host 'Backend starting on http://localhost:8000' -ForegroundColor Green; uvicorn main:app --reload --host 0.0.0.0 --port 8000"

# Wait a moment
Start-Sleep -Seconds 2

# Start frontend in new terminal
Write-Host "Starting Frontend (Next.js)..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\frontend'; Write-Host 'Frontend starting on http://localhost:3000' -ForegroundColor Green; npm run dev"

Write-Host ""
Write-Host "✓ Services starting..." -ForegroundColor Green
Write-Host ""
Write-Host "Backend:  http://localhost:8000" -ForegroundColor Cyan
Write-Host "Frontend: http://localhost:3000" -ForegroundColor Cyan
Write-Host "Health:   http://localhost:8000/health" -ForegroundColor Cyan
Write-Host ""
Write-Host "Press any key to exit this script (services will keep running)..." -ForegroundColor Gray
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
