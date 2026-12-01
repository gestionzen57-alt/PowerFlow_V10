<#
.SYNOPSIS
    V10 Tour de Contrôle — Lanceur 1-clic PowerShell
    Enchaîne --sync news + v10_cockpit_pack.py --live, affiche le cockpit dans la console
    et le copie automatiquement dans le presse-papiers Windows (Set-Clipboard).
#>

param(
    [switch]$NoClipboard
)

# Configuration stricte
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"

# UTF-8 pour les commandes externes, y compris dans un hôte sans console.
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
try {
    [Console]::InputEncoding = $OutputEncoding
    [Console]::OutputEncoding = $OutputEncoding
    chcp 65001 >$null
}
catch {}

# Racine projet
$ProjectRoot = "D:\Projet\V10"
$PythonExe = "python"

# Vérifications
if (-not (Test-Path $ProjectRoot)) {
    Write-Error "Racine projet introuvable: $ProjectRoot"
    exit 1
}
Set-Location -LiteralPath $ProjectRoot
Get-Command git, $PythonExe -CommandType Application | Out-Null
$previousErrorActionPreference = $ErrorActionPreference
try {
    $ErrorActionPreference = "Continue"
    $gitRoot = & git rev-parse --show-toplevel
    $exitCode = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = $previousErrorActionPreference
}
if ($exitCode -ne 0 -or ([string]$gitRoot).Replace('\', '/').TrimEnd('/') -ne $ProjectRoot.Replace('\', '/').TrimEnd('/')) {
    throw "Racine Git incorrecte: $gitRoot"
}

Write-Host "=== V10 TOUR DE CONTRÔLE — $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" -ForegroundColor Cyan
Write-Host "Racine: $ProjectRoot" -ForegroundColor Gray
Write-Host "PythonUTF8: $env:PYTHONUTF8" -ForegroundColor Gray
Write-Host ""

# 1. Sync News Ledger
Write-Host "[1/2] Sync News Ledger (--sync)..." -ForegroundColor Yellow
$previousErrorActionPreference = $ErrorActionPreference
try {
    $ErrorActionPreference = "Continue"
    $newsResult = & $PythonExe -m scripts.v10_news_ledger --sync
    $exitCode = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = $previousErrorActionPreference
}
if ($exitCode -ne 0) {
    Write-Warning "News sync a retourné un code non-zéro ($exitCode), continuation..."
}
Write-Host $newsResult
Write-Host ""

# 2. Cockpit Pack --live
Write-Host "[2/2] Génération Cockpit Pack (--live)..." -ForegroundColor Yellow
$previousErrorActionPreference = $ErrorActionPreference
try {
    $ErrorActionPreference = "Continue"
    $cockpitResult = & $PythonExe -m scripts.v10_cockpit_pack --live
    $exitCode = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = $previousErrorActionPreference
}
if ($exitCode -ne 0) {
    Write-Error "Cockpit pack a échoué (code $exitCode)" -ErrorAction Continue
    exit $exitCode
}

Write-Host ""
Write-Host "=== COCKPIT GÉNÉRÉ ===" -ForegroundColor Green
Write-Host ($cockpitResult -join "`n")

# 3. Copie dans le presse-papiers
if (-not $NoClipboard) {
    try {
        # Nettoyer les caractères de contrôle pour le presse-papiers
        $cleanResult = ($cockpitResult -join "`r`n") -replace "[\x00-\x08\x0B-\x0C\x0E-\x1F]", ""
        Set-Clipboard -Value $cleanResult
        Write-Host "" -ForegroundColor Green
        Write-Host "✅ Cockpit copié dans le presse-papiers (Ctrl+V vers la Tour de Contrôle)" -ForegroundColor Green
    }
    catch {
        Write-Warning "Impossible de copier dans le presse-papiers: $_"
    }
}
else {
    Write-Host "" -ForegroundColor Gray
    Write-Host "Presse-papiers ignoré (--NoClipboard)" -ForegroundColor Gray
}

Write-Host ""
Write-Host "=== TERMINÉ ===" -ForegroundColor Cyan
exit 0
