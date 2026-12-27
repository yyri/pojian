' Pojian engineConfig guard - auto start at logon (hidden)
Set ws = CreateObject("WScript.Shell")
ws.CurrentDirectory = "D:\Workspace\qoder\tools\pojian"
ws.Run "D:\apps\Python313\pythonw.exe _pojian_engine_guard.py", 0, False