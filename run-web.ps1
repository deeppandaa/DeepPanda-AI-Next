param(
    [switch]$CheckOnly,
    [switch]$NoBrowser
)

# DeepPanda Web Studio Akilli Baslatici
# Docker Web (http://127.0.0.1:8788/) veya Standalone FastAPI Web (http://127.0.0.1:8787/)
# servisini otomatik algilar; kapaliysa ayaga kaldirip varsayilan tarayicida acar.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root '.venv\Scripts\python.exe'

function Test-WebEndpoint([string]$Url) {
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($resp.StatusCode -lt 200 -or $resp.StatusCode -ge 400) { return $false }
        $body = [string]$resp.Content
        return ($body -match 'DeepPanda' -or $body -match '"status"\s*:\s*"ok"')
    }
    catch {
        return $false
    }
}

function Test-WebLocalPortBindable([int]$Port) {
    $listener = $null
    try {
        $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
        $listener.Start()
        return $true
    }
    catch {
        return $false
    }
    finally {
        if ($listener) {
            try { $listener.Stop() } catch {}
        }
    }
}

function Find-FreeWebPort([int]$Preferred = 8787, [int]$Span = 50) {
    if (Test-WebLocalPortBindable $Preferred) { return $Preferred }
    for ($p = $Preferred + 3; $p -le ($Preferred + $Span); $p++) {
        if (Test-WebLocalPortBindable $p) { return $p }
    }
    return $Preferred
}

function Import-EnvFileIfMissing([string]$EnvPath) {
    if (-not (Test-Path -LiteralPath $EnvPath -PathType Leaf)) { return }
    foreach ($line in Get-Content -LiteralPath $EnvPath -Encoding UTF8) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith('#')) { continue }
        $idx = $trimmed.IndexOf('=')
        if ($idx -lt 1) { continue }
        $key = $trimmed.Substring(0, $idx).Trim()
        $val = $trimmed.Substring($idx + 1).Trim().Trim('"').Trim("'")
        if ($key -and -not [Environment]::GetEnvironmentVariable($key, 'Process') -and $val) {
            [Environment]::SetEnvironmentVariable($key, $val, 'Process')
        }
    }
}

$targetUrl = $null
if (Test-WebEndpoint 'http://127.0.0.1:8788/') {
    $targetUrl = 'http://127.0.0.1:8788/'
}
elseif (Test-WebEndpoint 'http://127.0.0.1:8787/') {
    $targetUrl = 'http://127.0.0.1:8787/'
}

if (-not $targetUrl -and -not $CheckOnly) {
    $dockerAvailable = $false
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if (Get-Command docker.exe -ErrorAction SilentlyContinue) {
            & docker.exe info --format '{{.ServerVersion}}' 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) { $dockerAvailable = $true }
        }

        if ($dockerAvailable -and (Test-Path -LiteralPath (Join-Path $root 'docker-compose.yml') -PathType Leaf)) {
            Push-Location $root
            try {
                & docker.exe compose --profile web up -d api web 2>&1 | Out-Null
            }
            finally {
                Pop-Location
            }
            for ($i = 0; $i -lt 25; $i++) {
                Start-Sleep -Milliseconds 600
                if (Test-WebEndpoint 'http://127.0.0.1:8788/') {
                    $targetUrl = 'http://127.0.0.1:8788/'
                    break
                }
            }
        }
    }
    finally {
        $ErrorActionPreference = $prevEap
    }

    if (-not $targetUrl) {
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
            & (Join-Path $root 'setup-python.ps1')
        }
        & $python -c "import uvicorn, fastapi" *> $null
        if ($LASTEXITCODE -ne 0) {
            & $python -m pip install --only-binary :all: -r (Join-Path $root 'backend\requirements.txt')
            if ($LASTEXITCODE -ne 0) {
                throw 'Backend bagimliliklari (.venv) kurulamadi; run-web baslatilamadi.'
            }
        }
        . (Join-Path $root 'tools\project-env.ps1')
        Import-EnvFileIfMissing (Join-Path $root '.env')
        Import-EnvFileIfMissing (Join-Path $root '.ai-next-cloud.env')

        $backendDir = Join-Path $root 'backend'
        $env:PYTHONPATH = "$backendDir;$root"
        $env:AI_DATA_DIR = Join-Path $root 'data'
        if (-not $env:WORKSPACE_BACKUP_DIR) {
            $backupBase = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { [IO.Path]::GetTempPath() }
            $env:WORKSPACE_BACKUP_DIR = Join-Path $backupBase 'DeepPanda-Backups\workspace-backups'
        }
        $env:WORKSPACE_ROOT = $root
        $env:DIAGNOSTICS_ROOT = $root
        if (-not $env:GRAPHIFY_GRAPH) { $env:GRAPHIFY_GRAPH = Join-Path $root 'graphify-out\graph.json' }
        if (-not $env:MCP_SERVERS_CONFIG) { $env:MCP_SERVERS_CONFIG = Join-Path $root 'mcp-servers.json' }
        if (-not $env:MODEL_ROUTING_PREFERENCES) { $env:MODEL_ROUTING_PREFERENCES = Join-Path $root 'model-area-priorities.json' }
        $modelsCfgPath = Join-Path $(if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $env:USERPROFILE 'AppData\Local' }) 'DeepPanda\models_location.json'
        if (Test-Path -LiteralPath $modelsCfgPath -PathType Leaf) {
            try {
                $modelsCfg = Get-Content -LiteralPath $modelsCfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
                if (-not $env:DEEPPANDA_MODELS_DIR -and $modelsCfg.custom_models_dir) {
                    $mCfgRoot = [IO.Path]::GetPathRoot([string]$modelsCfg.custom_models_dir)
                    if (-not $mCfgRoot -or (Test-Path -LiteralPath $mCfgRoot)) { $env:DEEPPANDA_MODELS_DIR = [string]$modelsCfg.custom_models_dir }
                }
                if (-not $env:OLLAMA_MODELS -and $modelsCfg.custom_ollama_models_dir) {
                    $oCfgRoot = [IO.Path]::GetPathRoot([string]$modelsCfg.custom_ollama_models_dir)
                    if (-not $oCfgRoot -or (Test-Path -LiteralPath $oCfgRoot)) { $env:OLLAMA_MODELS = [string]$modelsCfg.custom_ollama_models_dir }
                }
            } catch {}
        }
        if (-not $env:DEEPPANDA_MODELS_DIR) { $env:DEEPPANDA_MODELS_DIR = Join-Path $root 'models' }
        if (-not $env:DEEPPANDA_RUNTIMES_DIR) { $env:DEEPPANDA_RUNTIMES_DIR = Join-Path $root 'runtimes' }
        if (-not $env:QDRANT_URL) { $env:QDRANT_URL = 'http://127.0.0.1:6333' }
        if (-not $env:FREELLMAPI_BASE_URL) { $env:FREELLMAPI_BASE_URL = 'http://127.0.0.1:3001/v1' }
        $env:DEEPPANDA_SERVE_FRONTEND = '1'
        if (-not $env:OLLAMA_BASE_URL -or $env:OLLAMA_BASE_URL -match 'http://ollama:') {
            $env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
        }

        $webApiPort = if ($env:DEEPPANDA_API_PORT -match '^\d+$') { [int]$env:DEEPPANDA_API_PORT } else { 8787 }
        $chosenWebPort = Find-FreeWebPort -Preferred $webApiPort -Span 50
        if ($chosenWebPort -ne $webApiPort) {
            Write-Warning "Port $webApiPort mesgul; Web Studio bos porta aliniyor: $chosenWebPort"
        }

        Start-Process -FilePath $python `
            -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port $chosenWebPort" `
            -WorkingDirectory $root `
            -WindowStyle Hidden | Out-Null

        for ($j = 0; $j -lt 30; $j++) {
            Start-Sleep -Milliseconds 500
            if (Test-WebEndpoint "http://127.0.0.1:$chosenWebPort/") {
                $targetUrl = "http://127.0.0.1:$chosenWebPort/"
                break
            }
        }
    }
}

if (-not $targetUrl) {
    throw 'DeepPanda Web Studio sunucusuna ulasilamadi (8788 / 8787).'
}

Write-Output "DeepPanda Web Studio hazir: $targetUrl"
if (-not $CheckOnly -and -not $NoBrowser) {
    Start-Process $targetUrl | Out-Null
}
