# ==== VideoLibraryOptimizer : démarrage automatique (Windows) ====
# Crée une tâche planifiée qui lance VLO à l'ouverture de session, sans fenêtre,
# avec le superviseur intégré (relance si le serveur plante ou ne répond plus).
#
#   powershell -ExecutionPolicy Bypass -File packaging\windows\install-autostart.ps1
#   powershell -ExecutionPolicy Bypass -File packaging\windows\install-autostart.ps1 -Remove
#
# Accès depuis le téléphone : ajouter -Lan (écoute sur le réseau ; un mot de
# passe sera demandé aux autres appareils). Windows demandera d'autoriser
# Python dans le pare-feu au premier lancement.
param([switch]$Remove, [switch]$Lan, [int]$Port = 8077)
$ErrorActionPreference = "Stop"
$TaskName = "VideoLibraryOptimizer"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "[VLO] Démarrage automatique supprimé."
    exit 0
}

# pythonw = pas de fenêtre console. Venv (installation classique) ou portable.
$Candidates = @(
    (Join-Path $Root ".venv\Scripts\pythonw.exe"),
    (Join-Path $Root "runtime\pythonw.exe"),
    (Join-Path $Root "python\pythonw.exe")
)
$Py = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Py) { throw "Python introuvable : lance d'abord start.bat une fois." }

$VloHost = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
# Les variables VLO_* sont passées via cmd /c set ... pour rester dans la tâche.
$Cmd = "/c set VLO_HOST=$VloHost&& set VLO_PORT=$Port&& set PYTHONPATH=$Root\backend&& `"$Py`" -m vlo.main --supervise"
$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $Cmd -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger `
    -Settings $Settings -Description "VideoLibraryOptimizer (supervisé)" -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "[VLO] Installé : VLO démarre à chaque ouverture de session. Interface : http://localhost:$Port"
