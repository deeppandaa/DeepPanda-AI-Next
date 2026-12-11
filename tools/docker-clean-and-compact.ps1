<#
.SYNOPSIS
    DeepPanda Docker temizliği ve WSL2 docker_data.vhdx sıkıştırma aracı (Yönetici PowerShell gerektirir).
.DESCRIPTION
    1) Çalışan Docker Desktop üzerinden kullanılmayan konteyner, dangle/eski imaj ve buildx önbelleğini temizler
       (kayıtlı volume ve aktif servisler korunur; eklenti ve önbellek fazlalıkları boşaltılır).
    2) Docker Desktop ve WSL2'yi durdurup aktif VHDX diskini (F:\DeepPanda-Docker-Data\disk\docker_data.vhdx)
       Optimize-VHD (yoksa diskpart) ile sıkıştırarak diske alan iade eder.
#>
param(
    [switch]$PruneAllUnusedImages,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$vhdxPath = "F:\DeepPanda-Docker-Data\disk\docker_data.vhdx"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

Write-Host "=== DeepPanda Docker Bakim & VHDX Sikistirma ===" -ForegroundColor Cyan
Write-Host "Yonetici yetkisi: $isAdmin"

$dockerOk = $false
try {
    docker info --format "ServerVersion={{.ServerVersion}}" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $dockerOk = $true }
} catch {}

if ($dockerOk) {
    Write-Host "`n--- Mevcut Docker disk kullanimi ---"
    docker system df
    if (-not $DryRun) {
        Write-Host "`n--- Kullanilmayan konteyner, build cache ve eski imajlar temizleniyor ---"
        docker container prune -f
        if ($PruneAllUnusedImages) {
            docker image prune -af
        } else {
            docker image prune -f
        }
        docker builder prune -af
        docker network prune -f
        Write-Host "`n--- Temizlik sonrasi Docker disk kullanimi ---"
        docker system df
    }
} else {
    Write-Warning "Docker Desktop su an kapali. Canli imaj/build cache temizligi icin once Docker Desktop'i acin."
}

if (-not (Test-Path -LiteralPath $vhdxPath)) {
    Write-Warning "Hedef VHDX bulunamadi: $vhdxPath"
    exit 0
}

$beforeGB = [math]::Round(((Get-Item -LiteralPath $vhdxPath).Length / 1GB), 2)
Write-Host "`nAktif VHDX boyutu (sikistirma oncesi): $beforeGB GB -> $vhdxPath"

if ($DryRun) {
    Write-Host "[DryRun] WSL shutdown ve VHDX sikistirma atlandi."
    exit 0
}

if (-not $isAdmin) {
    Write-Warning "VHDX sikistirma (Optimize-VHD / diskpart) ve com.docker.service yonetimi Windows Yonetici yetkisi gerektirir."
    Write-Host "Yonetici PowerShell'de calistirin:"
    Write-Host "  powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`"" -ForegroundColor Yellow
    exit 1
}

Write-Host "`n--- Docker ve WSL kapatiliyor ---"
Get-Process "Docker Desktop", "com.docker.backend", "docker-desktop" -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
wsl --shutdown
Start-Sleep -Seconds 3

$optimizeCmd = Get-Command Optimize-VHD -ErrorAction SilentlyContinue
if ($optimizeCmd) {
    Write-Host "--- Optimize-VHD -Mode Full calistiriliyor ---"
    Optimize-VHD -Path $vhdxPath -Mode Full
} else {
    Write-Host "--- diskpart compact vdisk calistiriliyor ---"
    $dpScript = @(
        "select vdisk file=`"$vhdxPath`""
        "attach vdisk readonly"
        "compact vdisk"
        "detach vdisk"
    ) -join "`n"
    $dpFile = Join-Path $env:TEMP ("dp_compact_{0}.txt" -f ([guid]::NewGuid().ToString("N")))
    try {
        [IO.File]::WriteAllText($dpFile, $dpScript, [Text.ASCIIEncoding]::new())
        diskpart /s $dpFile
    } finally {
        Remove-Item -LiteralPath $dpFile -Force -ErrorAction SilentlyContinue
    }
}

$afterGB = [math]::Round(((Get-Item -LiteralPath $vhdxPath).Length / 1GB), 2)
$savedGB = [math]::Round(($beforeGB - $afterGB), 2)
Write-Host "`n[OK] VHDX sikistirma tamamlandi: $beforeGB GB -> $afterGB GB (kazanilan: $savedGB GB)" -ForegroundColor Green
