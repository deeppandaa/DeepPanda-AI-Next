@echo off
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\backend;%ROOT%"
set "PYTHONIOENCODING=utf-8"
"%ROOT%\.venv\Scripts\python.exe" -m tools.dp_mcp_cli chrome-devtools %*
