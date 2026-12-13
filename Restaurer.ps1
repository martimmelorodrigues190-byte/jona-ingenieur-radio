# Restauration des reglages.
#   .\Restaurer.ps1 -Mode Finale  : remet la configuration radio qui fonctionne (3 decembre 2026)
#   .\Restaurer.ps1 -Mode Origine : remet Assetto Corsa comme avant (plugin desactive, volume d'origine)
#                                   et vide la configuration de Simulator Controller.
param([ValidateSet('Finale','Origine')][string]$Mode = 'Finale')

$ErrorActionPreference = 'Stop'
$Docs = [Environment]::GetFolderPath('MyDocuments')
$SC   = Join-Path $Docs 'Simulator Controller'
$AC   = Join-Path $Docs 'Assetto Corsa\cfg'
$Bk   = Join-Path $Docs 'SimulatorController-Sauvegardes'

Get-Process 'Simulator Startup','Simulator Controller','Voice Server','Race Engineer','Race Strategist','Race Spotter' -ErrorAction SilentlyContinue | Stop-Process -Force

if ($Mode -eq 'Finale') {
  $src = Join-Path $Bk '2026-12-03-config-finale-OK'
  foreach ($d in 'Config','Setup','Grammars','Instructions') { Copy-Item (Join-Path $src "$d\*") (Join-Path $SC $d) -Recurse -Force }
  Copy-Item (Join-Path $src 'python.ini'), (Join-Path $src 'audio.ini') $AC -Force
  Write-Host 'Configuration radio finale restauree.' -ForegroundColor Green
}
else {
  Copy-Item (Join-Path $Bk '2026-12-03-avant-config\python.ini') $AC -Force
  Copy-Item (Join-Path $Bk '2026-12-03-avant-openai\audio.ini') $AC -Force
  Remove-Item (Join-Path $SC 'Config\Simulator Configuration.ini'), (Join-Path $SC 'Setup\Configuration Patch.ini') -Force -ErrorAction SilentlyContinue
  Remove-Item (Join-Path $SC 'Grammars\*'), (Join-Path $SC 'Instructions\*') -Force -ErrorAction SilentlyContinue
  Write-Host 'Assetto Corsa remis comme avant ; configuration Simulator Controller videe.' -ForegroundColor Green
  Write-Host 'Pour desinstaller completement : Parametres Windows > Applications > Simulator Controller.'
}
