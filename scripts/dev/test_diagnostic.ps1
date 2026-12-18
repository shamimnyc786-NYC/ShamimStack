$body = @{
    prompt = "In one sentence, confirm you are online and report your current active context."
} | ConvertTo-Json -Depth 4

$raw = $null
$elapsed = Measure-Command {
    $raw = Invoke-WebRequest -Uri "http://127.0.0.1:8771/ask" `
        -Method Post `
        -ContentType "application/json; charset=utf-8" `
        -Body $body `
        -TimeoutSec 90
}

[PSCustomObject]@{
    StatusCode = $raw.StatusCode
    ElapsedSec = [math]::Round($elapsed.TotalSeconds, 2)
    RawJson    = $raw.Content
    Reply      = ($raw.Content | ConvertFrom-Json).reply
} | Format-List
