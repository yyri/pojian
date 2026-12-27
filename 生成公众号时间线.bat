@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 破茧公众号时间线
echo 正在聚合你读过的公众号文章（按发布时间全局排序）...
D:\apps\Python313\python.exe _pojian_timeline.py --per-account 10 --max-accounts 50
echo.
echo 生成完毕，打开时间线页面...
start "" "_pojian_timeline.html"
timeout /t 2 >nul