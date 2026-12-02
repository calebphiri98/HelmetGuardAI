$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$old = Join-Path $env:USERPROFILE 'Downloads\HelmetDetection'
$py = Join-Path $old '.venv\Scripts\python.exe'
if (!(Test-Path $py)) {
    $py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (!(Test-Path $py)) {
        Write-Host 'Existing environment not found. Creating a local virtual environment...' -ForegroundColor Yellow
        py -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python environment creation failed.' }
        & $py -m pip install -r requirements-full.txt
        if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. See README.md.' }
    }
}
Write-Host "Using Python: $py" -ForegroundColor Cyan
& $py -c "import cv2, torch, ultralytics; print('OpenCV',cv2.__version__,'| PyTorch',torch.__version__)"
if ($LASTEXITCODE -ne 0) {
    Write-Host 'AI dependency import failed. If this is a new environment, install requirements-full.txt. If OpenCV fails on Windows N, check Media Feature Pack first.' -ForegroundColor Yellow
    throw 'See README.md for recovery. Existing AI packages were not changed automatically.'
}
& $py -c "import importlib.util, sys; sys.exit(0 if all(importlib.util.find_spec(x) for x in ('fastapi','uvicorn','multipart','dotenv','psycopg','psycopg_pool')) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing the small web backend dependencies only (internet required once).' -ForegroundColor Yellow
    & $py -m pip install -r requirements-web.txt
    if ($LASTEXITCODE -ne 0) { throw 'Web dependency installation failed.' }
}
& $py check_database.py
if ($LASTEXITCODE -ne 0) { throw 'Database check failed. Verify your .env configuration and connection.' }
& $py admin_auth.py setup
if ($LASTEXITCODE -ne 0) { throw 'Administrator setup did not complete. Run start.cmd again.' }
$env:OPENCV_VIDEOIO_PRIORITY_MSMF = '0'
$env:OPENCV_VIDEOIO_PRIORITY_DSHOW = '9999'
$env:YOLO_OFFLINE = 'true'
Write-Host 'Entrance: http://127.0.0.1:8765/ | Dashboard: http://127.0.0.1:8765/admin (Ctrl+C to stop)' -ForegroundColor Green
& $py -m uvicorn app:app --host 127.0.0.1 --port 8765
