@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not defined AGENT_WEB_PORT (
  rem 未显式指定端口时，从 8000 起自动找一个空闲端口：
  rem 典型场景是 8000 已被其他本地服务占用，之前会直接启动失败。
  for /f "delims=" %%P in ('powershell -NoProfile -Command "$p=8000; while($p -lt 8020){$l=[System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback,$p); try{$l.Start();$l.Stop();Write-Output $p; break}catch{$p++}}"') do set "AGENT_WEB_PORT=%%P"
)
if not defined AGENT_WEB_PORT set "AGENT_WEB_PORT=8000"
set "LAUNCH_URL=http://127.0.0.1:%AGENT_WEB_PORT%/"
set "APP_URL=http://127.0.0.1:%AGENT_WEB_PORT%/index.html"

set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

echo ============================================================
echo   LangGraph 研究助手 . 一键启动
echo   本次端口：%AGENT_WEB_PORT%（8000 被占用时会自动顺延）
echo   启动页：%LAUNCH_URL%  （一键启用 + 模型设置）
echo   主界面：%APP_URL%
echo   关闭本窗口即停止服务（Ctrl+C 也可以停止）
echo ============================================================

rem 等后端起来再自动打开浏览器（4 秒后打开启动页）
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 4; Start-Process '%LAUNCH_URL%'"

"%PY%" web.py

if errorlevel 1 (
  echo.
  echo [研究助手] 启动失败。常见原因：
  echo   - 依赖未安装：pip install -r requirements.txt
  echo   - 端口被占用：设置 AGENT_WEB_PORT 后重新运行（例如 set AGENT_WEB_PORT=8001）
  pause
)
endlocal
