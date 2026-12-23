# Compile l'appli et lance les tests.
#   .\outils\compiler.ps1             vraie version pour l'autoradio, copiee dans Telechargements
#   .\outils\compiler.ps1 -Emulateur  variante pour l'emulateur du PC (x86, voiture en 2D), sources remises en etat ensuite
param([switch]$Emulateur)
$ErrorActionPreference = 'Stop'
$p = "$(Split-Path -Parent $PSScriptRoot)\projet\lanceur-308"
$env:JAVA_HOME = "$env:LOCALAPPDATA\Programs\jdk-17"
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
$gradle = "$p\app\build.gradle.kts"
$screens = "$p\app\src\main\java\fr\p308\lanceur\ui\Screens.kt"
$apk = "$p\app\build\outputs\apk\release\app-release.apk"
$sortie = Join-Path $env:LOCALAPPDATA 'lanceur-308-build'
New-Item -ItemType Directory -Force $sortie | Out-Null
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Compile($taches) {
    Push-Location $p
    cmd /c ".\gradlew.bat $taches --no-daemon > `"$sortie\gradle.log`" 2>&1"
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) {
        Select-String -Path "$sortie\gradle.log" -Pattern '^e: |FAILED|error:|What went wrong' | Select-Object -First 15 | ForEach-Object Line
        throw "Echec de la compilation (detail : $sortie\gradle.log)"
    }
}

if ($Emulateur) {
    $g0 = [IO.File]::ReadAllText($gradle); $s0 = [IO.File]::ReadAllText($screens)
    try {
        # L'emulateur plante sur la 3D (Filament) : pas de modele, donc vue de dessus en 2D.
        $g1 = [regex]::Replace($g0, 'abiFilters \+= listOf\([^)]*\)', 'abiFilters += listOf("x86")')
        $s1 = $s0.Replace('mutableStateOf(CarModel.location(ctx))', 'mutableStateOf<String?>(null)')
        if ($g1 -eq $g0 -or $s1 -eq $s0) { throw 'Variante emulateur : endroits a modifier introuvables.' }
        [IO.File]::WriteAllText($gradle, $g1, $utf8); [IO.File]::WriteAllText($screens, $s1, $utf8)
        Compile 'assembleRelease'
        Copy-Item $apk "$sortie\lanceur-emulateur.apk" -Force
        "EMULATEUR OK : $sortie\lanceur-emulateur.apk"
    } finally {
        [IO.File]::WriteAllText($gradle, $g0, $utf8); [IO.File]::WriteAllText($screens, $s0, $utf8)
        # Jamais de variante emulateur laissee a la place de la vraie version.
        Remove-Item $apk -Force -ErrorAction SilentlyContinue
    }
} else {
    # L'un apres l'autre : ensemble, Gradle manque de memoire et s'arrete.
    Compile 'testDebugUnitTest'
    Compile 'assembleRelease'
    $x = Get-ChildItem "$p\app\build\test-results\testDebugUnitTest" -Filter *.xml | ForEach-Object { ([xml](Get-Content $_.FullName -Encoding UTF8)).testsuite }
    $v = [regex]::Match([IO.File]::ReadAllText($gradle), 'versionName = "([^"]+)"').Groups[1].Value
    $dest = "$env:USERPROFILE\Downloads\Lanceur308-v$v.apk"
    Copy-Item $apk $dest -Force
    "TESTS : $(($x | Measure-Object tests -Sum).Sum), echecs $(($x | Measure-Object failures -Sum).Sum + ($x | Measure-Object errors -Sum).Sum)"
    "APK : $dest, $((Get-Item $dest).Length) octets"
}
