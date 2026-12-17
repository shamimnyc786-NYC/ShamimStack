Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "E:\Workspaces\ShamimStack\assistant"
sh.Run """C:\Users\Shamim\AppData\Local\Microsoft\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe\pwsh.exe"" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""E:\Workspaces\ShamimStack\assistant\Launch-JarvisChiefOfStaff.ps1""", 0, False
