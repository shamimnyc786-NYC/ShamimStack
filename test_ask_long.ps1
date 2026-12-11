$askBody = @{
    prompt = "Please read your context and repeat EXACTLY what is written for Foreground Window and Recent Workspace File."
} | ConvertTo-Json

$askResp = Invoke-RestMethod -Uri "http://127.0.0.1:8771/ask" `
    -Method Post `
    -ContentType "application/json; charset=utf-8" `
    -Body $askBody `
    -TimeoutSec 150

Write-Host "`n==== RESPONSE ===="
$askResp.reply
