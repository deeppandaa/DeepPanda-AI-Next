param(
    [string]$OutputName = 'DeepPanda-Setup.exe',
    [string]$OutputDirectory = '',
    [string]$SignThumbprint = '',
    [switch]$SignWithDevCert,
    [switch]$CompileSourceless,
    [switch]$LockLicenseEnforcement,
    [switch]$SkipCanary
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$outputDir = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $root 'dist'
}
elseif ([IO.Path]::IsPathRooted($OutputDirectory)) {
    $OutputDirectory
}
else {
    Join-Path $root $OutputDirectory
}
if ([IO.Path]::GetFileName($OutputName) -ne $OutputName -or [IO.Path]::GetExtension($OutputName) -ne '.exe') {
    throw 'OutputName must be a filename ending in .exe.'
}
$compilerCandidates = @(
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'),
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
)
$compiler = $compilerCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $compiler) { throw 'Windows .NET Framework C# compiler not found; setup was not built.' }

$requiredFiles = @(
    'desktop\app.py', 'desktop\requirements.txt', 'backend\app\main.py',
    'backend\Dockerfile', 'frontend\Dockerfile', 'docker-compose.yml',
    'docker-compose.local-services.yml', 'tools\python-runtime.json',
    'tools\deeppanda_doctor.py', 'tools\build_local_graph.py',
    'tools\run-isolated-python.ps1',
    'switch-compose-profile.ps1',
    'ARCHITECTURE.md',
    'runtimes\python-3.12.10\tools\python.exe', 'run-desktop.ps1',
    'setup-python.ps1', 'install-desktop.ps1', 'build-desktop-launcher.ps1',
    'tools\DeepPandaLauncher.cs'
)
foreach ($relative in $requiredFiles) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $relative))) {
        throw "Required project file is missing: $relative"
    }
}

if (-not $SkipCanary) {
    $canaryPy = Join-Path $root 'tools\release_canary.py'
    $canaryPython = Join-Path $root '.venv\Scripts\python.exe'
    $canaryDepsReady = $false
    if ((Test-Path -LiteralPath $canaryPy) -and (Test-Path -LiteralPath $canaryPython)) {
        & $canaryPython -c "import fastapi, httpx" 2>$null | Out-Null
        $canaryDepsReady = ($LASTEXITCODE -eq 0)
    }
    if ($canaryDepsReady) {
        Write-Host 'Running 20-item Pre-Build Release Canary Gate...'
        & $canaryPython $canaryPy
        if ($LASTEXITCODE -ne 0) {
            throw "Release Canary Gate failed with exit code $LASTEXITCODE; setup build aborted."
        }
    }
    elseif (Test-Path -LiteralPath $canaryPy) {
        Write-Host 'Skipping Release Canary Gate (.venv backend dependencies not installed on this runner).'
    }
}

New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
$launcherStage = Join-Path $root ('_tmp\windows-launcher-' + [Guid]::NewGuid().ToString('N'))
$launcher = Join-Path $launcherStage 'DeepPanda.exe'
$stage = Join-Path $root ('_tmp\windows-setup-' + [Guid]::NewGuid().ToString('N'))
$payloadRoot = Join-Path $stage 'payload'
New-Item -ItemType Directory -Path $payloadRoot -Force | Out-Null

function Copy-Tree([string]$Source, [string]$Destination, [string[]]$ExcludedDirectories = @(), [string[]]$ExcludedFiles = @()) {
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    $arguments = @($Source, $Destination, '/E', '/COPY:DAT', '/DCOPY:DAT', '/R:2', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NP')
    if ($ExcludedDirectories.Count -gt 0) { $arguments += @('/XD') + $ExcludedDirectories }
    if ($ExcludedFiles.Count -gt 0) { $arguments += @('/XF') + $ExcludedFiles }
    & robocopy.exe @arguments | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Could not stage files from $Source (robocopy $LASTEXITCODE)." }
}

function Copy-RootFile([string]$Relative) {
    $source = Join-Path $root $Relative
    if (Test-Path -LiteralPath $source -PathType Leaf) {
        $destination = Join-Path $payloadRoot $Relative
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
        Copy-Item -LiteralPath $source -Destination $destination -Force
    }
}

try {
    & (Join-Path $root 'build-desktop-launcher.ps1') -OutputPath $launcher
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
        throw 'The Qt launcher could not be built; setup was not packaged.'
    }
    $webLauncher = Join-Path $launcherStage 'DeepPanda-Web.exe'
    & (Join-Path $root 'build-web-launcher.ps1') -OutputPath $webLauncher
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $webLauncher -PathType Leaf)) {
        throw 'The Web launcher could not be built; setup was not packaged.'
    }
    $cliLauncher = Join-Path $launcherStage 'DeepPanda-CLI.exe'
    & (Join-Path $root 'build-cli-launcher.ps1') -OutputPath $cliLauncher
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $cliLauncher -PathType Leaf)) {
        throw 'The CLI launcher could not be built; setup was not packaged.'
    }
    $workerLauncher = Join-Path $launcherStage 'DeepPandaWorker.exe'
    $workerCs = Join-Path $root 'tools\DeepPandaWorkerLauncher.cs'
    if (Test-Path -LiteralPath $workerCs -PathType Leaf) {
        & $compiler /nologo /optimize+ "/out:$workerLauncher" $workerCs
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $workerLauncher -PathType Leaf)) {
            throw 'The DeepPandaWorker launcher could not be built; setup was not packaged.'
        }
    }

    $signScript = Join-Path $PSScriptRoot 'Manage-SigningAndStartup.ps1'
    if ((-not [string]::IsNullOrWhiteSpace($SignThumbprint) -or $SignWithDevCert) -and (Test-Path -LiteralPath $signScript -PathType Leaf)) {
        if (-not [string]::IsNullOrWhiteSpace($SignThumbprint)) {
            & $signScript -Action SignBinaries -RootPath $launcherStage -CertificateThumbprint $SignThumbprint
        }
        elseif ($SignWithDevCert) {
            & $signScript -Action SignBinaries -RootPath $launcherStage -CreateSelfSignedDevCert
        }
    }

    Copy-Tree (Join-Path $root 'backend') (Join-Path $payloadRoot 'backend') @('tests', '__pycache__', '.pytest_cache') @('*.pyc')
    Copy-Tree (Join-Path $root 'graphify') (Join-Path $payloadRoot 'graphify') @('__pycache__', '.pytest_cache') @('*.pyc')
    if (Test-Path -LiteralPath (Join-Path $root 'cli')) {
        Copy-Tree (Join-Path $root 'cli') (Join-Path $payloadRoot 'cli') @('__pycache__') @('*.pyc')
    }
    Copy-Tree (Join-Path $root 'desktop') (Join-Path $payloadRoot 'desktop') @('tests', '__pycache__', '.pytest_cache') @('*.pyc', 'settings.ini')
    Copy-Tree (Join-Path $root 'frontend') (Join-Path $payloadRoot 'frontend') @('node_modules', 'dist', '__pycache__') @('*.pyc')
    Copy-Tree (Join-Path $root 'tools') (Join-Path $payloadRoot 'tools') @('node_modules', 'license_admin', '__pycache__', '.pytest_cache') @('*.pyc', '.npmrc', 'deeppanda_keygen.py', 'deeppanda_keygen_gui.py', 'deeppanda_update_publisher.py', 'DeepPandaKeygenLauncher.cs')
    Copy-Tree (Join-Path $root 'runtimes\python-3.12.10') `
        (Join-Path $payloadRoot 'runtimes\python-3.12.10') @('__pycache__', '.pytest_cache') @('*.pyc')
    Copy-Tree $PSScriptRoot (Join-Path $payloadRoot 'packaging\windows') @('__pycache__') @('*.pyc', 'Build-DeepPandaSetup.ps1', 'DeepPandaSetup.cs')
    if (Test-Path -LiteralPath (Join-Path $root 'packaging\ollama')) {
        Copy-Tree (Join-Path $root 'packaging\ollama') (Join-Path $payloadRoot 'packaging\ollama') @('__pycache__') @('*.pyc')
    }
    if (Test-Path -LiteralPath (Join-Path $root 'docs')) {
        Copy-Tree (Join-Path $root 'docs') (Join-Path $payloadRoot 'docs') @('__pycache__') @('*.pyc')
    }
    if (Test-Path -LiteralPath (Join-Path $root 'deploy')) {
        Copy-Tree (Join-Path $root 'deploy') (Join-Path $payloadRoot 'deploy') @('__pycache__') @('.env.prod', '*.pem', '*.key')
    }

    foreach ($relative in @(
        'run-desktop.ps1', 'run-web.ps1', 'setup-python.ps1', 'setup-native-brain.ps1', 'install-desktop.ps1',
        'build-desktop-launcher.ps1', 'build-web-launcher.ps1', 'build-cli-launcher.ps1', 'setup_freellmapi.ps1', 'setup-tools.ps1',
        'setup-cline.ps1', 'setup-gemini-cli.ps1', 'Sign-Installer.ps1', 'README.md',
        'INSTALL.md', 'CHANGELOG.md',
        'switch-compose-profile.ps1',
        'ARCHITECTURE.md',
        'model-area-priorities.json',
        'requirements-local-ai.txt'
    )) { Copy-RootFile $relative }
    foreach ($file in Get-ChildItem -LiteralPath $root -File -Filter 'docker-compose*.yml') {
        Copy-RootFile $file.Name
    }
    foreach ($relative in @('.env.example', '.ai-next-cloud.env.example')) { Copy-RootFile $relative }
    New-Item -ItemType Directory -Force -Path `
        (Join-Path $payloadRoot 'data'), (Join-Path $payloadRoot 'models'),
        (Join-Path $payloadRoot 'projects'), (Join-Path $payloadRoot '.tools'),
        (Join-Path $payloadRoot '_tmp'), (Join-Path $payloadRoot 'dist') | Out-Null
    Copy-Item -LiteralPath $launcher -Destination (Join-Path $payloadRoot 'dist\DeepPanda.exe')
    Copy-Item -LiteralPath $webLauncher -Destination (Join-Path $payloadRoot 'dist\DeepPanda-Web.exe')
    Copy-Item -LiteralPath $cliLauncher -Destination (Join-Path $payloadRoot 'DeepPanda-CLI.exe')
    Copy-Item -LiteralPath $cliLauncher -Destination (Join-Path $payloadRoot 'dist\DeepPanda-CLI.exe')
    if (Test-Path -LiteralPath $workerLauncher -PathType Leaf) {
        Copy-Item -LiteralPath $workerLauncher -Destination (Join-Path $payloadRoot 'DeepPandaWorker.exe')
        Copy-Item -LiteralPath $workerLauncher -Destination (Join-Path $payloadRoot 'dist\DeepPandaWorker.exe')
    }

    if ($LockLicenseEnforcement) {
        $stagedMain = Join-Path $payloadRoot 'backend\app\main.py'
        if (-not (Test-Path -LiteralPath $stagedMain -PathType Leaf)) {
            throw "Staged backend/app/main.py not found for license lock."
        }
        $mainText = [IO.File]::ReadAllText($stagedMain, [Text.Encoding]::UTF8)
        if ($mainText -notmatch '_LOCKED_LICENSE_ENFORCEMENT\s*=\s*False') {
            throw "_LOCKED_LICENSE_ENFORCEMENT sentinel not found in backend/app/main.py."
        }
        $lockedText = $mainText -replace '_LOCKED_LICENSE_ENFORCEMENT\s*=\s*False', '_LOCKED_LICENSE_ENFORCEMENT = True'
        [IO.File]::WriteAllText($stagedMain, $lockedText, (New-Object Text.UTF8Encoding($false)))
    }

    if ($CompileSourceless) {
        $bundledPython = Join-Path $root 'runtimes\python-3.12.10\tools\python.exe'
        $codeDirs = @('backend', 'desktop', 'graphify', 'cli', 'tools')
        foreach ($dirName in $codeDirs) {
            $targetCodeDir = Join-Path $payloadRoot $dirName
            if (Test-Path -LiteralPath $targetCodeDir -PathType Container) {
                & $bundledPython -I -m compileall -b -f -q $targetCodeDir
                if ($LASTEXITCODE -ne 0) {
                    throw "Bytecode compilation failed for $dirName (exit $LASTEXITCODE)."
                }
                Get-ChildItem -LiteralPath $targetCodeDir -Recurse -Force -File -Filter '*.py' |
                    Remove-Item -Force
                Get-ChildItem -LiteralPath $targetCodeDir -Recurse -Force -Directory |
                    Where-Object { $_.Name -eq '__pycache__' } |
                    Remove-Item -Recurse -Force
            }
        }
        # Strip internal vendor docs, C# launcher sources, and build/signing scripts from public trial bundle
        foreach ($stripDir in @('docs', 'deploy')) {
            $sd = Join-Path $payloadRoot $stripDir
            if (Test-Path -LiteralPath $sd) { Remove-Item -LiteralPath $sd -Recurse -Force }
        }
        foreach ($stripFile in @(
            'ARCHITECTURE.md', 'INSTALL.md', 'CHANGELOG.md', 'Sign-Installer.ps1',
            'build-desktop-launcher.ps1', 'build-web-launcher.ps1', 'build-cli-launcher.ps1'
        )) {
            $sf = Join-Path $payloadRoot $stripFile
            if (Test-Path -LiteralPath $sf) { Remove-Item -LiteralPath $sf -Force }
        }
        Get-ChildItem -LiteralPath (Join-Path $payloadRoot 'tools') -Recurse -Force -File -Filter '*.cs' -ErrorAction SilentlyContinue |
            Remove-Item -Force

        if ($OutputName -match 'Trial') {
            $trialReadme = @"
# DeepPanda AI Next (v2.1.9) — 30-Day Free Trial / 30 Günlük Ücretsiz Deneme Sürümü

Kurulum tamamlandığında Başlat Menüsü veya Masaüstündeki **DeepPanda** kısayolundan uygulamayı başlatabilirsiniz.

- **Deneme Süresi:** İlk açılıştan itibaren **30 gün** çevrimdışı ücretsiz deneme otomatik tanımlanır.
- **Tam Lisans (`VANA1` / `.dplic`):** Deneme süresi sonunda kesintisiz kullanım için uygulama içindeki **Lisans Merkezi** ekranından `VANA1` anahtarınızı veya şifreli `.dplic` lisans dosyanızı etkinleştirebilirsiniz.
- **Resmî Dokümantasyon & Beta Kanalı:** https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-
- **İletişim & Lisans Talebi:** https://github.com/deeppandaa
"@
            [IO.File]::WriteAllText((Join-Path $payloadRoot 'README.md'), $trialReadme, (New-Object Text.UTF8Encoding($false)))
        }

        $remainingPy = @(
            foreach ($dirName in $codeDirs) {
                $td = Join-Path $payloadRoot $dirName
                if (Test-Path -LiteralPath $td) {
                    Get-ChildItem -LiteralPath $td -Recurse -Force -File -Filter '*.py'
                }
            }
        )
        if ($remainingPy.Count -gt 0) {
            throw "Sourceless build check failed — residual .py files remained: $($remainingPy.FullName -join ', ')"
        }
    }

    $forbidden = [System.Collections.Generic.List[string]]::new()
    foreach ($file in Get-ChildItem -LiteralPath $payloadRoot -File -Recurse -Force) {
        if ((($file.Name -match '(^\.env|\.env$|settings\.ini$|^mcp-servers\.json$|license_private_key|keygen)') -and
            $file.Name -notmatch '\.example$')) {
            $forbidden.Add($file.FullName)
        }
    }
    foreach ($directory in @((Join-Path $payloadRoot 'data'), (Join-Path $payloadRoot 'projects'))) {
        foreach ($file in Get-ChildItem -LiteralPath $directory -File -Recurse -Force) {
            $forbidden.Add($file.FullName)
        }
    }
    foreach ($directory in Get-ChildItem -LiteralPath $payloadRoot -Directory -Recurse -Force |
        Where-Object { $_.Name -in @('node_modules', '__pycache__', '.pytest_cache') }) {
        $forbidden.Add($directory.FullName)
    }
    if ($forbidden.Count -gt 0) { throw "Private configuration or user data would enter the setup payload: $($forbidden -join ', ')" }

    $archive = Join-Path $stage 'DeepPandaPayload.zip'
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $payloadRoot, $archive, [System.IO.Compression.CompressionLevel]::Fastest, $false
    )
    $payloadHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    Set-Content -LiteralPath (Join-Path $stage 'DeepPandaPayload.sha256') -Value $payloadHash -NoNewline -Encoding ASCII
    $bootstrap = Join-Path $stage 'Install-DeepPanda.ps1'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Install-DeepPanda.ps1') -Destination $bootstrap

    $output = Join-Path $outputDir $OutputName
    $source = Join-Path $PSScriptRoot 'DeepPandaSetup.cs'
    $compilerArgs = @(
        '/nologo', '/target:winexe', '/optimize+',
        '/reference:System.Drawing.dll',
        '/reference:System.Windows.Forms.dll',
        '/reference:System.IO.Compression.dll',
        '/reference:System.IO.Compression.FileSystem.dll',
        "/resource:$archive,DeepPandaSetup.DeepPandaPayload.zip",
        "/resource:$(Join-Path $stage 'DeepPandaPayload.sha256'),DeepPandaSetup.DeepPandaPayload.sha256",
        "/resource:$bootstrap,DeepPandaSetup.Install-DeepPanda.ps1",
        "/out:$output",
        $source
    )
    & $compiler @compilerArgs
    if ($LASTEXITCODE -ne 0) { throw "Setup compiler failed with exit code $LASTEXITCODE." }
    if ((-not [string]::IsNullOrWhiteSpace($SignThumbprint) -or $SignWithDevCert) -and (Test-Path -LiteralPath $signScript -PathType Leaf)) {
        if (-not [string]::IsNullOrWhiteSpace($SignThumbprint)) {
            & $signScript -Action SignBinaries -RootPath $outputDir -CertificateThumbprint $SignThumbprint
        }
        elseif ($SignWithDevCert) {
            & $signScript -Action SignBinaries -RootPath $outputDir -CreateSelfSignedDevCert
        }
    }
    $hashName = [IO.Path]::GetFileNameWithoutExtension($OutputName) + '.sha256'
    Get-FileHash -LiteralPath $output -Algorithm SHA256 |
        ForEach-Object { "$($_.Hash.ToLowerInvariant())  $([IO.Path]::GetFileName($output))" } |
        Set-Content -LiteralPath (Join-Path $outputDir $hashName) -Encoding ASCII

    [pscustomobject]@{
        Setup = $output
        SetupBytes = (Get-Item -LiteralPath $output).Length
        PayloadBytes = (Get-Item -LiteralPath $archive).Length
        PayloadSha256 = $payloadHash
        SetupSha256 = (Get-FileHash -LiteralPath $output -Algorithm SHA256).Hash
    }
}
finally {
    if (Test-Path -LiteralPath $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
    if (Test-Path -LiteralPath $launcherStage) {
        Remove-Item -LiteralPath $launcherStage -Recurse -Force
    }
}
