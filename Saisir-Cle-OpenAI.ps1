# Demande la cle API OpenAI (saisie masquee), la teste, puis l'inscrit dans la
# configuration de Simulator Controller a la place du marqueur __OPENAI_KEY__
# (ou remplace l'ancienne cle si on relance le script pour en changer).
# Rien n'est affiche ni journalise.

$ErrorActionPreference = 'Stop'
$Docs  = [Environment]::GetFolderPath('MyDocuments')
$Files = @(
  (Join-Path $Docs 'Simulator Controller\Config\Simulator Configuration.ini'),
  (Join-Path $Docs 'Simulator Controller\Setup\Configuration Patch.ini')
)

if (Get-Process 'Simulator Controller','Voice Server' -ErrorAction SilentlyContinue) {
  Write-Host "Ferme d'abord Simulator Controller (Simulator Startup > Fermer tout...)." -ForegroundColor Yellow
  exit 1
}

$secure = Read-Host 'Colle ta cle API OpenAI (elle ne s affichera pas) puis Entree' -AsSecureString
$key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)).Trim()
if ($key -notmatch '^sk-[A-Za-z0-9_\-]{20,}$') { Write-Host 'Format de cle inattendu (doit commencer par sk-). Rien n a ete modifie.' -ForegroundColor Red; exit 1 }

# Test de la cle (liste des modeles) : seul le resultat est affiche
try {
  $r = Invoke-RestMethod 'https://api.openai.com/v1/models' -Headers @{ Authorization = "Bearer $key" } -TimeoutSec 20
  $ids = $r.data.id
  foreach ($m in 'gpt-4.1-mini','gpt-4o-mini-transcribe','gpt-4o-mini-tts') {
    $ok = $ids -contains $m
    Write-Host ("Modele {0} : {1}" -f $m, ($(if ($ok) {'accessible'} else {'NON accessible'})))
  }
} catch {
  Write-Host ("La cle a ete refusee par OpenAI : {0}" -f $_.Exception.Message) -ForegroundColor Red; exit 1
}

foreach ($f in $Files) {
  if (-not (Test-Path $f)) { continue }
  $t = [IO.File]::ReadAllText($f, [Text.Encoding]::Unicode)
  $t = $t -replace '__OPENAI_KEY__', $key
  $t = [regex]::Replace($t, 'sk-[A-Za-z0-9_\-]{20,}', { param($m) $key })
  [IO.File]::WriteAllText($f, $t, [Text.Encoding]::Unicode)
}
$key = $null
Write-Host 'Cle enregistree dans la configuration de Simulator Controller.' -ForegroundColor Green
