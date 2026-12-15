<#
.SYNOPSIS
  Run one PaperLoop daily cycle: isolated Zotero up, one Worker cycle, optional stop.

.DESCRIPTION
  The Worker cycle does four things in order:
    1. reclaim Jobs whose lease lapsed (a crashed previous run);
    2. tick the scheduler (creates the issue for the day being ticked);
    3. build queued Jobs (scaffold + real gateway translation);
    4. flush pending writes into the isolated library.

  Enabling the daily timer is this script's `--enable-schedule` switch: the Worker
  refuses to create issues without it, so a missing flag can never tick silently.

  The gateway key is read from the git-ignored 网关.txt in the project root and only
  ever lives in the Worker process environment.

.EXAMPLE
  ./paperloop_daily.ps1
  ./paperloop_daily.ps1 -StopZotero            # shut the instance down afterwards
  ./paperloop_daily.ps1 -Category cs.LG -MaxCandidates 60
#>
param(
  [ValidateSet('zotero-m1')]
  [string]$Instance = 'zotero-m1',
  [string]$Category = 'cs.AI',
  [int]$MaxCandidates = 200,
  [string]$Model = 'ustc/qwen-flash',
  [int]$Chunk = 1,
  [int]$AuthorizationTimeout = 300,
  [string]$Profile = 'worker/validation/m2-profile.json',
  [bool]$AutoSelect = $true,
  [int]$AutoSelectMax = 1,
  [switch]$Daemon,
  [switch]$StopZotero,
  [switch]$SkipZoteroStart
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$data = Join-Path $PSScriptRoot "$Instance/data"
$bridge = Join-Path $data 'paperloop/bridge'
$ledger = Join-Path $data 'paperloop/ledger.sqlite3'
$pipeline = Join-Path $data 'paperloop/pipeline.json'
$zoteroDb = Join-Path $data 'zotero.sqlite'
$gateway = Join-Path $project '网关.txt'

foreach ($path in @($pipeline, $zoteroDb)) {
  if (-not (Test-Path $path)) { throw "missing $path" }
}
if (-not (Test-Path $gateway)) {
  $gatewayArg = @()
  Write-Warning "网关.txt not found; the Worker will build nothing without PAPERLOOP_TRANSLATOR_* in its environment."
} else {
  $gatewayArg = @('--gateway-file', $gateway, '--gateway-model', $Model, '--gateway-chunk', "$Chunk")
}

function Wait-LocalApi([int]$Seconds = 90) {
  # A plain TCP probe, not Invoke-WebRequest: Zotero's local API drops PowerShell's
  # HTTP client ("connection closed") even though the port serves other clients.
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    $client = $null
    try {
      $client = New-Object System.Net.Sockets.TcpClient
      $client.Connect('127.0.0.1', 23119)
      return 'GQ8niRhtqV07'
    } catch {
      Start-Sleep -Seconds 2
    } finally {
      if ($client) { $client.Close() }
    }
  }
  throw 'isolated Zotero local API did not come up'
}

if (-not $SkipZoteroStart) {
  $running = @(Get-CimInstance Win32_Process -Filter "Name='zotero.exe'" |
               Where-Object { $_.CommandLine -like "*$PSScriptRoot*" })
  if ($running.Count -eq 0) {
    Write-Output 'Starting the isolated Zotero instance...'
    # Start-Process joins -ArgumentList with spaces and does not quote on its
    # own; the project path contains spaces, so pass the script path quoted.
    $launcher = Join-Path $PSScriptRoot 'launch_isolated_zotero.ps1'
    $launcherArg = '"' + $launcher + '"'
    Start-Process -FilePath 'powershell' -ArgumentList @(
      '-NoProfile', '-ExecutionPolicy', 'Bypass',
      '-File', $launcherArg,
      '-Instance', $Instance) -WindowStyle Minimized
  }
  $serverId = Wait-LocalApi
  Write-Output "Zotero local API ready (Server-ID $serverId)"
}

$serveArgs = @(
  '-B', '-m', 'worker.paperloop_worker', 'serve',
  '--root', $bridge, '--ledger', $ledger,
  '--flush-pipeline', $pipeline, '--zotero-db', $zoteroDb,
  '--enable-schedule', '--category', $Category,
  '--max-candidates', "$MaxCandidates",
  '--profile-id', 'live-demo', '--server-id', 'GQ8niRhtqV07',
  '--authorization-timeout', "$AuthorizationTimeout"
) + $gatewayArg

# Scoring profile: without it every candidate is source-only and auto-select has
# nothing gated to pick.
$profilePath = Join-Path $project $Profile
if (Test-Path $profilePath) {
  $serveArgs += @('--profile', $profilePath)
} else {
  Write-Warning "profile not found: $profilePath (candidates stay unscored)"
}
if ($AutoSelect) {
  $serveArgs += @('--auto-select', '--auto-select-max', "$AutoSelectMax")
}
if ($Daemon) {
  Write-Output 'Running the Worker loop (Ctrl-C to stop); scheduling stays enabled for every cycle.'
} else {
  $serveArgs += '--once'
}

Push-Location $project
try {
  & python @serveArgs
  $code = $LASTEXITCODE
} finally {
  Pop-Location
}

if ($StopZotero) {
  & (Join-Path $PSScriptRoot 'stop_isolated_zotero.ps1') -Instance $Instance
}
exit $code
