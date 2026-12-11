@echo off
rem Double-click: local private Heretic agent. Pass -Cloud to route via FreeLLMAPI.
pwsh -NoProfile -ExecutionPolicy Bypass -NoExit -File "%~dp0Start-HereticAgent.ps1" %*
