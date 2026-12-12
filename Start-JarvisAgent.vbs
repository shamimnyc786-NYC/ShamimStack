Option Explicit
Dim shell, fso, logFile, stackDir, pythonw, engine, hudScript, pwsh
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
stackDir = fso.GetParentFolderName(WScript.ScriptFullName)
logFile = fso.BuildPath(stackDir, "agent-launch.log")
pythonw = fso.BuildPath(stackDir, ".venv\Scripts\pythonw.exe")
engine = fso.BuildPath(stackDir, "hud_engine.py")
hudScript = fso.BuildPath(stackDir, "ShamimStack-HUD.ps1")
pwsh = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%\Microsoft\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe\pwsh.exe")
shell.CurrentDirectory = stackDir
On Error Resume Next
If fso.FileExists(pythonw) And fso.FileExists(engine) Then
    shell.Run Chr(34) & pythonw & Chr(34) & " " & Chr(34) & engine & Chr(34), 0, False
End If
WScript.Sleep 1500
If fso.FileExists(pwsh) And fso.FileExists(hudScript) Then
    shell.Run Chr(34) & pwsh & Chr(34) & " -STA -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File " & Chr(34) & hudScript & Chr(34), 0, False
End If
If Err.Number <> 0 Then
    Dim ts: Set ts = fso.OpenTextFile(logFile, 8, True)
    ts.WriteLine Now & " VBS error " & Err.Number & ": " & Err.Description
    ts.Close
End If
