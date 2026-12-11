# 지수 1분봉 장중 추가 실행 등록 (평일 10:40, 12:20, 14:00 — 사용자 확정 D-081). 16:00 본 실행과 합쳐 하루치.
# 실행: powershell -ExecutionPolicy Bypass -File deploy\register_index_intraday.ps1
$bat = Join-Path $PSScriptRoot "index_intraday.bat"
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$bat`""
$days = "Monday","Tuesday","Wednesday","Thursday","Friday"
$triggers = @("10:40","12:20","14:00") | ForEach-Object { New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At $_ }
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "makemoney_index_intraday" -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null
Get-ScheduledTask -TaskName "makemoney_index_intraday" | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
