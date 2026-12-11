param(
  [ValidateSet('zotero-m0', 'zotero-m1')]
  [string]$Instance = 'zotero-m0'
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot $Instance)).Path
$profile = Join-Path $root 'profile'
$data = Join-Path $root 'data'
$exe = 'C:\Program Files\Zotero\zotero.exe'
if (-not (Test-Path $exe)) { throw "Zotero executable not found: $exe" }
if (Get-Process zotero -ErrorAction SilentlyContinue) { throw "A Zotero process is already running; refusing to share the $Instance local API port." }
New-Item -ItemType Directory -Force -Path $profile, $data | Out-Null
$userJs = Get-Content (Join-Path $profile 'user.js') -Raw
$nativeData = $data -replace '/', '\'
$escapedData = $nativeData -replace '\\', '\\'
if ($userJs -notmatch [regex]::Escape($escapedData)) { throw "user.js does not pin the isolated data directory: $escapedData" }
$defaultDb = 'C:\Users\35150\Zotero\zotero.sqlite'
if (Test-Path $defaultDb) {
  $f = Get-Item $defaultDb
  [pscustomobject]@{Path=$f.FullName;Length=$f.Length;LastWriteTime=$f.LastWriteTime.ToString('o')} |
    ConvertTo-Json | Set-Content (Join-Path $root 'default-db-before.json') -Encoding UTF8
}
Write-Output "Starting isolated Zotero 10.0.10 with profile=$profile and data=$data"
& $exe -profile $profile -no-remote -ZoteroDebugText
