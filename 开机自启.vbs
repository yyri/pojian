' Pojian timeline service - auto start at logon (hidden)
Set ws = CreateObject("WScript.Shell")
ws.CurrentDirectory = "D:\Workspace\qoder\tools\pojian"
ws.Run "D:\apps\Python313\pythonw.exe _pojian_timeline_server.py --port 2024 --interval 1800", 0, False