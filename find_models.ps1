Get-ChildItem -Path 'C:\Users\Shamim' -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Length -gt 4GB -and ($_.Extension -eq '.gguf' -or $_.DirectoryName -match 'blobs') } |
    Select-Object @{N='SizeGB';E={[math]::Round($_.Length/1GB,2)}}, Name, FullName |
    Sort-Object SizeGB |
    Format-Table -AutoSize
