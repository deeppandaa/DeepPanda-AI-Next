param([switch]$Quiet)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms

$installRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent (Split-Path -Parent $PSScriptRoot)))
$expectedRoot = [System.IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Programs\DeepPanda'))
if (-not [string]::Equals($installRoot, $expectedRoot, [StringComparison]::OrdinalIgnoreCase)) {
    if (-not $Quiet) {
        [System.Windows.Forms.MessageBox]::Show(
            'Beklenen DeepPanda kurulum dizini eslesmiyor; kaldirma islemi durduruldu.',
            'DeepPanda Kaldir',
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error
        ) | Out-Null
    }
    exit 2
}

if (-not $Quiet) {
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "DeepPanda uygulamasi ve kurulum klasorundeki yerel ayarlar/projeler kaldirilacak:`r`n$installRoot`r`n`r`nDocker named volume'larina dokunulmayacak. Devam edilsin mi?",
        'DeepPanda Kaldir',
        [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Warning,
        [System.Windows.Forms.MessageBoxDefaultButton]::Button2
    )
    if ($answer -ne [System.Windows.Forms.DialogResult]::Yes) { exit 0 }
}

# Stop all DeepPanda launchers and child Python/uvicorn processes referencing installRoot
$installPrefix = $installRoot.TrimEnd('\') + '\'
$procs = @(
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.ProcessId -ne $PID -and
            $_.Name -in @('python.exe', 'pythonw.exe', 'DeepPanda.exe', 'DeepPanda-Web.exe', 'DeepPanda-CLI.exe') -and (
                ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($installPrefix, [StringComparison]::OrdinalIgnoreCase)) -or
                ($_.CommandLine -and $_.CommandLine.IndexOf($installPrefix, [StringComparison]::OrdinalIgnoreCase) -ge 0)
            )
        }
)
foreach ($proc in $procs) {
    Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
    Wait-Process -Id $proc.ProcessId -Timeout 5 -ErrorAction SilentlyContinue
}

$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\DeepPanda'
if (Test-Path -LiteralPath $uninstallKey) {
    Remove-Item -LiteralPath $uninstallKey -Recurse -Force -ErrorAction SilentlyContinue
}
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if (Test-Path -LiteralPath $runKey) {
    Remove-ItemProperty -LiteralPath $runKey -Name 'DeepPanda' -ErrorAction SilentlyContinue
}
$startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\DeepPanda'
if (Test-Path -LiteralPath $startMenu) {
    Remove-Item -LiteralPath $startMenu -Recurse -Force -ErrorAction SilentlyContinue
}
$desktopFolder = [Environment]::GetFolderPath('Desktop')
if ($desktopFolder) {
    foreach ($lnk in @('DeepPanda.lnk', 'DeepPanda Web Studio.lnk')) {
        $lnkPath = Join-Path $desktopFolder $lnk
        if (Test-Path -LiteralPath $lnkPath -PathType Leaf) {
            Remove-Item -LiteralPath $lnkPath -Force -ErrorAction SilentlyContinue
        }
    }
}

if ($Quiet) {
    Set-Location $env:TEMP
    for ($attempt = 1; $attempt -le 6; $attempt++) {
        if (-not (Test-Path -LiteralPath $installRoot)) { break }
        Remove-Item -LiteralPath $installRoot -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $installRoot) { Start-Sleep -Seconds 1 }
    }
    Write-Output "DeepPanda kaldirildi: $installRoot"
    exit 0
}

$quotedRoot = $installRoot.Replace("'", "''")
$quotedPrefix = ($installRoot.TrimEnd('\') + '\').Replace("'", "''")
$cleanupScript = Join-Path $env:TEMP ('DeepPanda-uninstall-' + [Guid]::NewGuid().ToString('N') + '.ps1')
@"
Set-Location `$env:TEMP
for (`$i = 1; `$i -le 8; `$i++) {
    Start-Sleep -Seconds 1
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            `$_.Name -in @('python.exe', 'pythonw.exe', 'DeepPanda.exe', 'DeepPanda-Web.exe', 'DeepPanda-CLI.exe') -and (
                (`$_.ExecutablePath -and `$_.ExecutablePath.StartsWith('$quotedPrefix', [StringComparison]::OrdinalIgnoreCase)) -or
                (`$_.CommandLine -and `$_.CommandLine.IndexOf('$quotedPrefix', [StringComparison]::OrdinalIgnoreCase) -ge 0)
            )
        } |
        ForEach-Object { Stop-Process -Id `$_.ProcessId -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath '$quotedRoot') {
        Remove-Item -LiteralPath '$quotedRoot' -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (-not (Test-Path -LiteralPath '$quotedRoot')) { break }
}
Remove-Item -LiteralPath `$PSCommandPath -Force -ErrorAction SilentlyContinue
"@ | Set-Content -LiteralPath $cleanupScript -Encoding UTF8
$powershell = Join-Path ([Environment]::GetFolderPath('System')) 'WindowsPowerShell\v1.0\powershell.exe'
Start-Process -FilePath $powershell -ArgumentList @('-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$cleanupScript`"") -WindowStyle Hidden
[System.Windows.Forms.MessageBox]::Show(
    'DeepPanda kaldirma islemi baslatildi. Docker named volume ve verileri etkilenmedi.',
    'DeepPanda Kaldir',
    [System.Windows.Forms.MessageBoxButtons]::OK,
    [System.Windows.Forms.MessageBoxIcon]::Information
) | Out-Null
