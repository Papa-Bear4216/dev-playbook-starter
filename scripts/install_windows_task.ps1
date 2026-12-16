param(
    [string]$TaskName = "DevPlaybookNightlyHarvest",
    [string]$At = "02:30",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task '$TaskName'." -ForegroundColor Green
    } else {
        Write-Host "Scheduled task '$TaskName' was not registered." -ForegroundColor Yellow
    }
    exit 0
}

$PlaybookRoot = Split-Path -Parent $PSScriptRoot
$HarvestScript = Join-Path $PlaybookRoot "scripts\auto_harvest.py"

if (-not (Test-Path $HarvestScript)) {
    Write-Error "Could not find auto_harvest.py at $HarvestScript"
    exit 1
}

function Resolve-PythonwPath {
    $probe = "import pathlib, sys; p = pathlib.Path(sys.executable).with_name('pythonw.exe'); print(p if p.exists() else '')"
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $candidate = (& py -3 -c $probe 2>$null | Select-Object -First 1)
        if ($candidate -and (Test-Path $candidate)) { return $candidate.Trim() }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $candidate = (& python -c $probe 2>$null | Select-Object -First 1)
        if ($candidate -and (Test-Path $candidate)) { return $candidate.Trim() }
    }
    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($cmd -and (Test-Path $cmd.Source)) { return $cmd.Source }
    return $null
}

$PythonwPath = Resolve-PythonwPath
if (-not $PythonwPath) {
    Write-Error "Could not locate pythonw.exe. Ensure Python 3 is installed and on PATH."
    exit 1
}

$Action = New-ScheduledTaskAction -Execute $PythonwPath -Argument "`"$HarvestScript`"" -WorkingDirectory $PlaybookRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $At
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 15)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "Nightly headless dev-playbook commit harvester" -Force | Out-Null

Write-Host "Registered scheduled task '$TaskName' at $At daily." -ForegroundColor Green
Write-Host "  Pythonw: $PythonwPath"
Write-Host "  Script:  $HarvestScript"
Write-Host "  Test:    Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "  Remove:  .\scripts\install_windows_task.ps1 -Uninstall"
