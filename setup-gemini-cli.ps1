param(
    [string]$ZipPath = '',
    [string]$ExpectedSha256 = '',
    [switch]$VerifyOnly
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
. (Join-Path $root 'tools\project-env.ps1')

$runtime = Get-Content (Join-Path $root 'tools\package.json') -Raw | ConvertFrom-Json
$nodeRoot = Join-Path $root ('.tools\runtime\node-v' + $runtime.deeppanda.nodeVersion + '-win-x64')
$node = Join-Path $nodeRoot 'node.exe'
$npmCli = Join-Path $nodeRoot 'node_modules\npm\bin\npm-cli.js'

if (-not (Test-Path -LiteralPath $node)) {
    throw 'Once setup-tools.ps1 ile proje Node ortamini kurun.'
}
if ((Get-FileHash -LiteralPath $node -Algorithm SHA256).Hash.ToLowerInvariant() -ne $runtime.deeppanda.nodeExecutableSha256) {
    throw 'Proje Node SHA-256 dogrulamasi basarisiz; Gemini CLI kurulumu durduruldu.'
}

$target = Join-Path $root '.tools\gemini-cli'
$bundleJs = Join-Path $target 'bundle\gemini.js'
$stateDir = Join-Path $root '.tools\gemini-cli-state'
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

if ($VerifyOnly) {
    if (-not (Test-Path -LiteralPath $bundleJs)) {
        throw 'Yerel Gemini CLI paketi (.tools\gemini-cli\bundle\gemini.js) bulunamadi.'
    }
    $env:GEMINI_CLI_HOME = $stateDir
    $ver = (& $node $bundleJs --version 2>&1 | Select-Object -Last 1).ToString().Trim()
    if ($LASTEXITCODE -ne 0 -or -not $ver) {
        throw "Gemini CLI dogrulamasi basarisiz: $ver"
    }
    Write-Host "Gemini CLI dogrulandi: $ver"
    exit 0
}

if ([string]::IsNullOrWhiteSpace($ZipPath) -or -not (Test-Path -LiteralPath $ZipPath)) {
    throw "Gecerli bir Gemini CLI arsiv yolu (-ZipPath) belirtilmelidir: $ZipPath"
}
if (-not [string]::IsNullOrWhiteSpace($ExpectedSha256)) {
    $actualZipSha = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualZipSha -ne $ExpectedSha256.Trim().ToLowerInvariant()) {
        throw "Gemini CLI arsiv SHA-256 dogrulamasi basarisiz! Beklenen: $ExpectedSha256, Gercek: $actualZipSha"
    }
}

$pythonExe = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw 'Once setup-python.ps1 ile dogrulanmis .venv ortami kurulmalidir.'
}

Write-Host "Arsiv cikariliyor: $ZipPath ..."
& $pythonExe -c "
import shutil, sys, zipfile
from pathlib import Path

zip_path = Path(sys.argv[1])
target = Path(sys.argv[2])
if target.exists():
    shutil.rmtree(target)
target.mkdir(parents=True, exist_ok=True)
target_resolved = target.resolve()

with zipfile.ZipFile(zip_path) as zf:
    names = zf.namelist()
    prefix = 'gemini-cli-main/' if all(n.startswith('gemini-cli-main/') or n == 'gemini-cli-main' for n in names if n) else ''
    for info in zf.infolist():
        rel = info.filename[len(prefix):] if prefix and info.filename.startswith(prefix) else info.filename
        rel = rel.strip('/')
        if not rel:
            continue
        # Skip optional integration/perf test snapshots that are unnecessary for runtime bundle and can hit MAX_PATH
        if rel.startswith(('integration-tests/', 'evals/', 'perf-tests/', 'memory-tests/')) or '/__snapshots__/' in rel:
            continue
        # Skip POSIX symlinks stored in zip external_attr
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            continue
        dest = (target_resolved / rel).resolve()
        dest.relative_to(target_resolved)
        if info.is_dir() or info.filename.endswith('/'):
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, 'wb') as out:
                shutil.copyfileobj(src, out)

if not (target_resolved / 'package.json').is_file():
    raise RuntimeError('Arsiv icinde gecerli Gemini CLI package.json bulunamadi.')
" $ZipPath $target
if ($LASTEXITCODE -ne 0) {
    throw 'Gemini CLI arsiv cikarma basarisiz oldu.'
}

$env:PATH = "$nodeRoot;$env:PATH"
$env:GIT_COMMIT = '615d6bc8c'
$env:HUSKY = '0'
$npmCache = Join-Path $root '_tmp\npm-cache'
New-Item -ItemType Directory -Force -Path $npmCache | Out-Null

Push-Location $target
try {
    Write-Host 'Gemini CLI bagimliliklari kuruluyor (proje Node 24.22.2)...'
    & $node $npmCli install --ignore-scripts --no-audit --fund=false --cache $npmCache
    if ($LASTEXITCODE -ne 0) {
        throw 'Gemini CLI npm install basarisiz oldu.'
    }

    # esbuild binary postinstall gerekiyorsa yalniz esbuild icin calistir
    & $node -e "import('esbuild').then(()=>process.exit(0)).catch(()=>process.exit(1))" 2>$null
    if ($LASTEXITCODE -ne 0) {
        & $node $npmCli rebuild esbuild --cache $npmCache
    }

    Write-Host 'Gemini CLI bundle derleniyor...'
    & $node $npmCli run bundle
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $bundleJs)) {
        throw 'Gemini CLI bundle derlemesi basarisiz oldu.'
    }
} finally {
    Pop-Location
}

$env:GEMINI_CLI_HOME = $stateDir
$actual = (& $node $bundleJs --version 2>&1 | Select-Object -Last 1).ToString().Trim()
if ($LASTEXITCODE -ne 0 -or -not $actual) {
    throw 'Gemini CLI calisma/surum kontrolu basarisiz.'
}
Write-Host ("Gemini CLI " + $actual + " proje icinde hazir (.tools\gemini-cli\bundle\gemini.js).")
