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

# 1. API durumu kontrolü (Docker veya Standalone — kurumsal port çakışmasına dayanıklı)
function Test-LocalPortBindable([int]$Port) {
    $listener = $null
    try {
        $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        if ($listener) {
            try { $listener.Stop() } catch {}
        }
    }
}

function Find-FreeLoopbackPort([int]$Preferred = 8787, [int]$Span = 40) {
    if (Test-LocalPortBindable $Preferred) { return $Preferred }
    for ($p = $Preferred + 3; $p -le ($Preferred + $Span); $p++) {
        if (Test-LocalPortBindable $p) { return $p }
    }
    return $Preferred
}

function Test-OllamaService([string]$Url) {
    try {
        $resp = Invoke-RestMethod -Uri ($Url.TrimEnd('/') + '/api/tags') -TimeoutSec 1 -ErrorAction Stop
        return ($null -ne $resp.models)
    } catch {
        return $false
    }
}

$apiPort = if ($env:DEEPPANDA_API_PORT -match '^\d+$') { [int]$env:DEEPPANDA_API_PORT } else { 8787 }
$apiBaseUrl = "http://127.0.0.1:$apiPort"
$apiRunning = $false
try {
    $res = Invoke-RestMethod -Uri "$apiBaseUrl/api/health" -TimeoutSec 1 -ErrorAction Stop
    if ($res.status -eq 'ok') { $apiRunning = $true }
} catch {
    $apiRunning = $false
}

$localApiProcess = $null
if (-not $apiRunning) {
    $chosenApiPort = Find-FreeLoopbackPort -Preferred $apiPort -Span 50
    if ($chosenApiPort -ne $apiPort) {
        Write-Warning "Port $apiPort başka bir uygulama tarafından kullanılıyor; DeepPanda API otomatik olarak boş porta geçiyor: $chosenApiPort"
    }
    $apiPort = $chosenApiPort
    $apiBaseUrl = "http://127.0.0.1:$apiPort"
    $env:DEEPPANDA_API_URL = $apiBaseUrl
    Write-Host "Docker servisi bulunamadı; yerel Standalone API arka planda başlatılıyor ($apiBaseUrl)..."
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

    # Auto-discover populated Ollama / models folder across saved history & mounted drives (e.g. F: / C:)
    $candOllamaDirs = @()
    if ($env:OLLAMA_MODELS) { $candOllamaDirs += $env:OLLAMA_MODELS }
    try {
        $regOl = (Get-ItemProperty 'HKCU:\Environment' -ErrorAction SilentlyContinue).OLLAMA_MODELS
        if ($regOl) { $candOllamaDirs += [string]$regOl }
    } catch {}
    foreach ($drv in @('D','E','F','G','H','I','J','K','L','M','N','O','P','Q','R','S','T','U','V','W','X','Y','Z','C')) {
        if (Test-Path -LiteralPath "${drv}:\") {
            $candOllamaDirs += @(
                "${drv}:\DeepPanda Agentic Al\models\ollama",
                "${drv}:\DeepPanda Agentic AI\models\ollama",
                "${drv}:\DeepPanda\models\ollama",
                "${drv}:\DeepPanda-Models\ollama",
                "${drv}:\models\ollama",
                "${drv}:\ollama\models"
            )
        }
    }
    $candOllamaDirs += @(
        (Join-Path $root 'models\ollama'),
        (Join-Path $env:USERPROFILE '.ollama\models')
    )
    $discoveredOllama = $null
    foreach ($olCand in $candOllamaDirs) {
        if (-not $olCand) { continue }
        $olRoot = [IO.Path]::GetPathRoot($olCand)
        if ($olRoot -and -not (Test-Path -LiteralPath $olRoot)) { continue }
        $mfDir = Join-Path $olCand 'manifests'
        $blDir = Join-Path $olCand 'blobs'
        if ((Test-Path -LiteralPath $mfDir -PathType Container) -and (Test-Path -LiteralPath $blDir -PathType Container)) {
            $hasManifest = Get-ChildItem -LiteralPath $mfDir -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1
            $hasBlob = Get-ChildItem -LiteralPath $blDir -File -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($hasManifest -and $hasBlob) { $discoveredOllama = $olCand; break }
        }
    }
    if ($discoveredOllama) {
        $env:OLLAMA_MODELS = $discoveredOllama
        $parentMdl = Split-Path -Parent $discoveredOllama
        if ($parentMdl -and (Split-Path -Leaf $discoveredOllama) -ieq 'ollama' -and (Test-Path -LiteralPath $parentMdl)) {
            $env:DEEPPANDA_MODELS_DIR = $parentMdl
        }
        try {
            $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 -ErrorAction SilentlyContinue
            if ($tags -and ($null -eq $tags.models -or @($tags.models).Count -eq 0)) {
                $olExe = @(
                    (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
                    (Join-Path $env:ProgramFiles 'Ollama\ollama.exe')
                ) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
                if ($olExe) {
                    Get-Process 'ollama app' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
                    Get-Process 'ollama' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
                    Start-Sleep -Milliseconds 500
                    Start-Process -FilePath $olExe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
                    for ($w = 0; $w -lt 10; $w++) {
                        Start-Sleep -Milliseconds 400
                        try {
                            $t2 = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 1 -ErrorAction SilentlyContinue
                            if ($t2 -and @($t2.models).Count -gt 0) { break }
                        } catch {}
                    }
                }
            }
        } catch {}
    }

    if (-not $env:OLLAMA_BASE_URL -or $env:OLLAMA_BASE_URL -match 'http://ollama:') {
        $ollamaUrl = 'http://127.0.0.1:11434'
        $ollamaUp = $false
        if (Test-OllamaService 'http://127.0.0.1:11435') {
            $ollamaUrl = 'http://127.0.0.1:11435'
            $ollamaUp = $true
        } elseif (Test-OllamaService 'http://127.0.0.1:11434') {
            $ollamaUp = $true
        }
        if (-not $ollamaUp) {
            $ollamaPort = if (Test-LocalPortBindable 11434) { 11434 } else { Find-FreeLoopbackPort -Preferred 11435 -Span 20 }
            $ollamaUrl = "http://127.0.0.1:$ollamaPort"
            foreach ($cand in @(
                (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
                (Join-Path $env:ProgramFiles 'Ollama\ollama.exe')
            )) {
                if ($cand -and (Test-Path -LiteralPath $cand -PathType Leaf)) {
                    $env:OLLAMA_HOST = "127.0.0.1:$ollamaPort"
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
        -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port $apiPort" `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -PassThru

    for ($i = 0; $i -lt 24; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $check = Invoke-RestMethod -Uri "$apiBaseUrl/api/health" -TimeoutSec 1 -ErrorAction Stop
            if ($check.status -eq 'ok') {
                $apiRunning = $true
                Write-Host "Yerel API ve Web Studio hazır ($apiBaseUrl)."
                break
            }
        } catch {}
    }
    if (-not $apiRunning) {
        Write-Warning "Yerel API 12 saniye içinde yanıt vermedi ($apiBaseUrl); Qt doğrudan açılıyor."
    }
} else {
    $env:DEEPPANDA_API_URL = $apiBaseUrl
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
