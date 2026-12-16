param([ValidateSet('Install','Status','Remove')][string]$Action='Status')
$ErrorActionPreference = 'Stop'
$name = 'LocalAILab-Avito-Hourly'
$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $PSScriptRoot 'avito_hourly.py'
$python = (Get-Command pythonw.exe).Source
if ($Action -eq 'Remove') {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    return
}
if ($Action -eq 'Install') {
    $existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($existing) { throw "Task already exists. Check its location before replacing it." }
    $job = New-ScheduledTaskAction -Execute $python -WorkingDirectory $root -Argument ('-X utf8 "' + $script + '" scan')
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(1) -RepetitionInterval (New-TimeSpan -Hours 1)
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $name -Principal $principal -Action $job -Trigger $trigger -Settings $settings | Out-Null
}
$task = Get-ScheduledTask -TaskName $name
$task | Select-Object TaskName,State
$task.Actions | Select-Object Execute,Arguments
$task.Triggers.Repetition | Select-Object Interval,Duration
Get-ScheduledTaskInfo -TaskName $name | Select-Object LastRunTime,NextRunTime,LastTaskResult
