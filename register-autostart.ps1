# Registers (or re-registers) the TCC_Custom logon task for the installed copy.
# Run by the installer when the "autostart" task is selected. Must run elevated.
$ErrorActionPreference = 'Stop'

$exe = Join-Path $PSScriptRoot 'tcc-g15.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    throw "tcc-g15.exe not found next to this script: $exe"
}

$taskName = 'TCC_Custom'
$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

# Remove any previous registration (including a development-mode one).
$old = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($old) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}

$action = New-ScheduledTaskAction -Execute $exe -Argument '--minimized'
$trigger = New-ScheduledTaskTrigger -AtLogOn
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName $taskName `
    -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'Thermal Control Center Custom - fan curves for Dell G15 (starts minimized in tray)' `
    -Force | Out-Null

Write-Output "Registered $taskName -> $exe --minimized (user: $currentUser, highest privileges)"
