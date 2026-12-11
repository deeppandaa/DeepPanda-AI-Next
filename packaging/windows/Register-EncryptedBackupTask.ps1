param(
    [ValidateSet('Register', 'Unregister', 'RunNow')]
    [string]$Action = 'Register',
    [string]$TaskName = 'DeepPanda-EncryptedBackup',
    [string]$DailyAt = '03:30',
    [int]$Keep = 14,
    [string]$SourceDir = '',
    [string]$OutputDir = ''
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $root '.venv\Scripts\python.exe'
$src = if ([string]::IsNullOrWhiteSpace($SourceDir)) { Join-Path $root 'data' } else { $SourceDir }
$dst = if ([string]::IsNullOrWhiteSpace($OutputDir)) { Join-Path $root 'backups' } else { $OutputDir }

if ($Action -eq 'Unregister') {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Zamanlanmis yedekleme gorevi kaldirildi: $TaskName"
    exit 0
}

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Python sanal ortami bulunamadi: $python"
}

if ($Action -eq 'RunNow') {
    $prevPyPath = $env:PYTHONPATH
    $env:PYTHONPATH = "$(Join-Path $root 'backend');$root"
    try {
        & $python -m tools.backup_ai_data backup --source $src --output-dir $dst --keep $Keep
        exit $LASTEXITCODE
    }
    finally {
        $env:PYTHONPATH = $prevPyPath
    }
}

$argLine = ('-m tools.backup_ai_data backup --source "{0}" --output-dir "{1}" --keep {2}' -f $src, $dst, $Keep)
$taskAction = New-ScheduledTaskAction -Execute $python -Argument $argLine -WorkingDirectory $root
$taskTrigger = New-ScheduledTaskTrigger -Daily -At $DailyAt
$taskSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $taskTrigger -Settings $taskSettings -Force | Out-Null
Write-Output "Gunluk sifreli yedekleme gorevi kaydedildi: $TaskName ($DailyAt, Keep=$Keep)"
