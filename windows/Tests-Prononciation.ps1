#requires -Version 5.1
# Essais en mémoire, sans microphone, lecture sonore, compte Alexa ni connexion réseau.
# Compiler d'abord avec bundle\build.ps1 -TesterInterface, puis lancer dans Windows PowerShell.
[CmdletBinding()]
param([switch]$Detail)

$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -ne 'Desktop' -or -not [Environment]::Is64BitProcess) {
    throw 'Utilisez powershell.exe 5.1 x64 avec -STA.'
}
Add-Type -AssemblyName System.Speech
Add-Type -AssemblyName PresentationFramework
$racine = Split-Path -Parent $PSScriptRoot
$chemin = Join-Path $racine 'bundle\obj\Test-StudioMaison.exe'
if (-not (Test-Path -LiteralPath $chemin -PathType Leaf)) {
    throw 'Exécutez bundle\build.ps1 -TesterInterface avant ces essais.'
}

# Charger uniquement les deux méthodes de préparation du moteur. Aucune fenêtre ni session du foyer.
$bureau = [Reflection.Assembly]::LoadFile($chemin).GetType('StudioMaison.Bureau', $true)
$flags = [Reflection.BindingFlags]'Static,NonPublic'
$info = $bureau.GetMethod('MoteurLocal', $flags).Invoke($null, @())
if (-not $info) { throw 'Aucun moteur de reconnaissance Microsoft fr-FR ou en-US compatible.' }

function Invoke-VoixMemoire {
    param($Synthese, $Moteur, [string]$Texte, [int]$PauseMs = -1, [string]$Phonemes = '')
    $flux = [IO.MemoryStream]::new()
    try {
        $Synthese.SetOutputToWaveStream($flux)
        $message = [System.Speech.Synthesis.PromptBuilder]::new($Synthese.Voice.Culture)
        if ($Phonemes) {
            $message.AppendTextWithPronunciation($Texte, $Phonemes)
        } elseif ($PauseMs -gt 0) {
            $message.AppendText('Alexa')
            $message.AppendBreak([TimeSpan]::FromMilliseconds($PauseMs))
            $message.AppendText($Texte)
        } else {
            $message.AppendText($Texte)
        }
        $Synthese.Speak($message)
        $Synthese.SetOutputToNull()
        if ($flux.Length -le 44) { throw 'Flux vocal vide.' }
        $flux.Position = 0
        $Moteur.SetInputToWaveStream($flux)
        # Première reconnaissance seulement, pour isoler le déclencheur du reste de la phrase.
        return $Moteur.Recognize([TimeSpan]::FromSeconds(5))
    } finally {
        $Synthese.SetOutputToNull()
        $Moteur.SetInputToNull()
        $flux.Dispose()
    }
}

$cas = @(
    @{nom='Isolé'; texte='Alexa'}
    @{nom='Enchaîné'; texte='Alexa pause'}
    @{nom='Pause 100 ms'; texte='pause'; pause=100}
    @{nom='Pause 450 ms'; texte='pause'; pause=450}
    @{nom='Phonétique /alɛksa/'; texte='Alexa'; ipa='alɛksa'}
    @{nom='Phonétique /əlɛksə/'; texte='Alexa'; ipa='əlɛksə'}
    @{nom='Phonétique /ælɛksə/'; texte='Alexa'; ipa='ælɛksə'}
    @{nom='Syllabes'; texte='A lex a'}
    @{nom='Mots séparés'; texte='Alex ah'}
)
# Limiter les phonèmes imposés à ceux du moteur Windows utilisé.
if ($info.Culture.Name -eq 'fr-FR') { $cas = @($cas | Where-Object { -not $_.ipa -or $_.ipa -eq 'alɛksa' }) }
foreach ($mot in @('Alex','Alexia','Alexis','Alexei','Alice','Alexander','Alexandra')) {
    $cas += @{nom=$mot; texte=$mot; voisin=$true}
}
$synthese = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$moteur = $dictee = $null
try {
    $synthese.SetOutputToNull()
    $voix = @($synthese.GetInstalledVoices($info.Culture) | Where-Object {
        $_.Enabled -and $_.VoiceInfo.AdditionalInfo['Vendor'] -eq 'Microsoft'
    })
    if (-not $voix.Count) { throw "Aucune voix Microsoft pour $($info.Culture.Name)." }
    $moteur = $bureau.GetMethod('PreparerMicro', $flags).Invoke($null, @($info))
    $moteur.UpdateRecognizerSetting('AdaptationOn', 0)
    $debits = @(-3, 0, 3)
    Write-Output "Détection locale Windows $($info.Culture.Name). $($voix.Count) voix Microsoft, débits -3, 0, +3."
    Write-Output 'Grammaire fermée du PC. Les résultats ne mesurent ni un Echo ni la compréhension des commandes par Amazon.'
    $resultats = foreach ($v in $voix) {
        $synthese.SelectVoice($v.VoiceInfo.Name)
        foreach ($debit in $debits) {
            $synthese.Rate = $debit
            foreach ($c in $cas) {
                $r = Invoke-VoixMemoire $synthese $moteur $c.texte $c.pause $c.ipa
                # Même seuil et même mot que MotReconnu dans bundle\app\EcouteLocale.cs.
                $detecte = $null -ne $r -and $r.Text -eq 'Alexa' -and $r.Confidence -ge [single]0.80
                [pscustomobject]@{
                    Voix=$v.VoiceInfo.Name; Debit=$debit; Cas=$c.nom; Voisin=[bool]$c.voisin
                    Reconnu=if ($r) { $r.Text } else { '—' }
                    Confiance=$(if ($r) { [Math]::Round($r.Confidence, 3) })
                    Detecte=$detecte
                }
            }
        }
    }
    Write-Output "$($resultats.Count) essais synthétiques, seuil de détection 0,80."
    foreach ($c in $cas | Where-Object { -not $_.voisin }) {
        $lignes = @($resultats | Where-Object Cas -eq $c.nom)
        $n = @($lignes | Where-Object Detecte).Count
        Write-Output "$($c.nom) · $n / $($lignes.Count) détections"
    }
    $voisins = @($resultats | Where-Object Voisin)
    $alarmes = @($voisins | Where-Object Detecte)
    Write-Output "Noms voisins · $($alarmes.Count) / $($voisins.Count) déclenchements indésirables"
    if ($Detail) { $resultats | Format-Table -AutoSize }
    if ($info.Culture.Name -ne 'fr-FR') {
        Write-Output 'Dictée française non testée. Moteur Windows fr-FR absent.'
        return
    }

    # Le test de dictée n'entre pas dans la grammaire de réveil et ne lance aucune action.
    $dictee = [System.Speech.Recognition.SpeechRecognitionEngine]::new($info)
    $dictee.UpdateRecognizerSetting('AdaptationOn', 0)
    $dictee.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    foreach ($v in $voix) {
        $synthese.SelectVoice($v.VoiceInfo.Name)
        foreach ($debit in $debits) {
            $synthese.Rate = $debit
            foreach ($phrase in @('pause la musique','pose la musique','reprends la musique',
                    'reprend la musique','mets moins fort au salon','mets le son à quatre',
                    'quelle musique joue','arrête la musique dans cinq minutes')) {
                $r = Invoke-VoixMemoire $synthese $dictee $phrase
                Write-Output "Dictée locale · $($v.VoiceInfo.Name) · $debit · $phrase → $($r.Text)"
            }
        }
    }
} finally {
    if ($dictee) { $dictee.Dispose() }
    if ($moteur) { $moteur.Dispose() }
    $synthese.Dispose()
}
