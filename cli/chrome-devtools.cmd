@echo off
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\backend;%ROOT%"
set "PYTHONIOENCODING=utf-8"
"%ROOT%\.venv\Scripts\python.exe" "%ROOT%\tools\dp_mcp_cli.py" chrome-devtools %*
