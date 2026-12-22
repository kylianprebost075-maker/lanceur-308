<#
SÉANCE VOITURE : tous les essais en attente, dans un seul script, à ton rythme.

  powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\Downloads\lanceur-308\outils\seance_voiture.ps1

À chaque essai : Entrée = on le fait, p = on le passe, q = on arrête là. Rien n'avance tout seul. Tu peux t'arrêter
quand tu veux et relancer plus tard avec -Depuis N pour reprendre à l'essai N.

Avant : voiture DEHORS, frein à main serré, PC et autoradio sur le partage de l'iPhone, « ADB par le Wi-Fi » activé
dans les Réglages du Lanceur, clé USB branchée sur l'autoradio, vLinker sur la prise OBD. Laisse le moteur tourner
(sauf quand le script dit de le couper) : la batterie de la voiture est faible.

Rien n'est écrit dans la voiture. Rapport dans outils/adb/journaux/ (jamais publié).
  -Appareil X -Simulation : essai sur l'émulateur, avec une fausse prise OBD.
#>
param([int]$Depuis = 1, [string]$Appareil, [switch]$Simulation)
$ErrorActionPreference = 'Continue'
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
$racine = Split-Path -Parent $PSScriptRoot
$pkg = 'fr.p308.lanceur'
$sortie = "$PSScriptRoot\adb\journaux\seance-$(Get-Date -Format 'yyyyMMdd-HHmm')"
New-Item -ItemType Directory -Force $sortie | Out-Null
$rapport = "$sortie\rapport.txt"
$script:dev = $Appareil
$script:n = 0
$script:fini = $false

# Write-Host et pas une simple sortie : sinon le message se mélange à la valeur rendue par AdbPret.
function Note($t) { Write-Host $t; Add-Content -Path $rapport -Value "$(Get-Date -Format 'HH:mm:ss') $t" -Encoding UTF8 }

# Un essai : titre, consigne, puis ce que fait le PC. Le rapport est écrit au fur et à mesure.
function Essai($titre, $consigne, [scriptblock]$action) {
    $script:n++
    if ($script:fini -or $script:n -lt $Depuis) { return }
    Write-Host "`n===== $($script:n). $titre =====" -ForegroundColor Cyan
    $consigne
    $r = Read-Host 'Entrée = on le fait, p = passer, q = arrêter'
    if ($r -eq 'q') { $script:fini = $true; Note "Arrêté avant l'essai $($script:n) ($titre)"; return }
    if ($r -eq 'p') { Note "$($script:n). $titre : PASSÉ"; return }
    try { & $action } catch { Note "$($script:n). $titre : ERREUR $_" }
}

# Ta réponse à une question, notée telle quelle.
function Demande($question) {
    $r = Read-Host "$question (o = oui, n = non, ou écris ce que tu vois)"
    Note "$($script:n). $question -> $r"
}

function Relancer { & $adb -s $script:dev shell am start -n "$pkg/.MainActivity" | Out-Null; Start-Sleep 5 }

function AdbPret {
    if ($script:dev -and ((& $adb -s $script:dev get-state 2>$null) -eq 'device')) { return $true }
    if ($Appareil) { return $false }
    $w = Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias 'Wi-Fi' -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $w) { Note 'Pas de Wi-Fi sur le PC.'; return $false }
    $base = ($w.IPAddress -split '\.')[0..2] -join '.'
    $essais = @{}
    1..254 | ForEach-Object { $c = New-Object Net.Sockets.TcpClient; $essais["$base.$_"] = @($c, $c.ConnectAsync("$base.$_", 5555)) }
    Start-Sleep 2
    $ip = $essais.GetEnumerator() | Where-Object { $_.Value[1].IsCompleted -and $_.Value[0].Connected } | Select-Object -First 1 -ExpandProperty Key
    $essais.Values | ForEach-Object { $_[0].Close() }
    if (-not $ip) { Note "Autoradio introuvable sur $base.x : ADB par le Wi-Fi activé ? même partage de connexion ?"; return $false }
    $script:dev = "${ip}:5555"
    & $adb connect $script:dev | Out-Null
    Note "Autoradio trouvé : $($script:dev)"
    return $true
}

'Séance voiture. Voiture dehors, frein à main serré.'

# ------------------------------------------------------------------ 1. avant tout le reste : moteur froid
Essai 'Attente turbo au démarrage' @'
Moteur COUPÉ depuis plus de 5 min. Mets le contact et démarre TOUT DE SUITE (c'est le cas qui ratait).
Regarde l'écran : un compte à rebours « Turbo : attends 30 s » doit apparaître, puis « Tu peux partir ».
Ensuite, laisse le moteur tourner.
'@ {
    Demande 'Le compte à rebours est apparu ?'
    Demande '« Tu peux partir » est apparu à la fin ?'
}

# ------------------------------------------------------------------ 2. installation
Essai 'Dernière version et capteurs de l''autoradio' @'
Le PC trouve l'autoradio, installe la dernière version du Lanceur, et regarde si l'autoradio a un accéléromètre
ou une caméra. Tu n'as rien à faire.
'@ {
    if (-not (AdbPret)) { Note "$($script:n). Pas fait : autoradio non joignable"; return }
    if (-not $Simulation) {
        $apk = Get-ChildItem "$env:USERPROFILE\Downloads" -Filter 'Lanceur308-v*.apk' |
            Sort-Object { [version]([regex]::Match($_.Name, 'v([\d.]+)\.apk').Groups[1].Value) } | Select-Object -Last 1
        if ($apk.Length -gt 20MB) { Note "$($apk.Name) : variante émulateur, pas installée"; return }
        Note "Installation de $($apk.Name) : $(& $adb -s $script:dev install -r $apk.FullName | Select-Object -Last 1)"
        Relancer
    }
    Note "$((& $adb -s $script:dev shell dumpsys package $pkg) -match 'versionName' | Select-Object -First 1)"
    & $adb -s $script:dev shell dumpsys sensorservice | Out-File "$sortie\capteurs.txt" -Encoding utf8
    & $adb -s $script:dev shell dumpsys media.camera | Out-File "$sortie\cameras.txt" -Encoding utf8
    $c = Select-String -Path "$sortie\capteurs.txt" -Pattern 'accelerometer|gyroscope' | Select-Object -First 2 | ForEach-Object { $_.Line.Trim() }
    Note "Capteurs de mouvement : $(if ($c) { $c -join ' / ' } else { 'aucun vu' })"
    Note "$(Select-String -Path "$sortie\cameras.txt" -Pattern 'Number of' | Select-Object -First 2 | ForEach-Object { $_.Line.Trim() })"
}

# ------------------------------------------------------------------ 3. le volant
Essai 'Angle du volant par la prise OBD' @'
Moteur TOURNANT, voiture à l'arrêt. Le Lanceur se ferme pour laisser le boîtier OBD au PC, puis le PC te demande
4 gestes : volant droit, à gauche à fond, à droite à fond, petites corrections. Il ne fait qu'écouter.
'@ {
    $ok = AdbPret
    if ($ok) {
        # Fermer une appli de force coupe aussi son service d'accessibilité (Seul / Passagers) : il est remis après.
        $acces = ((& $adb -s $script:dev shell settings get secure enabled_accessibility_services) | Select-Object -Last 1).Trim()
        & $adb -s $script:dev shell am force-stop $pkg
        Start-Sleep 4
    } else {
        Read-Host 'Pas d''ADB : coupe le Bluetooth de l''autoradio à la main, puis Entrée' | Out-Null
    }
    try {
        [string[]]$opt = @(); if ($Simulation) { $opt += '--simulation' }
        python -X utf8 "$PSScriptRoot\obd\ecoute_volant.py" @opt
        $d = Get-ChildItem "$PSScriptRoot\obd\journaux" -Directory -Filter '*_volant' | Sort-Object Name | Select-Object -Last 1
        if ($d -and (Test-Path "$($d.FullName)\resultat.json")) {
            $j = Get-Content "$($d.FullName)\resultat.json" -Raw -Encoding UTF8 | ConvertFrom-Json
            Note "Volant : trouvé = $($j.volant.trouve) ($($j.volant.raison)), détail dans $($d.Name)"
        } else { Note 'Volant : pas de résultat (boîtier non connecté ?)' }
    } finally {
        if ($ok) {
            if ($acces -and $acces -ne 'null') {
                & $adb -s $script:dev shell settings put secure enabled_accessibility_services $acces
                & $adb -s $script:dev shell settings put secure accessibility_enabled 1
            }
            Relancer
        }
    }
}

# ------------------------------------------------------------------ 4 à 6. l'écran
Essai 'Voiture 3D, porte et plaque' @'
Sur l'accueil, tourne la voiture 3D avec le doigt, puis ouvre une porte arrière. La vue doit revenir toute seule du
côté de la porte ouverte. Referme-la. Regarde aussi la plaque sur la voiture.
'@ {
    Demande 'La vue est revenue du bon côté ?'
    Demande 'Ta plaque est bien affichée ?'
}

Essai 'Boutons Seul / Passagers' @'
Mets de la musique. Onglet Son -> Alignement : appuie sur « Passagers », attends, puis sur « Seul ».
Les voix doivent passer au centre de la voiture, puis revenir vers toi.
'@ {
    Demande 'Le son a bougé aux deux appuis ?'
}

Essai 'Bouton de l''ordinateur de bord et pause conseillée' @'
1) Appuie 3 fois sur le bout du commodo d'essuie-glace (il change l'affichage de l'ordinateur de bord).
2) Réglages -> « Pause conseillée (fatigue) » -> Voir : un bandeau et une voix doivent te conseiller une pause.
   (La ligne n'existe qu'à partir de la version 0.51.)
'@ {
    Demande 'L''ordinateur de bord a changé d''affichage ?'
    Demande 'La pause conseillée : bandeau vu et voix entendue ?'
}

# ------------------------------------------------------------------ 7. le micro
Essai 'Micro : parler ou chanter' @'
Pour savoir si l'autoradio pourrait baisser la musique quand quelqu'un parle, mais pas quand on chante.
Lance ta musique (CarPlay) au volume habituel : le PC te guide pour 4 petits enregistrements, gardés sur ce PC.
'@ {
    if (-not (AdbPret)) { Note "$($script:n). Pas fait : autoradio non joignable"; return }
    & "$PSScriptRoot\adb\essai_micro.ps1" -Appareil $script:dev | Tee-Object -Variable m
    Note "Micro : $(($m | Where-Object { $_ -match '^(Fin|Le micro)' }) -join ' ')"
}

# ------------------------------------------------------------------ 8. le logo
Essai 'Logo Peugeot au démarrage (repérage)' @'
On regarde seulement où se règle le logo : menu d'usine de l'autoradio (code 3368). NE CHANGE RIEN d'autre dans ce
menu, il règle aussi le boîtier CAN. Le PC prend une capture à chaque Entrée ; le changement se fera après, ensemble.
'@ {
    if (-not (AdbPret)) { Note "$($script:n). Pas fait : autoradio non joignable"; return }
    & "$PSScriptRoot\adb\logo_seance.ps1"
    Note 'Logo : captures faites'
}

# ------------------------------------------------------------------ 9. récupération des journaux, avant de couper
Essai 'Récupérer les journaux de l''autoradio' @'
Le PC copie les journaux de la clé USB branchée sur l'autoradio : tu n'auras pas besoin de me ramener la clé.
'@ {
    if (-not (AdbPret)) { Note "$($script:n). Pas fait : autoradio non joignable"; return }
    $src = & $adb -s $script:dev shell "ls -d /storage/*/Android/data/$pkg/files 2>/dev/null" |
        ForEach-Object { $_.Trim() } | Where-Object { $_ -and $_ -notmatch 'emulated|self' } | Select-Object -First 1
    if (-not $src) { Note 'Clé USB non vue par l''autoradio : ramène-la-moi.'; return }
    $dst = "$racine\journaux\seance-$(Get-Date -Format 'yyyy-MM-dd-HHmm')"
    New-Item -ItemType Directory -Force $dst | Out-Null
    foreach ($x in 'journal', 'export', 'infos-autoradio.txt') { & $adb -s $script:dev pull "$src/$x" $dst | Select-Object -Last 1 }
    Note "Journaux copiés dans $dst"
}

# ------------------------------------------------------------------ 10 et 11. en dernier : ils coupent tout
Essai 'Bouton « Redémarrer l''autoradio »' @'
Applis -> « Redémarrer l'autoradio » -> confirme. L'écran doit s'éteindre puis revenir (environ 1 min).
'@ {
    Demande 'L''autoradio a redémarré ?'
}

Essai 'Redémarrage du moteur en moins de 5 min' @'
Coupe le moteur, attends environ 1 min, redémarre. Cette fois, AUCUN compte à rebours turbo ne doit apparaître.
'@ {
    Demande 'Aucun compte à rebours ?'
}

@"

===== FINI =====
Rapport : $rapport

À faire plus tard, en roulant normalement (rien à noter, tout va dans le journal) :
  - un trajet de plus de 2 h, ou de nuit : la pause conseillée doit se déclencher (version 0.51) ;
  - un plein : l'appli doit annoncer les litres ajoutés ;
  - une accélération franche en 3e ou 4e, seulement sur route plate, dégagée et dans les limites : banc de puissance.
"@
