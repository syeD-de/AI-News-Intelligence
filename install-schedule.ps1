# Register an interactive, least-privilege task for the signed-in Windows user.
$ErrorActionPreference = 'Stop'
$task = 'AI News Solo Daily'
if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
    throw 'Task name already exists. Review that task instead of overwriting it.'
}
$python = (Resolve-Path -LiteralPath "$PSScriptRoot\.venv\Scripts\pythonw.exe").Path
$runner = (Resolve-Path -LiteralPath "$PSScriptRoot\run_daily.py").Path
$node = (Get-Command node.exe).Source
$envFile = Join-Path $PSScriptRoot 'state\node-path.txt'
Set-Content -LiteralPath $envFile -Value $node -Encoding utf8
$action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $PSScriptRoot -Argument ('-B "' + $runner + '"')
$trigger = New-ScheduledTaskTrigger -Daily -At '21:00'
# Fixed India time, including if the laptop changes time zones.
$trigger.StartBoundary = '2026-12-26T21:00:00+05:30'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 65) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 10)
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $task -Description 'Build and verify the two daily AI News Intelligence Word reports on Google Drive at 9 PM India time.' -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Select-Object TaskName,State
Get-ScheduledTaskInfo -TaskName $task | Select-Object NextRunTime
