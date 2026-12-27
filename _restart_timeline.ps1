$ErrorActionPreference = 'SilentlyContinue'
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.CommandLine -like '*_pojian_timeline_server.py*' } | ForEach-Object {
  Write-Host "停止旧时间线服务 PID $($_.ProcessId)"
  Stop-Process -Id $_.ProcessId -Force
}
Start-Sleep -Seconds 2
$ws = New-Object -ComObject WScript.Shell
$ws.CurrentDirectory = 'D:\Workspace\qoder\tools\pojian'
$ws.Run('D:\apps\Python313\pythonw.exe _pojian_timeline_server.py --port 2024 --interval 1800', 0, $false)
Write-Host '已重启时间线服务'