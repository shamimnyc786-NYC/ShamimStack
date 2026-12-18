$askBody = @{
    prompt = "Please dump the exact contents of the 'Foreground Window' and 'Recent Workspace File' details given in your system state."
} | ConvertTo-Json

$askResp = Invoke-RestMethod -Uri "http://127.0.0.1:8771/ask" `
    -Method Post `
    -ContentType "application/json; charset=utf-8" `
    -Body $askBody `
    -TimeoutSec 60

$askResp.reply
