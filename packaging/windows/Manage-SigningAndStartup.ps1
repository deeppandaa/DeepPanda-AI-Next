param(
    [ValidateSet('Status', 'EnableStartup', 'DisableStartup', 'SignBinaries')]
    [string]$Action = 'Status',
    [ValidateSet('ServicesOnly', 'WebStudio', 'Desktop')]
    [string]$StartupTarget = 'ServicesOnly',
    [string]$RootPath = '',
    [string]$CertificateThumbprint = '',
    [string]$PfxPath = '',
    [securestring]$PfxPassword,
    [string]$TimestampServer = '',
    [switch]$CreateSelfSignedDevCert,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runValueName = 'DeepPanda'

function Resolve-DeepPandaRoot([string]$Candidate) {
    if (-not [string]::IsNullOrWhiteSpace($Candidate)) {
        return [System.IO.Path]::GetFullPath($Candidate)
    }
    $repoCandidate = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
    if (Test-Path -LiteralPath (Join-Path $repoCandidate 'docker-compose.yml') -PathType Leaf) {
        return $repoCandidate
    }
    $installedCandidate = [System.IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Programs\DeepPanda'))
    if (Test-Path -LiteralPath $installedCandidate -PathType Container) {
        return $installedCandidate
    }
    return $repoCandidate
}

function Get-TargetBinaries([string]$BaseRoot) {
    $candidates = @(
        (Join-Path $BaseRoot 'dist\DeepPanda.exe'),
        (Join-Path $BaseRoot 'dist\DeepPanda-Web.exe'),
        (Join-Path $BaseRoot 'dist\DeepPanda-CLI.exe'),
        (Join-Path $BaseRoot 'DeepPanda-CLI.exe'),
        (Join-Path $BaseRoot 'dist\DeepPanda-Setup.exe'),
        (Join-Path $BaseRoot 'dist\DeepPanda-License-Studio.exe'),
        (Join-Path $BaseRoot 'DeepPanda.exe'),
        (Join-Path $BaseRoot 'DeepPanda-Web.exe'),
        (Join-Path $BaseRoot 'DeepPanda-Setup.exe'),
        (Join-Path $BaseRoot 'DeepPanda-License-Studio.exe')
    )
    $seen = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    $list = [System.Collections.Generic.List[string]]::new()
    foreach ($item in $candidates) {
        $full = [System.IO.Path]::GetFullPath($item)
        if ((Test-Path -LiteralPath $full -PathType Leaf) -and $seen.Add($full)) {
            $list.Add($full)
        }
    }
    foreach ($searchDir in @($BaseRoot, (Join-Path $BaseRoot 'dist'))) {
        if (Test-Path -LiteralPath $searchDir -PathType Container) {
            foreach ($setupExe in Get-ChildItem -LiteralPath $searchDir -File -Filter 'DeepPanda*Setup*.exe' -ErrorAction SilentlyContinue) {
                if ($seen.Add($setupExe.FullName)) {
                    $list.Add($setupExe.FullName)
                }
            }
        }
    }
    return $list
}

function Get-StartupCommand([string]$BaseRoot, [string]$Mode) {
    $psExe = Join-Path ([Environment]::GetFolderPath('System')) 'WindowsPowerShell\v1.0\powershell.exe'
    switch ($Mode) {
        'Desktop' {
            $exe = Join-Path $BaseRoot 'dist\DeepPanda.exe'
            if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
                throw "Masaustu baslatici bulunamadi: $exe"
            }
            return ('"{0}"' -f $exe)
        }
        'WebStudio' {
            $exe = Join-Path $BaseRoot 'dist\DeepPanda-Web.exe'
            if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
                throw "Web baslatici bulunamadi: $exe"
            }
            return ('"{0}"' -f $exe)
        }
        default {
            $webScript = Join-Path $BaseRoot 'run-web.ps1'
            if (-not (Test-Path -LiteralPath $webScript -PathType Leaf)) {
                throw "Servis baslatma betigi bulunamadi: $webScript"
            }
            return ('"{0}" -NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{1}" -NoBrowser' -f $psExe, $webScript)
        }
    }
}

function Get-SigningCertificate {
    if (-not [string]::IsNullOrWhiteSpace($PfxPath)) {
        if (-not (Test-Path -LiteralPath $PfxPath -PathType Leaf)) {
            throw "PFX dosyasi bulunamadi: $PfxPath"
        }
        $flags = [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::Exportable
        if ($PfxPassword) {
            return New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($PfxPath, $PfxPassword, $flags)
        }
        return New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($PfxPath)
    }
    if (-not [string]::IsNullOrWhiteSpace($CertificateThumbprint)) {
        $clean = ($CertificateThumbprint -replace '\s+', '').ToUpperInvariant()
        $cert = Get-ChildItem -Path 'Cert:\CurrentUser\My', 'Cert:\LocalMachine\My' -ErrorAction SilentlyContinue |
            Where-Object { $_.Thumbprint -eq $clean -and $_.HasPrivateKey } |
            Select-Object -First 1
        if (-not $cert) {
            throw "Belirtilen thumbprint ile ozel anahtarli kod imzalama sertifikasi bulunamadi: $clean"
        }
        return $cert
    }
    if ($CreateSelfSignedDevCert) {
        $existing = Get-ChildItem -Path 'Cert:\CurrentUser\My' -CodeSigningCert -ErrorAction SilentlyContinue |
            Where-Object { $_.Subject -eq 'CN=DeepPanda Local Code Signing' -and $_.NotAfter -gt (Get-Date).AddDays(7) } |
            Sort-Object NotAfter -Descending |
            Select-Object -First 1
        if ($existing) {
            return $existing
        }
        return New-SelfSignedCertificate `
            -Type CodeSigningCert `
            -Subject 'CN=DeepPanda Local Code Signing' `
            -CertStoreLocation 'Cert:\CurrentUser\My' `
            -KeyExportPolicy Exportable `
            -NotAfter (Get-Date).AddYears(3)
    }
    throw 'Imzalama icin -CertificateThumbprint, -PfxPath veya yerel gelistirici testi icin -CreateSelfSignedDevCert belirtin.'
}

$resolvedRoot = Resolve-DeepPandaRoot $RootPath

if ($Action -eq 'EnableStartup') {
    New-Item -Path $runKey -Force | Out-Null
    $cmd = Get-StartupCommand -BaseRoot $resolvedRoot -Mode $StartupTarget
    New-ItemProperty -Path $runKey -Name $runValueName -Value $cmd -PropertyType String -Force | Out-Null
}
elseif ($Action -eq 'DisableStartup') {
    if (Test-Path -LiteralPath $runKey) {
        Remove-ItemProperty -Path $runKey -Name $runValueName -ErrorAction SilentlyContinue
    }
}
elseif ($Action -eq 'SignBinaries') {
    $cert = Get-SigningCertificate
    $targets = Get-TargetBinaries $resolvedRoot
    if ($targets.Count -eq 0) {
        throw "Imzalanacak EXE bulunamadi: $resolvedRoot"
    }
    foreach ($exePath in $targets) {
        $signParams = @{
            LiteralPath   = $exePath
            Certificate   = $cert
            HashAlgorithm = 'SHA256'
        }
        if (-not [string]::IsNullOrWhiteSpace($TimestampServer)) {
            $signParams['TimestampServer'] = $TimestampServer
        }
        $sigResult = Set-AuthenticodeSignature @signParams
        if ($sigResult.Status -in @('NotSigned', 'HashMismatch')) {
            throw "Imzalama basarisiz ($($sigResult.Status)): $exePath - $($sigResult.StatusMessage)"
        }
        $shaFile = [IO.Path]::ChangeExtension($exePath, '.sha256')
        if (Test-Path -LiteralPath $shaFile -PathType Leaf) {
            $hashHex = (Get-FileHash -LiteralPath $exePath -Algorithm SHA256).Hash.ToLowerInvariant()
            "$hashHex  $([IO.Path]::GetFileName($exePath))" | Set-Content -LiteralPath $shaFile -Encoding ASCII
        }
    }
}

$startupValue = $null
if (Test-Path -LiteralPath $runKey) {
    $props = Get-ItemProperty -LiteralPath $runKey -Name $runValueName -ErrorAction SilentlyContinue
    if ($null -ne $props -and $props.PSObject.Properties.Match($runValueName).Count -gt 0) {
        $startupValue = [string]$props.$runValueName
    }
}

$binaryStatuses = foreach ($exePath in (Get-TargetBinaries $resolvedRoot)) {
    $sig = Get-AuthenticodeSignature -LiteralPath $exePath
    [pscustomobject]@{
        name        = [IO.Path]::GetFileName($exePath)
        path        = $exePath
        status      = [string]$sig.Status
        signer      = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { $null }
        thumbprint  = if ($sig.SignerCertificate) { $sig.SignerCertificate.Thumbprint } else { $null }
        valid_until = if ($sig.SignerCertificate) { $sig.SignerCertificate.NotAfter.ToString('o') } else { $null }
    }
}

$report = [ordered]@{
    action          = $Action
    root            = $resolvedRoot
    startup_enabled = -not [string]::IsNullOrWhiteSpace($startupValue)
    startup_command = $startupValue
    binaries        = @($binaryStatuses)
}

if ($Json) {
    $report | ConvertTo-Json -Depth 5
}
else {
    Write-Output "Kök dizin       : $($report.root)"
    Write-Output "Otomatik başlat : $(if ($report.startup_enabled) { 'Etkin (' + $report.startup_command + ')' } else { 'Devre dışı' })"
    foreach ($b in $report.binaries) {
        $signerText = if ($b.signer) { " [$($b.signer)]" } else { '' }
        Write-Output ("  - {0,-28} : {1}{2}" -f $b.name, $b.status, $signerText)
    }
}
