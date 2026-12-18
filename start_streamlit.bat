@echo off
cd /d "%~dp0"
"%USERPROFILE%\.venvs\ihunter\Scripts\python.exe" -m streamlit run app.py --server.port 8501 --browser.gatherUsageStats false
