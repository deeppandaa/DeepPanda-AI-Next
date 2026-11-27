param([string]$OutputPath)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$source = Join-Path $root 'tools\DeepPandaCliLauncher.cs'
$output = if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    Join-Path $root 'DeepPanda-CLI.exe'
}
elseif ([System.IO.Path]::IsPathRooted($OutputPath)) {
    $OutputPath
}
else {
    Join-Path $root $OutputPath
}

$compilerCandidates = @(
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'),
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
)
$compiler = $compilerCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $compiler) { throw 'Windows .NET Framework C# compiler was not found; no executable was built.' }
if (-not (Test-Path -LiteralPath $source)) { throw "CLI launcher source is missing: $source" }
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $output) | Out-Null
& $compiler /nologo /target:exe /optimize+ "/out:$output" $source
if ($LASTEXITCODE -ne 0) { throw "CLI launcher compilation failed with exit code $LASTEXITCODE." }
Write-Output "Built CLI launcher: $output"
