# DeepPanda Kontrol Merkezi (Qt) - proje içindeki Python ve .venv ile çalışır (Docker veya Standalone).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root '.venv\Scripts\python.exe'
. (Join-Path $root 'tools\project-env.ps1')
$fastReady = $false
if (Test-Path -LiteralPath $python -PathType Leaf) {
    & $python -I -c "import importlib.util, sys; sys.exit(not all(importlib.util.find_spec(name) for name in ('PySide6', 'httpx', 'mcp', 'jsonschema', 'fastapi', 'uvicorn', 'cryptography', 'qdrant_client')))"
    if ($LASTEXITCODE -eq 0) { $fastReady = $true }
}
if (-not $fastReady) {
    & (Join-Path $root 'setup-python.ps1')
    & $python -I -c "import importlib.util, sys; sys.exit(not all(importlib.util.find_spec(name) for name in ('PySide6', 'httpx', 'mcp', 'jsonschema', 'fastapi', 'uvicorn', 'cryptography', 'qdrant_client')))"
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Masaüstü ve Standalone API bağımlılıkları kuruluyor...'
        & $python -m pip install -r (Join-Path $root 'desktop\requirements.txt') -r (Join-Path $root 'backend\requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Bağımlılıklar kurulamadı; uygulama başlatılmadı.' }
    }
}
Set-Location $root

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

# 1. API durumu kontrolü (Docker veya Standalone)
$apiRunning = $false
try {
    $res = Invoke-RestMethod -Uri "http://127.0.0.1:8787/api/health" -TimeoutSec 1 -ErrorAction Stop
    if ($res.status -eq 'ok') { $apiRunning = $true }
} catch {
    $apiRunning = $false
}

$localApiProcess = $null
if (-not $apiRunning) {
    Write-Host "Docker servisi bulunamadı; yerel Standalone API arka planda başlatılıyor..."
    Import-EnvFileIfMissing (Join-Path $root '.env')
    Import-EnvFileIfMissing (Join-Path $root '.ai-next-cloud.env')

    $backendDir = Join-Path $root 'backend'
    $env:PYTHONPATH = "$backendDir;$root"
    $env:AI_DATA_DIR = Join-Path $root 'data'
    if (-not $env:WORKSPACE_BACKUP_DIR) {
        $backupBase = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { [IO.Path]::GetTempPath() }
        $env:WORKSPACE_BACKUP_DIR = Join-Path $backupBase 'DeepPanda-Backups\workspace-backups'
    }
    if (-not $env:WORKSPACE_ROOT) { $env:WORKSPACE_ROOT = $root }
    if (-not $env:DIAGNOSTICS_ROOT) { $env:DIAGNOSTICS_ROOT = $root }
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
        function Test-LocalTcpPort([int]$Port) {
            $client = New-Object System.Net.Sockets.TcpClient
            try {
                $iar = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
                if ($iar.AsyncWaitHandle.WaitOne(120, $false)) {
                    $client.EndConnect($iar)
                    return $true
                }
            } catch {}
            finally { $client.Close() }
            return $false
        }
        $ollamaUrl = 'http://127.0.0.1:11434'
        $ollamaUp = $false
        if (Test-LocalTcpPort 11435) {
            $ollamaUrl = 'http://127.0.0.1:11435'
            $ollamaUp = $true
        } elseif (Test-LocalTcpPort 11434) {
            $ollamaUp = $true
        }
        if (-not $ollamaUp) {
            foreach ($cand in @(
                (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
                (Join-Path $env:ProgramFiles 'Ollama\ollama.exe')
            )) {
                if ($cand -and (Test-Path -LiteralPath $cand -PathType Leaf)) {
                    $env:OLLAMA_HOST = '127.0.0.1:11434'
                    if ($env:OLLAMA_MODELS) {
                        $mRoot = [IO.Path]::GetPathRoot($env:OLLAMA_MODELS)
                        if ($mRoot -and -not (Test-Path -LiteralPath $mRoot)) {
                            $env:OLLAMA_MODELS = Join-Path $env:USERPROFILE '.ollama\models'
                        }
                    }
                    Start-Process -FilePath $cand -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
                    break
                }
            }
        }
        $env:OLLAMA_BASE_URL = $ollamaUrl
    }

    $localApiProcess = Start-Process -FilePath $python `
        -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8787" `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -PassThru

    for ($i = 0; $i -lt 24; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $check = Invoke-RestMethod -Uri "http://127.0.0.1:8787/api/health" -TimeoutSec 1 -ErrorAction Stop
            if ($check.status -eq 'ok') {
                $apiRunning = $true
                Write-Host "Yerel API ve Web Studio hazır (http://127.0.0.1:8787)."
                break
            }
        } catch {}
    }
    if (-not $apiRunning) {
        Write-Warning "Yerel API 12 saniye içinde yanıt vermedi; Qt doğrudan açılıyor."
    }
}

try {
    & $python -m desktop @args
} finally {
    if ($localApiProcess) {
        $apiPid = $localApiProcess.Id
        Get-CimInstance Win32_Process -Filter "ParentProcessId = $apiPid" -ErrorAction SilentlyContinue |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        if (-not $localApiProcess.HasExited) {
            Stop-Process -Id $apiPid -Force -ErrorAction SilentlyContinue
        }
    }
}
