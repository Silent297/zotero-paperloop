<#
.SYNOPSIS
  Register (or refresh) the Windows task that runs one PaperLoop cycle every day.

.DESCRIPTION
  The task calls integration/paperloop_daily.ps1, which starts the isolated Zotero
  and runs one Worker cycle (tick -> build -> flush). StartWhenAvailable means a
  missed run (machine asleep) is executed once the machine is back, and the
  trigger only fires while the user is logged on because Zotero needs a profile.

.EXAMPLE
  ./register_daily_task.ps1
  ./register_daily_task.ps1 -At 08:30
#>
param(
  [string]$TaskName = 'PaperLoopDaily',
  [string]$At = '09:00'
)

$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'paperloop_daily.ps1'
if (-not (Test-Path $script)) { throw "missing $script" }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $script)
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
  -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
  -Settings $settings -Description 'PaperLoop: one arXiv digest cycle per day' -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
[pscustomobject]@{
  TaskName = $task.TaskName
  State    = $task.State
  Action   = $task.Actions[0].Execute + ' ' + $task.Actions[0].Arguments
  Trigger  = $task.Triggers[0].StartBoundary
  NextRun  = $info.NextRunTime
} | Format-List
