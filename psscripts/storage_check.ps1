#!/usr/bin/env pwsh
param([switch]$AllDrives)

$drives = if ($AllDrives) { 'C', 'D', 'E' } else { 'C' }

foreach ($drive in $drives) {
    $disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($drive):'"
    $free_gb = [math]::Round($disk.FreeSpace / 1GB, 1)
    $total_gb = [math]::Round($disk.Size / 1GB, 1)
    $used_pct = [math]::Round((1 - $disk.FreeSpace / $disk.Size) * 100, 1)
    Write-Host $drive ':' $free_gb 'GB free /' $total_gb 'GB total (' $used_pct '% used')'
}