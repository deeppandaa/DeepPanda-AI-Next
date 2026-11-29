<#
.SYNOPSIS
    DeepPanda AI Next — Windows EXE ve Kurulum Paketi Authenticode İmzalama Betiği.

.DESCRIPTION
    Depodaki tüm çalıştırılabilir başlatıcıları (DeepPanda.exe, DeepPanda-Web.exe,
    DeepPanda-CLI.exe, DeepPanda-License-Studio.exe) ve DeepPanda-Setup.exe kurulum
    paketini SHA-256 Authenticode ile imzalar ve eşlik eden .sha256 özet dosyalarını
    otomatik günceller.

.EXAMPLE
    # Yerel geliştirici kod imzalama sertifikasıyla imzala:
    .\Sign-Installer.ps1 -CreateSelfSignedDevCert

.EXAMPLE
    # Kurumsal OV/EV sertifika parmak izi ve zaman damgası sunucusuyla imzala:
    .\Sign-Installer.ps1 -CertificateThumbprint "0123456789ABCDEF..." -TimestampServer "http://timestamp.digicert.com"

.EXAMPLE
    # Yalnızca mevcut imza durumlarını denetle:
    .\Sign-Installer.ps1 -StatusOnly
#>
[CmdletBinding()]
param(
    [string]$CertificateThumbprint = '',
    [string]$PfxPath = '',
    [securestring]$PfxPassword,
    [string]$TimestampServer = '',
    [switch]$CreateSelfSignedDevCert,
    [switch]$StatusOnly,
    [string]$RootPath = '',
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$resolvedRoot = if ([string]::IsNullOrWhiteSpace($RootPath)) {
    $PSScriptRoot
}
else {
    [System.IO.Path]::GetFullPath($RootPath)
}

$manageScript = Join-Path $PSScriptRoot 'packaging\windows\Manage-SigningAndStartup.ps1'
if (-not (Test-Path -LiteralPath $manageScript -PathType Leaf)) {
    throw "İmzalama motoru bulunamadı: $manageScript"
}

$forwardParams = @{
    Action   = if ($StatusOnly) { 'Status' } else { 'SignBinaries' }
    RootPath = $resolvedRoot
}
if (-not [string]::IsNullOrWhiteSpace($CertificateThumbprint)) {
    $forwardParams['CertificateThumbprint'] = $CertificateThumbprint
}
if (-not [string]::IsNullOrWhiteSpace($PfxPath)) {
    $forwardParams['PfxPath'] = $PfxPath
}
if ($PSBoundParameters.ContainsKey('PfxPassword') -and $null -ne $PfxPassword) {
    $forwardParams['PfxPassword'] = $PfxPassword
}
if (-not [string]::IsNullOrWhiteSpace($TimestampServer)) {
    $forwardParams['TimestampServer'] = $TimestampServer
}
if ($CreateSelfSignedDevCert) {
    $forwardParams['CreateSelfSignedDevCert'] = $true
}
if ($Json) {
    $forwardParams['Json'] = $true
}

& $manageScript @forwardParams
