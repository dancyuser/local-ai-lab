param([ValidateSet("install","remove")][string]$Mode="install")
$ErrorActionPreference = "Stop"
$name = "Local AI Lab Avito Daily ZIP"
$script = (Resolve-Path (Join-Path $PSScriptRoot "avito_daily.py")).Path
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing -and $existing.Actions.Arguments -ne "-X utf8 `"$script`"") {
    throw "A different task uses this name."
}
if ($Mode -eq "remove") {
    if ($existing) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    return
}
$python = Join-Path (Split-Path (Get-Command python.exe).Source) "pythonw.exe"
if (!(Test-Path -LiteralPath $python)) { throw "pythonw.exe missing" }
$action = New-ScheduledTaskAction -Execute $python -Argument "-X utf8 `"$script`""
$trigger = New-ScheduledTaskTrigger -Daily -At "00:05"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force
Start-ScheduledTask -TaskName $name
Start-Sleep -Seconds 4
Get-ScheduledTaskInfo -TaskName $name | Select-Object LastRunTime,LastTaskResult,NextRunTime
