Option Explicit
Dim shell, fso, scriptDir, logFile, eng, hud, pyw, pwsh, pf7
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' Resolve everything relative to this script's own folder, so the agent
' launches wherever the repo is checked out (no hardcoded user path).
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
logFile = fso.BuildPath(scriptDir, "agent-launch.log")
eng = fso.BuildPath(scriptDir, "hud_engine.py")
hud = fso.BuildPath(scriptDir, "ShamimStack-HUD.ps1")

' Prefer the project venv interpreter; fall back to pythonw.exe on PATH.
pyw = fso.BuildPath(scriptDir, ".venv\Scripts\pythonw.exe")
If Not fso.FileExists(pyw) Then pyw = "pythonw.exe"

' Prefer the standard PowerShell 7 install; fall back to pwsh.exe on PATH.
pwsh = "pwsh.exe"
pf7 = "C:\Program Files\PowerShell\7\pwsh.exe"
If fso.FileExists(pf7) Then pwsh = pf7

On Error Resume Next
If fso.FileExists(eng) Then
    shell.Run Chr(34) & pyw & Chr(34) & " " & Chr(34) & eng & Chr(34), 0, False
End If
WScript.Sleep 1500
If fso.FileExists(hud) Then
    shell.Run Chr(34) & pwsh & Chr(34) & " -STA -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File " & Chr(34) & hud & Chr(34), 0, False
End If
If Err.Number <> 0 Then
    Dim ts: Set ts = fso.OpenTextFile(logFile, 8, True)
    ts.WriteLine Now & " VBS error " & Err.Number & ": " & Err.Description
    ts.Close
End If
