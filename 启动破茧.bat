@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 破茧（公众号时间线 + 文章直开）

rem 时间线服务：若 2024 端口未监听则后台启动
netstat -ano | findstr ":2024 " | findstr "LISTENING" >nul
if errorlevel 1 (
  echo 启动公众号时间线服务 http://localhost:2024 ...
  start "破茧时间线服务" /min D:\apps\Python313\python.exe _pojian_timeline_server.py --port 2024 --interval 1800
  timeout /t 3 >nul
) else (
  echo 时间线服务已在运行。
)

echo.
echo 启动破茧（需管理员权限以设置代理/证书）...
echo 点开公众号文章将自动打开时间线页面。
echo.
pojian.exe
pause