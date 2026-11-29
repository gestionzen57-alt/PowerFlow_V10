<#
.SYNOPSIS
    Installe les tâches planifiées Windows pour PowerFlow V10.
.DESCRIPTION
    Crée les crons Windows (Task Scheduler) pour V10 autonome :
    - V10_EdgeOverlap    : scan edge OVERLAP (20 min, lun-ven)
    - V10_DailyLearning  : apprentissage quotidien (23h00)
    - V10_NightCron      : cron nocturne complet (22h00)
    - V10_HealthCheck    : health check (10 min)
.NOTES
    Lancer en tant qu'administrateur dans PowerShell.
    python et git-bash doivent être dans le PATH.
#>

param(
    [string]$V10Path = "C:\projet\V10",
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"

Write-Host "`n=== INSTALLATION CRONS V10 ===" -ForegroundColor Cyan
Write-Host "V10 Path : $V10Path"
Write-Host "Python   : $Python`n"

if (-not (Test-Path $V10Path)) {
    Write-Host "ERREUR : $V10Path n'existe pas" -ForegroundColor Red
    exit 1
}

# Fonction pour créer ou mettre à jour une tâche
function Ensure-Task {
    param($Name, $Command, $Schedule, $Time, $DaysOfWeek)

    $existing = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $Name -Confirm:$false
        Write-Host "  [UPDATE] $Name (ancienne version supprimée)" -ForegroundColor Yellow
    }

    $action = New-ScheduledTaskAction -Execute $Python -Argument $Command -WorkingDirectory $V10Path

    if ($Schedule -eq "Minute") {
        $trigger = New-ScheduledTaskTrigger -Daily -At 9am -DaysInterval 1
        $repetition = New-TimeSpan -Minutes 20
        $duration = New-TimeSpan -Hours 12
        $trigger.Repetition = (Get-ScheduledTaskTrigger -Daily).Repetition
        $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd
    } elseif ($Schedule -eq "Daily") {
        $trigger = New-ScheduledTaskTrigger -Daily -At $Time
        $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
    } elseif ($Schedule -eq "Weekly") {
        $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $DaysOfWeek -At $Time
        $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
    }

    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive

    Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    Write-Host "  [OK] $Name" -ForegroundColor Green
}

# 1. Edge OVERLAP scan — toutes les 20 min
Ensure-Task -Name "V10_EdgeOverlap" `
    -Command "scripts\v10_shadow_edge_overlap.py" `
    -Schedule "Minute"

# 2. Daily Learning — quotidien 23h00
Ensure-Task -Name "V10_DailyLearning" `
    -Command "scripts\v10_daily_learning.py" `
    -Schedule "Daily" `
    -Time "23:00"

# 3. Night Cron — quotidien 22h00 (via git-bash)
$bashExe = "C:\Program Files\Git\bin\bash.exe"
if (Test-Path $bashExe) {
    $existing = Get-ScheduledTask -TaskName "V10_NightCron" -ErrorAction SilentlyContinue
    if ($existing) { Unregister-ScheduledTask -TaskName "V10_NightCron" -Confirm:$false }

    $action = New-ScheduledTaskAction -Execute $bashExe -Argument "$V10Path\scripts\v10_night_cron_s24.sh" -WorkingDirectory $V10Path
    $trigger = New-ScheduledTaskTrigger -Daily -At "22:00"
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
    Register-ScheduledTask -TaskName "V10_NightCron" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    Write-Host "  [OK] V10_NightCron (22h00 via git-bash)" -ForegroundColor Green
} else {
    Write-Host "  [SKIP] V10_NightCron — git-bash non trouvé à $bashExe" -ForegroundColor Yellow
}

# 4. Health Check — toutes les 10 min
Ensure-Task -Name "V10_HealthCheck" `
    -Command "scripts\run_live_health_check.py --report" `
    -Schedule "Minute"

Write-Host "`n=== CRONS INSTALLÉS ===" -ForegroundColor Cyan
Get-ScheduledTask -TaskName "V10_*" | Format-Table TaskName, State -AutoSize

Write-Host "`nPour supprimer : " -ForegroundColor Yellow
Write-Host "  Get-ScheduledTask -TaskName 'V10_*' | Unregister-ScheduledTask -Confirm:`$false`n"