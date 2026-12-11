param(
  [ValidateSet('zotero-m0', 'zotero-m1')]
  [string]$Instance = 'zotero-m0'
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot $Instance)).Path
$needle = $root -replace '\\', '\\'
$processes = @(Get-CimInstance Win32_Process -Filter "Name='zotero.exe'" | Where-Object { $_.CommandLine -like "*$root*" })
if ($processes.Count -eq 0) {
  Write-Output 'No isolated Zotero process found.'
  exit 0
}
foreach ($process in $processes) {
  if ($process.CommandLine -notmatch '-profile') {
    Write-Output "Skipping content process $($process.ProcessId)"
    continue
  }
  Write-Output "Stopping isolated Zotero main process $($process.ProcessId)"
  Stop-Process -Id $process.ProcessId -Force
}
Start-Sleep -Milliseconds 750
$remaining = @(Get-CimInstance Win32_Process -Filter "Name='zotero.exe'" | Where-Object { $_.CommandLine -like "*$root*" })
if ($remaining.Count -gt 0) {
  throw "Isolated Zotero processes remain: $($remaining.ProcessId -join ', ')"
}
Write-Output 'Isolated Zotero stopped.'
