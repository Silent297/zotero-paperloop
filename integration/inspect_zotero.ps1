$ErrorActionPreference = 'Stop'
$paths = @(
  'C:\Program Files\Zotero\zotero.exe',
  'C:\Program Files (x86)\Zotero\zotero.exe',
  (Join-Path $env:LOCALAPPDATA 'Programs\Zotero\zotero.exe')
)
$installs = foreach ($p in $paths) {
  if (Test-Path $p) {
    $f = Get-Item $p
    [pscustomobject]@{
      Path = $p
      ProductVersion = $f.VersionInfo.ProductVersion
      FileVersion = $f.VersionInfo.FileVersion
    }
  }
}
$running = @(Get-CimInstance Win32_Process -Filter "Name='zotero.exe'" | Select-Object ProcessId, CommandLine)
$result = [pscustomobject]@{
  OS = [System.Environment]::OSVersion.VersionString
  Installs = @($installs)
  Running = $running
  IntegrationRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
  Timestamp = (Get-Date).ToString('o')
}
$json = $result | ConvertTo-Json -Depth 5
$out = Join-Path $PSScriptRoot 'zotero-environment.json'
$json | Set-Content -Path $out -Encoding UTF8
$json
