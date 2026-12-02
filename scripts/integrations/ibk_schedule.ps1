param([string]$Time = '18:00')
$ErrorActionPreference = 'Stop'
$python = (Get-Command python.exe).Source
$script = Join-Path $PSScriptRoot 'ibk_collect.py'
$action = New-ScheduledTaskAction -Execute $python -Argument ('"{0}" collect' -f $script)
$trigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::ParseExact($Time, 'HH:mm', $null))
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'GeoFlow-IBK-Primary' -Action $action -Trigger $trigger -Settings $settings -User ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)
