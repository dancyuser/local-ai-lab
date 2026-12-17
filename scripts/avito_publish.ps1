param([ValidateSet("install","remove","status")][string]$Mode="status")
$ErrorActionPreference = "Stop"
$name = "Local AI Lab Avito Hourly GitHub Review"
$script = (Resolve-Path (Join-Path $PSScriptRoot "avito_publish.py")).Path
$arguments = "-X utf8 ""$script"" --publish"
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing -and $existing.Actions.Arguments -ne $arguments) {throw "Unexpected task with same name"}
if ($Mode -eq "remove") {
    if ($existing) {Unregister-ScheduledTask -TaskName $name -Confirm:$false}
    return
}
if ($Mode -eq "install") {
    $python = Join-Path (Split-Path (Get-Command python.exe).Source) "pythonw.exe"
    if (!(Test-Path $python)) {throw "pythonw.exe missing"}
    $action=New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory (Split-Path $PSScriptRoot)
    $trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(1) -RepetitionInterval (New-TimeSpan -Hours 1)
    $settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
    $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    Start-ScheduledTask -TaskName $name
}
Get-ScheduledTaskInfo -TaskName $name | Select-Object LastRunTime,LastTaskResult,NextRunTime
