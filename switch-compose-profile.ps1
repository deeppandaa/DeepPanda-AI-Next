param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('clean', 'default')]
    [string]$Target
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$docker = Get-Command docker.exe -ErrorAction SilentlyContinue
if (-not $docker) { throw 'Docker CLI bulunamadi. Docker Desktop kurup baslatin.' }

& $docker.Source info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) { throw 'Docker Engine calismiyor; profiller degistirilmedi.' }

$defaultProject = 'deeppanda-ai-next'
$cleanProject = 'deeppanda-ai-clean'
$targetProject = if ($Target -eq 'clean') { $cleanProject } else { $defaultProject }
$previousProject = if ($Target -eq 'clean') { $defaultProject } else { $cleanProject }
$profileArgs = @('--profile', 'web')
$downProfileArgs = @('--profile', 'web', '--profile', 'manager')

Push-Location $root
try {
    & $docker.Source compose --project-name $targetProject @profileArgs config --quiet
    if ($LASTEXITCODE -ne 0) { throw "Hedef Compose profili dogrulanamadi: $targetProject" }

    & $docker.Source compose --project-name $previousProject @downProfileArgs down
    if ($LASTEXITCODE -ne 0) { throw "Onceki Compose profili durdurulamadi: $previousProject" }

    & $docker.Source compose --project-name $targetProject @profileArgs up -d
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Etkin profil: $targetProject. Compose volume'lari silinmedi."
        return
    }

    $startCode = $LASTEXITCODE
    & $docker.Source compose --project-name $previousProject @profileArgs up -d
    if ($LASTEXITCODE -eq 0) {
        throw "Hedef profil baslatilamadi (kod $startCode); onceki profil yeniden baslatildi."
    }
    throw "Hedef profil baslatilamadi (kod $startCode) ve onceki profil geri yuklenemedi. Onceki profil: $previousProject."
}
finally {
    Pop-Location
}
