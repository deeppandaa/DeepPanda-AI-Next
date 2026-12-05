<#
.SYNOPSIS
    DeepPanda AI Next — İzole Native Brain GPU Eğitim & Çıkarım Ortamı Kurucusu (.venv-native-brain).

.DESCRIPTION
    Ana kurulum paketini (17 MB .venv / runtimes) şişirmeden, sıfırdan BPE Tokenizer +
    Decoder-Only Transformer (DeepPandaBrainCore) eğitimi ve PyInstaller EXE üretimi için
    CUDA destekli izole .venv-native-brain ortamını hazırlar.
#>
[CmdletBinding()]
param(
    [string]$CudaIndexUrl = 'https://download.pytorch.org/whl/cu124'
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venvDir = Join-Path $root '.venv-native-brain'
$venvPy = Join-Path $venvDir 'Scripts\python.exe'

$basePyCandidates = @(
    "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
    (Join-Path $root 'runtimes\python-3.12.10\tools\python.exe'),
    'python.exe'
)
$basePy = $basePyCandidates | Where-Object {
    ($_ -eq 'python.exe' -and (Get-Command python.exe -ErrorAction SilentlyContinue)) -or (Test-Path -LiteralPath $_)
} | Select-Object -First 1

if (-not $basePy) {
    throw 'Python 3.12 yorumlayıcısı bulunamadı.'
}

if (-not (Test-Path -LiteralPath $venvPy -PathType Leaf)) {
    Write-Host "[1/3] .venv-native-brain sanal ortamı oluşturuluyor..." -ForegroundColor Cyan
    & $basePy -m venv $venvDir
}

Write-Host "[2/3] PyTorch (CUDA) kuruluyor..." -ForegroundColor Cyan
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install torch --index-url $CudaIndexUrl

Write-Host "[3/3] tokenizers, numpy, pyinstaller ve httpx kuruluyor..." -ForegroundColor Cyan
& $venvPy -m pip install numpy tokenizers pyinstaller httpx

& $venvPy -c "import torch, tokenizers, PyInstaller; print('Native Brain GPU Env Ready -> PyTorch:', torch.__version__, '| CUDA:', torch.cuda.is_available(), '| Device:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
