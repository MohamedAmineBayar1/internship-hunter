@echo off
cd /d "%~dp0"
if not exist web\dist\index.html (
  cd web
  npm install
  npm run build
  cd ..
)
start "" http://localhost:8600
"%USERPROFILE%\.venvs\ihunter\Scripts\python.exe" -m uvicorn api.main:app --port 8600 --no-access-log
