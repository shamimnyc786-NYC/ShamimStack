Option Explicit
Dim shell, fso, logFile
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
logFile = "C:\Users\Shamim\ShamimStack\agent-launch.log"
On Error Resume Next
If fso.FileExists("C:\Users\Shamim\ShamimStack\.venv\Scripts\pythonw.exe") And fso.FileExists("C:\Users\Shamim\ShamimStack\hud_engine.py") Then
    shell.Run Chr(34) & "C:\Users\Shamim\ShamimStack\.venv\Scripts\pythonw.exe" & Chr(34) & " " & Chr(34) & "C:\Users\Shamim\ShamimStack\hud_engine.py" & Chr(34), 0, False
End If
WScript.Sleep 1500
If fso.FileExists("C:\Users\Shamim\AppData\Local\Microsoft\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe\pwsh.exe") And fso.FileExists("C:\Users\Shamim\ShamimStack\ShamimStack-HUD.ps1") Then
    shell.Run Chr(34) & "C:\Users\Shamim\AppData\Local\Microsoft\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe\pwsh.exe" & Chr(34) & " -STA -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File " & Chr(34) & "C:\Users\Shamim\ShamimStack\ShamimStack-HUD.ps1" & Chr(34), 0, False
End If
If Err.Number <> 0 Then
    Dim ts: Set ts = fso.OpenTextFile(logFile, 8, True)
    ts.WriteLine Now & " VBS error " & Err.Number & ": " & Err.Description
    ts.Close
End If