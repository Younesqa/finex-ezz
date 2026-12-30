<#
Keeps the API running without a terminal, as a scheduled task of the signed-in user.

    powershell -ExecutionPolicy Bypass -File backend_task.ps1 install | restart | stop | status | uninstall

The task starts at sign-in, as Docker Desktop with the database does, and looks every
minute whether the server still runs. "restart" loads changed code. "stop" lasts until
"restart". The log is %LOCALAPPDATA%\FinEx\logs\backend.log.
#>
param([Parameter(Mandatory)][ValidateSet('install', 'restart', 'stop', 'status', 'uninstall')][string]$Action)

$ErrorActionPreference = 'Stop'
$name = 'FinEx Backend'
$url = 'http://127.0.0.1:8000/health'

function Stop-Server {
    Disable-ScheduledTask -TaskName $name | Out-Null
    Stop-ScheduledTask -TaskName $name
    # Only processes of this server: its script, by its full path.
    $script = [regex]::Escape((Join-Path $PSScriptRoot 'serve.py'))
    Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
        Where-Object { $_.CommandLine -match $script } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Start-Server {
    Enable-ScheduledTask -TaskName $name | Out-Null
    Start-ScheduledTask -TaskName $name
    foreach ($i in 1..40) {
        Start-Sleep -Milliseconds 500
        try { return (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).Content } catch { }
    }
    throw "The server does not answer. See $env:LOCALAPPDATA\FinEx\logs\backend.log"
}

switch ($Action) {
    'install' {
        if (Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue) {
            throw 'Port 8000 is in use. Stop that server first.'
        }
        $user = "$env:USERDOMAIN\$env:USERNAME"
        $run = New-ScheduledTaskAction -Execute (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') `
            -Argument "`"$(Join-Path $PSScriptRoot 'serve.py')`"" -WorkingDirectory $PSScriptRoot
        $signIn = New-ScheduledTaskTrigger -AtLogOn -User $user
        # A server that still runs is left alone (IgnoreNew), one that ended starts again.
        $watch = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 1)
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
        $who = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $name -Action $run -Trigger $signIn, $watch -Settings $settings `
            -Principal $who -Description 'FinEx API on 127.0.0.1:8000 (backend_task.ps1)' | Out-Null
        Start-Server
    }
    'restart' { Stop-Server; Start-Server }
    'stop' { Stop-Server; 'Stopped.' }
    'status' {
        "Task: $((Get-ScheduledTask -TaskName $name).State)"
        try { (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 5).Content } catch { "No answer: $($_.Exception.Message)" }
    }
    'uninstall' { Stop-Server; Unregister-ScheduledTask -TaskName $name -Confirm:$false; 'Removed.' }
}
