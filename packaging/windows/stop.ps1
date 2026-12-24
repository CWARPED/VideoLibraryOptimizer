# Arrête VideoLibraryOptimizer installé dans ce dossier (serveur, superviseur,
# et donc ffmpeg : il est lié à la vie du serveur). Les encodages en cours
# sont remis en file au prochain lancement.
$Root = $PSScriptRoot
Get-Process python, pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase) } |
    Stop-Process -Force
