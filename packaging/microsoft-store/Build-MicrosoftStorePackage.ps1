<#
.SYNOPSIS
    DeepPanda AI Next — Microsoft Store (.msix) ve WinGet Yayın Paketi Üreticisi.

.DESCRIPTION
    1. Microsoft Store görsel PNG karolarını (44x44, 50x50, 150x150, 310x150, 310x310) üretir.
    2. Salt-okunur WindowsApps konteyneriyle %100 uyumlu DeepPanda-StoreLauncher.exe önyükleyicisini derler.
    3. Sır/anahtar içermeyen doğrulanmış müşteri yükünü (DeepPandaPayload.zip + .sha256) paketler.
    4. Windows 10/11 SDK MakeAppx.exe ile şema doğrulanmış dist\DeepPanda-Store.msix paketini üretir.
    5. Yerel test için Authenticode ile imzalar (Partner Center yüklemesinde Microsoft kendi kök CA'sı ile yeniden imzalar)
       ve resmi Microsoft WinGet (winget-pkgs 1.6.0) YAML manifestlerini oluşturur.
#>
[CmdletBinding()]
param(
    [string]$IdentityName = 'DeepPanda.DeepPandaAI',
    [string]$Publisher = 'CN=DeepPanda Local Code Signing',
    [string]$DisplayName = 'DeepPanda AI',
    [string]$PublisherDisplayName = 'DeepPanda',
    [string]$Version = '2.1.7.0',
    [string]$OutputName = 'DeepPanda-Store.msix',
    [string]$SignThumbprint = '',
    [string]$ReleaseDownloadUrl = 'https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/download/v2.1.7/DeepPanda-Setup.exe',
    [switch]$SkipSetupRebuild
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem

$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$distDir = Join-Path $root 'dist'
New-Item -ItemType Directory -Force -Path $distDir | Out-Null

if ($Version -notmatch '^\d+\.\d+\.\d+\.\d+$') {
    throw "MSIX sürümü 4 parçalı (MAJOR.MINOR.PATCH.0) olmalıdır. Girilen: $Version"
}

# 1. Ensure fresh DeepPanda-Setup.exe exists so we extract the exact verified customer payload
$setupExe = Join-Path $distDir 'DeepPanda-Setup.exe'
if (-not $SkipSetupRebuild -or -not (Test-Path -LiteralPath $setupExe -PathType Leaf)) {
    $setupBuilder = Join-Path $root 'packaging\windows\Build-DeepPandaSetup.ps1'
    if (-not [string]::IsNullOrWhiteSpace($SignThumbprint)) {
        & $setupBuilder -LockLicenseEnforcement -CompileSourceless -SignThumbprint $SignThumbprint
    }
    else {
        & $setupBuilder -LockLicenseEnforcement -CompileSourceless
    }
    if ($LASTEXITCODE -ne 0) { throw 'Build-DeepPandaSetup.ps1 basarisiz oldu.' }
}

# 2. Locate Windows SDK MakeAppx.exe & .NET csc.exe
$makeAppxCandidates = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin" -Recurse -Filter "makeappx.exe" -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '\\x64\\makeappx\.exe$' } |
    Sort-Object FullName -Descending
$makeAppx = $makeAppxCandidates | Select-Object -First 1 -ExpandProperty FullName
if (-not $makeAppx) {
    throw 'Windows 10/11 SDK MakeAppx.exe (x64) bulunamadi.'
}

$cscCandidates = @(
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'),
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
)
$csc = $cscCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $csc) { throw 'C# derleyicisi (csc.exe) bulunamadi.' }

$stageDir = Join-Path $root ('_tmp\msix-stage-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path (Join-Path $stageDir 'Assets'), (Join-Path $stageDir 'Payload') | Out-Null

try {
    # 3. Generate Store PNG visual tiles
    $venvPy = Join-Path $root '.venv\Scripts\python.exe'
    $assetGen = Join-Path $PSScriptRoot 'generate_store_assets.py'
    & $venvPy $assetGen --out (Join-Path $stageDir 'Assets')
    if ($LASTEXITCODE -ne 0) { throw 'Store PNG varliklari uretilemedi.' }

    # 4. Compile DeepPanda-StoreLauncher.exe (with Windows.Services.Store WinRT Add-on support when SDK WinMD is present)
    $bootstrapCs = Join-Path $PSScriptRoot 'DeepPandaStoreBootstrap.cs'
    $storeLauncherExe = Join-Path $stageDir 'DeepPanda-StoreLauncher.exe'
    $cscArgs = @(
        '/nologo', '/optimize+', '/target:winexe', '/platform:x64',
        '/r:System.dll', '/r:System.Drawing.dll', '/r:System.Windows.Forms.dll'
    )
    $winmd = Get-ChildItem 'C:\Program Files (x86)\Windows Kits\10\UnionMetadata' -Recurse -Filter 'Windows.winmd' -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\Facade\\' } |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
    $winrtDll = Join-Path (Split-Path $csc -Parent) 'System.Runtime.WindowsRuntime.dll'
    $sysRuntimeFacade = 'C:\Program Files (x86)\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.8\Facades\System.Runtime.dll'
    if ($winmd -and (Test-Path -LiteralPath $winrtDll) -and (Test-Path -LiteralPath $sysRuntimeFacade)) {
        $cscArgs += '/d:HAS_WINRT_STORE'
        $cscArgs += "/r:$winmd"
        $cscArgs += "/r:$winrtDll"
        $cscArgs += "/r:$sysRuntimeFacade"
    }
    $cscArgs += "/out:$storeLauncherExe"
    $cscArgs += $bootstrapCs
    & $csc @cscArgs
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $storeLauncherExe)) {
        throw 'DeepPanda-StoreLauncher.exe derlenemedi.'
    }

    # 5. Extract verified customer payload resources directly from DeepPanda-Setup.exe (zero vendor secrets)
    $extractScript = @"
using System;
using System.IO;
using System.Reflection;
public static class Extractor {
    public static void Run(string exePath, string outDir) {
        Assembly asm = Assembly.ReflectionOnlyLoadFrom(exePath);
        foreach (string resName in new[] { "DeepPandaPayload.zip", "DeepPandaPayload.sha256", "Install-DeepPanda.ps1" }) {
            using (Stream s = asm.GetManifestResourceStream("DeepPandaSetup." + resName) ?? asm.GetManifestResourceStream(resName)) {
                if (s == null) throw new InvalidOperationException("Missing embedded resource: " + resName);
                using (FileStream fs = File.Create(Path.Combine(outDir, resName))) {
                    s.CopyTo(fs);
                }
            }
        }
    }
}
"@
    $extractorId = "Extractor_" + [Guid]::NewGuid().ToString("N")
    $extractorType = Add-Type -TypeDefinition ($extractScript -replace 'class Extractor', "class $extractorId") -PassThru | Select-Object -First 1
    $extractorType::Run($setupExe, (Join-Path $stageDir 'Payload'))

    # Double-check zero private keys or license_admin files inside DeepPandaPayload.zip
    $zipCheck = [System.IO.Compression.ZipFile]::OpenRead((Join-Path $stageDir 'Payload\DeepPandaPayload.zip'))
    try {
        foreach ($entry in $zipCheck.Entries) {
            $entryNorm = $entry.FullName -replace '/', '\'
            $isPublicCaBundle = $entryNorm -match '(?i)^runtimes\\.*\\cacert\.pem$'
            if (-not $isPublicCaBundle -and $entryNorm -match '(?i)(license_admin|private_key|keygen|\.pem$|\.pfx$|(?:^|\\)\.env$)') {
                throw "Guvenlik ihlali: MSIX yukunde yasakli dosya tespit edildi: $($entry.FullName)"
            }
        }
    }
    finally {
        $zipCheck.Dispose()
    }

    # 6. Render AppxManifest.xml
    $manifestTpl = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'AppxManifest.template.xml') -Raw -Encoding UTF8
    $manifestXml = $manifestTpl.
        Replace('{{IDENTITY_NAME}}', [Security.SecurityElement]::Escape($IdentityName)).
        Replace('{{PUBLISHER}}', [Security.SecurityElement]::Escape($Publisher)).
        Replace('{{FOUR_PART_VERSION}}', [Security.SecurityElement]::Escape($Version)).
        Replace('{{DISPLAY_NAME}}', [Security.SecurityElement]::Escape($DisplayName)).
        Replace('{{PUBLISHER_DISPLAY_NAME}}', [Security.SecurityElement]::Escape($PublisherDisplayName))
    [IO.File]::WriteAllText((Join-Path $stageDir 'AppxManifest.xml'), $manifestXml, (New-Object Text.UTF8Encoding($false)))

    # 7. Sign internal launcher before MakeAppx packing if thumbprint provided
    if (-not [string]::IsNullOrWhiteSpace($SignThumbprint)) {
        $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Thumbprint -eq $SignThumbprint } | Select-Object -First 1
        if ($cert) {
            Set-AuthenticodeSignature -LiteralPath $storeLauncherExe -Certificate $cert -HashAlgorithm SHA256 | Out-Null
        }
    }

    # 8. Pack MSIX with strict Windows SDK AppxManifest schema validation
    $msixPath = Join-Path $distDir $OutputName
    & $makeAppx pack /d $stageDir /p $msixPath /o | Out-Host
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $msixPath -PathType Leaf)) {
        throw "MakeAppx.exe MSIX paketlemesi basarisiz oldu (kod $LASTEXITCODE)."
    }

    # 9. Sign outer MSIX via Windows SDK signtool.exe if thumbprint matches Publisher CN
    if (-not [string]::IsNullOrWhiteSpace($SignThumbprint)) {
        $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Thumbprint -eq $SignThumbprint } | Select-Object -First 1
        if ($cert -and $cert.Subject -eq $Publisher) {
            $signTool = Join-Path (Split-Path -Parent $makeAppx) 'signtool.exe'
            if (Test-Path -LiteralPath $signTool -PathType Leaf) {
                & $signTool sign /fd SHA256 /sha1 $SignThumbprint /s My $msixPath | Out-Host
            }
        }
    }

    $msixHash = (Get-FileHash -LiteralPath $msixPath -Algorithm SHA256).Hash
    Set-Content -LiteralPath ($msixPath + '.sha256') -Value "$msixHash  $OutputName" -Encoding ASCII

    # 10. Generate WinGet (Microsoft/winget-pkgs 1.6.0) YAML manifests for DeepPanda-Setup.exe
    $setupHash = (Get-FileHash -LiteralPath $setupExe -Algorithm SHA256).Hash
    $shortVer = ($Version -replace '\.0$', '')
    $wingetDir = Join-Path $PSScriptRoot 'winget'
    New-Item -ItemType Directory -Force -Path $wingetDir | Out-Null

    $versionYaml = @"
# yaml-language-server: `$schema=https://aka.ms/winget-manifest.version.1.6.0.schema.json
PackageIdentifier: DeepPanda.DeepPandaAI
PackageVersion: $shortVer
DefaultLocale: tr-TR
ManifestType: version
ManifestVersion: 1.6.0
"@
    $installerYaml = @"
# yaml-language-server: `$schema=https://aka.ms/winget-manifest.installer.1.6.0.schema.json
PackageIdentifier: DeepPanda.DeepPandaAI
PackageVersion: $shortVer
InstallerType: exe
Scope: user
InstallModes:
  - interactive
  - silent
InstallerSwitches:
  Silent: /quiet
  SilentWithProgress: /quiet
UpgradeBehavior: install
Installers:
  - Architecture: x64
    InstallerUrl: $ReleaseDownloadUrl
    InstallerSha256: $setupHash
ManifestType: installer
ManifestVersion: 1.6.0
"@
    $localeYaml = @"
# yaml-language-server: `$schema=https://aka.ms/winget-manifest.defaultLocale.1.6.0.schema.json
PackageIdentifier: DeepPanda.DeepPandaAI
PackageVersion: $shortVer
PackageLocale: tr-TR
Publisher: $PublisherDisplayName
PackageName: $DisplayName
License: Proprietary
ShortDescription: Yerel GPU hızlandırmalı otonom yazılım mühendisliği, RAG, ikili analiz ve hibrit yapay zeka stüdyosu.
Tags:
  - ai
  - agent
  - ollama
  - developer-tools
  - rag
ManifestType: defaultLocale
ManifestVersion: 1.6.0
"@
    [IO.File]::WriteAllText((Join-Path $wingetDir 'DeepPanda.DeepPandaAI.yaml'), $versionYaml, (New-Object Text.UTF8Encoding($false)))
    [IO.File]::WriteAllText((Join-Path $wingetDir 'DeepPanda.DeepPandaAI.installer.yaml'), $installerYaml, (New-Object Text.UTF8Encoding($false)))
    [IO.File]::WriteAllText((Join-Path $wingetDir 'DeepPanda.DeepPandaAI.locale.tr-TR.yaml'), $localeYaml, (New-Object Text.UTF8Encoding($false)))

    [PSCustomObject]@{
        MsixPath      = $msixPath
        MsixBytes     = (Get-Item -LiteralPath $msixPath).Length
        MsixSha256    = $msixHash
        SetupPath     = $setupExe
        SetupSha256   = $setupHash
        WingetDir     = $wingetDir
        IdentityName  = $IdentityName
        Publisher     = $Publisher
        Version       = $Version
    }
}
finally {
    if (Test-Path -LiteralPath $stageDir) {
        Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
