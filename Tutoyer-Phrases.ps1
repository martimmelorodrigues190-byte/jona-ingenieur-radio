# Cree des surcharges de phrases (tutoiement) pour Jona, Cato et Elisa.
# Lit les grammaires d'origine (non modifiees), convertit via OpenAI les phrases
# contenant "vous", verifie les marqueurs %...% et ecrit le resultat dans
# Documents\Simulator Controller\Grammars (fusionne cle par cle par Simulator Controller).
# Pour revenir au vouvoiement : supprimer les fichiers crees dans ce dossier.

$ErrorActionPreference = 'Stop'
$Docs = [Environment]::GetFolderPath('MyDocuments')
$Src  = 'C:\Program Files\Simulator Controller\Resources\Grammars'
$Dst  = Join-Path $Docs 'Simulator Controller\Grammars'
$Cfg  = Join-Path $Docs 'Simulator Controller\Config\Simulator Configuration.ini'

$cfgText = [IO.File]::ReadAllText($Cfg, [Text.Encoding]::Unicode)
$m = [regex]::Match($cfgText, 'Race Engineer\.Service=OpenAI\|[^|]+\|(sk-[A-Za-z0-9_\-]+)')
if (-not $m.Success) { throw 'Cle OpenAI introuvable dans la configuration.' }
$key = $m.Groups[1].Value

$pattern = '(?i)\b(vous|votre|vos)\b'
$files = 'Race Engineer.grammars.fr', 'Race Strategist.grammars.fr', 'Race Spotter.grammars.fr', 'Conversation.fr'

function Convert-Batch($pairs) {
  $lines = ($pairs | ForEach-Object { "$($_.K)=$($_.V)" }) -join "`n"
  $sys = "Tu convertis des phrases radio de course automobile du vouvoiement au tutoiement en francais. " +
         "Le pilote est une seule personne : remplace vous/votre/vos et les imperatifs (Ressaisissez-vous -> Ressaisis-toi, Faites -> Fais) et accorde les verbes. " +
         "Si 'nous' designe l'equipe, garde-le. Ne change rien d'autre : garde exactement les marqueurs %...%, la ponctuation, les accolades, crochets et le sens. " +
         "Reponds uniquement par un objet JSON {cle: phrase} avec exactement les memes cles."
  $body = @{ model = 'gpt-4.1-mini'; temperature = 0; response_format = @{ type = 'json_object' };
             messages = @(@{ role = 'system'; content = $sys }, @{ role = 'user'; content = $lines }) } | ConvertTo-Json -Depth 6
  $resp = Invoke-WebRequest 'https://api.openai.com/v1/chat/completions' -Method Post -UseBasicParsing `
          -Headers @{ Authorization = "Bearer $key" } -ContentType 'application/json; charset=utf-8' `
          -Body ([Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 120
  $json = [Text.Encoding]::UTF8.GetString($resp.RawContentStream.ToArray()) | ConvertFrom-Json
  return ($json.choices[0].message.content | ConvertFrom-Json)
}

New-Item -ItemType Directory -Force $Dst | Out-Null
$total = 0; $rejected = 0
foreach ($f in $files) {
  $sec = $null; $todo = [ordered]@{}
  foreach ($line in [IO.File]::ReadAllLines((Join-Path $Src $f), [Text.Encoding]::Unicode)) {
    if ($line -match '^\[(.+)\]\s*$') { $sec = $matches[1]; continue }
    if ($sec -in 'Speaker Phrases', 'Spotter Phrases' -and $line -match '^([^=]+)=(.*)$') {
      $k = $matches[1]; $v = $matches[2]
      if ($v -match $pattern) {
        if (-not $todo.Contains($sec)) { $todo[$sec] = [ordered]@{} }
        $todo[$sec][$k] = $v
      }
    }
  }
  $out = New-Object Text.StringBuilder
  foreach ($s in $todo.Keys) {
    [void]$out.AppendLine("[$s]")
    $items = @($todo[$s].GetEnumerator() | ForEach-Object { [pscustomobject]@{ K = $_.Key; V = $_.Value } })
    for ($i = 0; $i -lt $items.Count; $i += 40) {
      $batch = $items[$i..([Math]::Min($i + 39, $items.Count - 1))]
      $res = Convert-Batch $batch
      foreach ($it in $batch) {
        $new = $res.($it.K)
        $ph1 = ([regex]::Matches($it.V, '%[A-Za-z]+%') | ForEach-Object Value | Sort-Object) -join ','
        $ph2 = if ($new) { ([regex]::Matches($new, '%[A-Za-z]+%') | ForEach-Object Value | Sort-Object) -join ',' } else { '?' }
        if ($new -and $ph1 -eq $ph2 -and $new -notmatch "`n") { [void]$out.AppendLine("$($it.K)=$new"); $total++ }
        else { $rejected++ }
      }
    }
  }
  [IO.File]::WriteAllText((Join-Path $Dst $f), $out.ToString(), [Text.Encoding]::Unicode)
  Write-Host "$f : surcharges ecrites"
}
$key = $null
Write-Host "Phrases tutoyees : $total ; rejetees (gardees telles quelles) : $rejected" -ForegroundColor Green
