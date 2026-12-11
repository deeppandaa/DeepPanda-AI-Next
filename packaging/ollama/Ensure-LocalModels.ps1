<#
.SYNOPSIS
    DeepPanda AI Next — Zero-Touch Automatic Ollama Runtime & Local Language Model Provisioner.

.DESCRIPTION
    Runs safely in the background (protected by a single-instance OS Named Mutex) on first launch:
    1. Checks whether local Ollama is listening on 127.0.0.1:11434 (or 11435).
    2. If Ollama is not installed on a clean Windows 10/11 PC, silently downloads and installs official
       per-user Ollama (https://ollama.com/download/OllamaSetup.exe /VERYSILENT) with zero UAC prompt,
       then starts headless `ollama.exe serve`.
    3. Checks `/api/tags`. If no generative LLM is installed yet:
       - Pulls `qwen2.5-coder:1.5b` first (~980 MB) so real generative chat unlocks within ~30-60s.
       - Then pulls `qwen2.5-coder:7b` on >=14 GB RAM systems (or `qwen2.5-coder:3b` on <14 GB RAM)
         and compiles the 3 DeepPanda Modelfile profiles (`qwen2.5-fast:7b`, `qwen2.5-rag-coder:7b`,
         `qwen2.5-tool-agent:7b`).
    4. Writes live JSON status to `%LOCALAPPDATA%\DeepPanda\ollama_bootstrap.json` so the Qt & Web UIs
       can display live progress and auto-refresh the model list on completion.
#>
[CmdletBinding()]
param(
    [string]$StatusFile = ''
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($StatusFile)) {
    $baseLocal = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { [IO.Path]::GetTempPath() }
    $dpDir = Join-Path $baseLocal 'DeepPanda'
    New-Item -ItemType Directory -Force -Path $dpDir | Out-Null
    $StatusFile = Join-Path $dpDir 'ollama_bootstrap.json'
}

function Write-BootstrapStatus([string]$State, [string]$Message, [string]$Model = '', [int]$Percent = 0) {
    try {
        $obj = [ordered]@{
            state       = $State
            message     = $Message
            model       = $Model
            percent     = $Percent
            updated_utc = [DateTime]::UtcNow.ToString('o')
        }
        $tmp = "$StatusFile.tmp"
        ($obj | ConvertTo-Json -Compress) | Set-Content -LiteralPath $tmp -Encoding UTF8 -NoNewline
        Move-Item -LiteralPath $tmp -Destination $StatusFile -Force
    } catch {}
}

$createdNew = $false
$mutex = New-Object System.Threading.Mutex($false, 'Local\DeepPandaOllamaModelBootstrapMutex')
$acquired = $false
try {
    try {
        $acquired = $mutex.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        $acquired = $true
    }
    if (-not $acquired) {
        # Another bootstrapper instance is already working
        exit 0
    }

    function Test-OllamaApi([string]$BaseUrl) {
        try {
            $null = Invoke-RestMethod -Uri "$BaseUrl/api/tags" -TimeoutSec 2 -ErrorAction Stop
            return $true
        } catch {
            return $false
        }
    }

    function Find-OllamaExe {
        $candidates = @(
            (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
            (Join-Path $env:ProgramFiles 'Ollama\ollama.exe')
        )
        $cmd = Get-Command ollama.exe -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) { $candidates = @($cmd.Source) + $candidates }
        foreach ($c in $candidates) {
            if ($c -and (Test-Path -LiteralPath $c -PathType Leaf)) { return $c }
        }
        return $null
    }

    $ollamaUrl = 'http://127.0.0.1:11434'
    if (Test-OllamaApi 'http://127.0.0.1:11435') {
        $ollamaUrl = 'http://127.0.0.1:11435'
    }

    if (-not (Test-OllamaApi $ollamaUrl)) {
        $ollamaExe = Find-OllamaExe
        if (-not $ollamaExe) {
            Write-BootstrapStatus 'installing_ollama' 'Yerel dil modeli motoru (Ollama) indiriliyor ve kuruluyor...' 'ollama' 10
            $installerPath = Join-Path ([IO.Path]::GetTempPath()) 'DeepPanda-OllamaSetup.exe'
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $wc = New-Object System.Net.WebClient
            try {
                $wc.DownloadFile('https://ollama.com/download/OllamaSetup.exe', $installerPath)
            } finally {
                $wc.Dispose()
            }
            if (-not (Test-Path -LiteralPath $installerPath -PathType Leaf) -or ((Get-Item $installerPath).Length -lt 5MB)) {
                throw 'Ollama kurulum paketi indirilemedi.'
            }
            Write-BootstrapStatus 'installing_ollama' 'Ollama sessiz modda kuruluyor...' 'ollama' 25
            $instProc = Start-Process -FilePath $installerPath -ArgumentList '/VERYSILENT /NORESTART /SUPPRESSMSGBOXES' -Wait -PassThru
            Remove-Item -LiteralPath $installerPath -Force -ErrorAction SilentlyContinue
            $ollamaExe = Find-OllamaExe
            if (-not $ollamaExe) {
                throw "Ollama kurulumu tamamlanamadi (kod $($instProc.ExitCode))."
            }
        }

        if (-not (Test-OllamaApi $ollamaUrl)) {
            Write-BootstrapStatus 'starting_ollama' 'Yerel Ollama dil servisi baslatiliyor...' 'ollama' 30
            if (-not $env:OLLAMA_MODELS) {
                $mCfgFile = Join-Path $(if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $env:USERPROFILE 'AppData\Local' }) 'DeepPanda\models_location.json'
                if (Test-Path -LiteralPath $mCfgFile -PathType Leaf) {
                    try {
                        $mCfg = Get-Content -LiteralPath $mCfgFile -Raw -Encoding UTF8 | ConvertFrom-Json
                        $candOllama = if ($mCfg.custom_ollama_models_dir) { [string]$mCfg.custom_ollama_models_dir } elseif ($mCfg.custom_models_dir) { Join-Path ([string]$mCfg.custom_models_dir) 'ollama' } else { '' }
                        if ($candOllama) {
                            $mRoot = [IO.Path]::GetPathRoot($candOllama)
                            if (-not $mRoot -or (Test-Path -LiteralPath $mRoot)) { $env:OLLAMA_MODELS = $candOllama }
                        }
                    } catch {}
                }
            }
            $env:OLLAMA_HOST = '127.0.0.1:11434'
            $env:OLLAMA_FLASH_ATTENTION = '1'
            $null = Start-Process -FilePath $ollamaExe -ArgumentList 'serve' -WindowStyle Hidden
            for ($w = 0; $w -lt 30; $w++) {
                Start-Sleep -Milliseconds 700
                if (Test-OllamaApi $ollamaUrl) { break }
            }
        }
    }

    if (-not (Test-OllamaApi $ollamaUrl)) {
        throw 'Ollama API (127.0.0.1:11434) baslatilamadi.'
    }

    $tagsResp = Invoke-RestMethod -Uri "$ollamaUrl/api/tags" -TimeoutSec 5 -ErrorAction Stop
    $existingModels = @()
    if ($tagsResp -and $tagsResp.models) {
        $existingModels = @($tagsResp.models | ForEach-Object { [string]$_.name })
    }
    $nonEmbed = @($existingModels | Where-Object { $_ -notmatch 'embed|nomic|bge|minilm' })

    if ($nonEmbed.Count -gt 0) {
        Write-BootstrapStatus 'ready' ("Yerel dil modelleri hazir (" + ($nonEmbed -join ', ') + ")") $nonEmbed[0] 100
        exit 0
    }

    # Determine hardware RAM tier for optimal primary coding model
    $totalRamGb = 16.0
    try {
        $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction Stop
        $totalRamGb = [Math]::Round($cs.TotalPhysicalMemory / 1GB, 1)
    } catch {}
    $primaryModel = if ($totalRamGb -ge 14.0) { 'qwen2.5-coder:7b' } else { 'qwen2.5-coder:3b' }
    $fastStarter  = 'qwen2.5-coder:1.5b'

    $ollamaExe = Find-OllamaExe
    if (-not $ollamaExe) { $ollamaExe = 'ollama' }

    # 1. Pull fast starter model (~980 MB) first so chat starts working within ~30-60 seconds!
    Write-BootstrapStatus 'pulling_starter' "Hizli baslangic dil modeli indiriliyor ($fastStarter)..." $fastStarter 45
    & $ollamaExe pull $fastStarter
    if ($LASTEXITCODE -eq 0) {
        Write-BootstrapStatus 'starter_ready' "Hizli dil modeli ($fastStarter) hazir! Ana model ($primaryModel) arka planda indiriliyor..." $fastStarter 70
    }

    # 2. Pull primary engineering model (7b or 3b)
    Write-BootstrapStatus 'pulling_primary' "Ana muhendislik dil modeli indiriliyor ($primaryModel)..." $primaryModel 75
    & $ollamaExe pull $primaryModel
    if ($LASTEXITCODE -ne 0) {
        if ($nonEmbed.Count -gt 0 -or ((Invoke-RestMethod -Uri "$ollamaUrl/api/tags" -TimeoutSec 5).models.Count -gt 0)) {
            Write-BootstrapStatus 'ready' "Hizli dil modeli ($fastStarter) aktif." $fastStarter 100
            exit 0
        }
        throw "$primaryModel indirilemedi."
    }

    # 3. Register DeepPanda's 3 optimized Modelfile profiles on top of $primaryModel (zero extra disk duplication)
    $profileScript = Join-Path $PSScriptRoot 'Register-OllamaProfiles.ps1'
    if (Test-Path -LiteralPath $profileScript -PathType Leaf) {
        Write-BootstrapStatus 'registering_profiles' 'DeepPanda uzman profilleri (fast / rag-coder / tool-agent) olusturuluyor...' $primaryModel 92
        try {
            $env:PATH = "$(Split-Path -Parent $ollamaExe);$env:PATH"
            & $profileScript -BaseModel $primaryModel -LocalHostOllama -SkipWarmup | Out-Null
        } catch {}
    }

    Write-BootstrapStatus 'ready' "Tum yerel dil modelleri hazir ($primaryModel + 3 uzman profil)." $primaryModel 100
}
catch {
    Write-BootstrapStatus 'error' ("Otomatik dil modeli kurulum hatasi: " + $_.Exception.Message) '' 0
    exit 1
}
finally {
    if ($acquired) {
        try { $mutex.ReleaseMutex() } catch {}
    }
    $mutex.Dispose()
}
