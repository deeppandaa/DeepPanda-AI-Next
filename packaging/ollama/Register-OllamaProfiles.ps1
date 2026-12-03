<#
.SYNOPSIS
    DeepPanda AI Next — 8 GB VRAM Optimize Ollama Modelfile Profillerini Derler ve Dogrular.

.DESCRIPTION
    Mevcut temel model (varsayilan: qwen2.5-coder:7b) uzerine agirlik kopyalamadan aninda 3 ozel profil olusturur:
      - qwen2.5-fast:7b       (num_ctx=4096, temperature=0.2, num_gpu=99, num_keep=512)
      - qwen2.5-rag-coder:7b  (num_ctx=8192, temperature=0.1, top_p=0.9, repeat_penalty=1.05)
      - qwen2.5-tool-agent:7b (num_ctx=8192, temperature=0.0, top_p=0.85, repeat_penalty=1.05)
    Ardindan sicak yukleme testi yapip ollama ps uzerinden GPU katman oranini raporlar.
#>
[CmdletBinding()]
param(
    [string]$BaseModel = 'qwen2.5-coder:7b',
    [string]$ContainerName = 'deeppanda-ai-next-ollama-1',
    [switch]$LocalHostOllama,
    [switch]$SkipWarmup
)

$ErrorActionPreference = 'Stop'
$scriptDir = $PSScriptRoot

$profiles = @(
    @{ Name = 'qwen2.5-fast:7b';       File = 'Modelfile.fast' },
    @{ Name = 'qwen2.5-rag-coder:7b';  File = 'Modelfile.rag-coder' },
    @{ Name = 'qwen2.5-tool-agent:7b'; File = 'Modelfile.tool-agent' }
)

foreach ($p in $profiles) {
    $srcPath = Join-Path $scriptDir $p.File
    if (-not (Test-Path -LiteralPath $srcPath -PathType Leaf)) {
        throw "Modelfile bulunamadi: $srcPath"
    }
    $content = (Get-Content -LiteralPath $srcPath -Raw -Encoding UTF8) -replace '(?m)^FROM\s+\S+', "FROM $BaseModel"

    if ($LocalHostOllama) {
        $tmpFile = Join-Path ([IO.Path]::GetTempPath()) ("dp-" + $p.File)
        try {
            Set-Content -LiteralPath $tmpFile -Value $content -Encoding UTF8 -NoNewline
            Write-Host "[Ollama Host] Derleniyor: $($p.Name) (FROM $BaseModel)..."
            & ollama create $p.Name -f $tmpFile
            if ($LASTEXITCODE -ne 0) { throw "ollama create basarisiz: $($p.Name)" }
        }
        finally {
            Remove-Item -LiteralPath $tmpFile -Force -ErrorAction SilentlyContinue
        }
    }
    else {
        $remoteTmp = "/tmp/dp-$($p.File)"
        $tmpLocal = Join-Path ([IO.Path]::GetTempPath()) ("dp-" + $p.File)
        try {
            [IO.File]::WriteAllText($tmpLocal, $content, (New-Object Text.UTF8Encoding($false)))
            & docker cp $tmpLocal "${ContainerName}:${remoteTmp}"
            if ($LASTEXITCODE -ne 0) { throw "docker cp basarisiz: $($p.File)" }
            Write-Host "[Docker:$ContainerName] Derleniyor: $($p.Name) (FROM $BaseModel)..."
            & docker exec $ContainerName ollama create $p.Name -f $remoteTmp
            if ($LASTEXITCODE -ne 0) { throw "docker exec ollama create basarisiz: $($p.Name)" }
            & docker exec $ContainerName rm -f $remoteTmp | Out-Null
        }
        finally {
            Remove-Item -LiteralPath $tmpLocal -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Host "`n=== KAYITLI MODELLER (ollama list) ==="
if ($LocalHostOllama) {
    & ollama list
}
else {
    & docker exec $ContainerName ollama list
}

if (-not $SkipWarmup) {
    Write-Host "`n=== GPU YUK VE HIZ DOGRULAMASI (qwen2.5-tool-agent:7b) ==="
    if ($LocalHostOllama) {
        $warmBody = @{ model = 'qwen2.5-tool-agent:7b'; prompt = 'Sadece HAZIR yaz.'; stream = $false } | ConvertTo-Json -Compress
        $warmResp = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:11434/api/generate' -ContentType 'application/json' -Body $warmBody -TimeoutSec 120
        Write-Host "Yanit: $($warmResp.response.Trim())"
        & ollama ps
    }
    else {
        $warmBody = @{ model = 'qwen2.5-tool-agent:7b'; prompt = 'Sadece HAZIR yaz.'; stream = $false } | ConvertTo-Json -Compress
        $warmResp = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:11435/api/generate' -ContentType 'application/json' -Body $warmBody -TimeoutSec 120
        Write-Host "Yanit: $($warmResp.response.Trim())"
        & docker exec $ContainerName ollama ps
    }
}
