# 매일 장 마감 자료 쌓기를 Windows 작업 스케줄러에 등록 (평일 16:00, D-073).
# PC가 16:00에 꺼져 있었으면 켜진 뒤 바로 한 번 실행 (StartWhenAvailable).
# 실행: PowerShell 에서  powershell -ExecutionPolicy Bypass -File deploy\register_daily_archive.ps1
$bat = Join-Path $PSScriptRoot "daily_archive.bat"
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$bat`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 16:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "makemoney_daily_archive" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Get-ScheduledTask -TaskName "makemoney_daily_archive" | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
