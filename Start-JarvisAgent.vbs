Option Explicit
Dim shell, fso, scriptDir, logFile, pyw, engine, pwsh, hud
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
logFile = fso.BuildPath(scriptDir, "agent-launch.log")
On Error Resume Next
pyw = fso.BuildPath(scriptDir, ".venv\Scripts\pythonw.exe")
engine = fso.BuildPath(scriptDir, "hud_engine.py")
If fso.FileExists(pyw) And fso.FileExists(engine) Then
    shell.Run Chr(34) & pyw & Chr(34) & " " & Chr(34) & engine & Chr(34), 0, False
End If
WScript.Sleep 1500
pwsh = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%\Microsoft\WindowsApps\pwsh.exe")
If Not fso.FileExists(pwsh) Then pwsh = "pwsh.exe"
hud = fso.BuildPath(scriptDir, "ShamimStack-HUD.ps1")
If fso.FileExists(hud) Then
    shell.Run Chr(34) & pwsh & Chr(34) & " -STA -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File " & Chr(34) & hud & Chr(34), 0, False
End If
If Err.Number <> 0 Then
    Dim ts: Set ts = fso.OpenTextFile(logFile, 8, True)
    ts.WriteLine Now & " VBS error " & Err.Number & ": " & Err.Description
    ts.Close
End If
