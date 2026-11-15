param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectPath,

    [Parameter(Mandatory = $true)]
    [string[]]$PythonArguments
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$projectsRoot = (Resolve-Path (Join-Path $root 'projects')).Path.TrimEnd('\') + '\'
$project = (Resolve-Path -LiteralPath $ProjectPath).Path
if (-not (Test-Path -LiteralPath $project -PathType Container)) {
    throw 'ProjectPath must be an existing project directory.'
}
if (-not $project.StartsWith($projectsRoot, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Only directories under the repository projects folder can be mounted.'
}
if ($project.Contains(',')) {
    throw 'Project paths containing commas are not supported by Docker mount syntax.'
}
for ($cursor = $project; $cursor -and $cursor.StartsWith($projectsRoot, [StringComparison]::OrdinalIgnoreCase); $cursor = Split-Path -Parent $cursor) {
    $item = Get-Item -LiteralPath $cursor
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw 'Project paths containing junctions or symbolic links are not allowed.'
    }
}
if ($PythonArguments.Count -eq 0) {
    throw 'Pass a Python script and arguments with -PythonArguments.'
}

$docker = Get-Command docker.exe -ErrorAction SilentlyContinue
if (-not $docker) { throw 'Docker CLI not found; no container was started.' }
& $docker.Source info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) { throw 'Docker Engine is unavailable; no container was started.' }

$image = 'deeppanda-ai-next-api:latest'
& $docker.Source image inspect --format '{{.Id}}' $image *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Required local image is missing: $image. The runner never pulls an image."
}

$mount = "type=bind,source=$project,target=/workspace,readonly"
$dockerArguments = @(
    'run', '--rm', '--pull=never',
    '--network', 'none',
    '--read-only',
    '--cap-drop', 'ALL',
    '--security-opt', 'no-new-privileges',
    '--pids-limit', '64',
    '--memory', '512m',
    '--cpus', '1',
    '--user', '65532:65532',
    '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=128m,uid=65532,gid=65532,mode=1777',
    '--mount', $mount,
    '--workdir', '/workspace',
    '--env', 'PYTHONDONTWRITEBYTECODE=1',
    '--entrypoint', 'python',
    $image
) + $PythonArguments

& $docker.Source @dockerArguments
exit $LASTEXITCODE
