param([Parameter(Mandatory = $true)][string]$PackageRoot, [switch]$Quiet)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.Windows.Forms

function Show-Error([string]$Message) {
    [System.Windows.Forms.MessageBox]::Show(
        $Message, 'DeepPanda Kurulumu',
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error
    ) | Out-Null
}

$installMutex = New-Object System.Threading.Mutex($false, 'Local\DeepPandaInstallMutex')
$mutexAcquired = $false
try {
    try {
        $mutexAcquired = $installMutex.WaitOne([TimeSpan]::FromMinutes(10))
    }
    catch [System.Threading.AbandonedMutexException] {
        $mutexAcquired = $true
    }
    $packageRoot = [System.IO.Path]::GetFullPath($PackageRoot)
    $archive = Join-Path $packageRoot 'DeepPandaPayload.zip'
    $hashFile = Join-Path $packageRoot 'DeepPandaPayload.sha256'
    if (-not (Test-Path -LiteralPath $archive -PathType Leaf) -or
        -not (Test-Path -LiteralPath $hashFile -PathType Leaf)) {
        throw 'Kurulum paketi eksik veya gecersiz.'
    }
    $expectedHash = (Get-Content -LiteralPath $hashFile -Raw).Trim().ToLowerInvariant()
    if ($expectedHash -notmatch '^[a-f0-9]{64}$') { throw 'Paket SHA-256 manifesti gecersiz.' }
    $actualHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedHash) { throw 'Kurulum arsivinin SHA-256 degeri eslesmiyor.' }

    $localPrograms = Join-Path $env:LOCALAPPDATA 'Programs'
    $installRoot = [System.IO.Path]::GetFullPath((Join-Path $localPrograms 'DeepPanda'))
    $expectedRoot = [System.IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Programs\DeepPanda'))
    if (-not [string]::Equals($installRoot, $expectedRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Kurulum hedefi guvenli beklenen dizinle eslesmiyor.'
    }
    $marker = Join-Path $installRoot 'DeepPanda.install.json'
    $progressMarker = Join-Path $installRoot '.DeepPanda.installing'
    if (Test-Path -LiteralPath $installRoot) {
        $rootItem = Get-Item -LiteralPath $installRoot -Force
        if (($rootItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Guvenlik nedeniyle sembolik baglanti / junction kurulum hedefi reddedildi: $installRoot"
        }
    }

    $isUpgrade = Test-Path -LiteralPath $marker -PathType Leaf
    $previousPayloadHash = $null
    if ($isUpgrade) {
        try {
            $oldManifest = Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json
            if ($oldManifest -and $oldManifest.payload_sha256) {
                $previousPayloadHash = [string]$oldManifest.payload_sha256
                if ([string]::Equals($previousPayloadHash, $actualHash, [StringComparison]::OrdinalIgnoreCase) -and
                    (Test-Path -LiteralPath (Join-Path $installRoot 'dist\DeepPanda.exe') -PathType Leaf)) {
                    # Already installed by a concurrent bootstrap click while waiting on the mutex
                    exit 0
                }
            }
        }
        catch {
            $previousPayloadHash = $null
        }
    }

    # Stop any running DeepPanda executables/interpreters (including child venv python/uvicorn processes) inside installRoot
    if (Test-Path -LiteralPath $installRoot -PathType Container) {
        $installPrefix = $installRoot.TrimEnd('\') + '\'
        $procsToStop = @(
            Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
                Where-Object {
                    $_.ProcessId -ne $PID -and
                    $_.Name -in @('DeepPanda.exe', 'DeepPanda-Web.exe', 'DeepPanda-CLI.exe', 'python.exe', 'pythonw.exe') -and (
                        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($installPrefix, [StringComparison]::OrdinalIgnoreCase)) -or
                        ($_.CommandLine -and $_.CommandLine.IndexOf($installPrefix, [StringComparison]::OrdinalIgnoreCase) -ge 0)
                    )
                }
        )
        foreach ($proc in $procsToStop) {
            Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
            Wait-Process -Id $proc.ProcessId -Timeout 5 -ErrorAction SilentlyContinue
        }
        if ($procsToStop.Count -gt 0) {
            Start-Sleep -Milliseconds 500
        }
    }

    $archiveHandle = [System.IO.Compression.ZipFile]::OpenRead($archive)
    try {
        $required = [long](($archiveHandle.Entries | Measure-Object -Property Length -Sum).Sum)
    }
    finally {
        $archiveHandle.Dispose()
    }
    $root = [System.IO.Path]::GetPathRoot($installRoot).Substring(0, 1)
    $drive = Get-PSDrive -Name $root -ErrorAction Stop
    $hasExistingRuntime = Test-Path -LiteralPath (Join-Path $installRoot 'runtimes') -PathType Container
    $minimumFree = if ($hasExistingRuntime) { 256MB } else { $required + 512MB }
    if ($drive.Free -lt $minimumFree) {
        throw ('Kurulum icin en az {0:N1} GiB bos alan gerekli; mevcut: {1:N1} GiB.' -f
            ($minimumFree / 1GB), ($drive.Free / 1GB))
    }

    New-Item -ItemType Directory -Force -Path $installRoot | Out-Null
    Set-Content -LiteralPath $progressMarker -Value $actualHash -Encoding ASCII
    # Clear previous code modules so stale .py files from older versions never shadow sourceless .pyc updates
    foreach ($codeSub in @('backend\app', 'desktop', 'cli', 'tools')) {
        $oldCodeDir = Join-Path $installRoot $codeSub
        if (Test-Path -LiteralPath $oldCodeDir -PathType Container) {
            Remove-Item -LiteralPath $oldCodeDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Output "Kurulum dosyalari cikariliyor: $installRoot"
    $zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
    try {
        $baseFull = [System.IO.Path]::GetFullPath($installRoot)
        if (-not $baseFull.EndsWith([System.IO.Path]::DirectorySeparatorChar)) {
            $baseFull += [System.IO.Path]::DirectorySeparatorChar
        }
        foreach ($entry in $zip.Entries) {
            $destPath = [System.IO.Path]::GetFullPath((Join-Path $installRoot $entry.FullName))
            if (-not $destPath.StartsWith($baseFull, [StringComparison]::OrdinalIgnoreCase)) {
                throw "Arsiv yolu kurulum dizini disina cikiyor: $($entry.FullName)"
            }
            if ([string]::IsNullOrEmpty($entry.Name)) {
                New-Item -ItemType Directory -Force -Path $destPath | Out-Null
            }
            else {
                $parentDir = Split-Path -Parent $destPath
                if ($parentDir -and -not (Test-Path -LiteralPath $parentDir)) {
                    New-Item -ItemType Directory -Force -Path $parentDir | Out-Null
                }
                for ($attempt = 1; $attempt -le 3; $attempt++) {
                    try {
                        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destPath, $true)
                        break
                    }
                    catch {
                        if ($attempt -eq 3) { throw }
                        Start-Sleep -Milliseconds (300 * $attempt)
                    }
                }
            }
        }
    }
    finally {
        $zip.Dispose()
    }
    foreach ($requiredPath in @(
        'backend\app', 'docker-compose.yml',
        'run-desktop.ps1', 'install-desktop.ps1', 'dist\DeepPanda.exe'
    )) {
        if (-not (Test-Path -LiteralPath (Join-Path $installRoot $requiredPath))) {
            throw "Paket dosyasi eksik: $requiredPath"
        }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $installRoot 'desktop\app.py')) -and
        -not (Test-Path -LiteralPath (Join-Path $installRoot 'desktop\app.pyc'))) {
        throw 'Paket dosyasi eksik: desktop\app.py(.pyc)'
    }

    & (Join-Path $installRoot 'install-desktop.ps1')
    if ($LASTEXITCODE -ne 0) { throw "Python/Qt ortami hazirlanamadi (cikis kodu $LASTEXITCODE)." }

    $freeLlmSetup = Join-Path $installRoot 'setup_freellmapi.ps1'
    if (Test-Path -LiteralPath $freeLlmSetup -PathType Leaf) {
        & $freeLlmSetup | Out-Null
    }

    $venvPython = Join-Path $installRoot '.venv\Scripts\python.exe'
    $graphBuilderPy = Join-Path $installRoot 'tools\build_local_graph.py'
    $graphBuilderPyc = Join-Path $installRoot 'tools\build_local_graph.pyc'
    if ((Test-Path -LiteralPath $venvPython -PathType Leaf) -and
        ((Test-Path -LiteralPath $graphBuilderPy -PathType Leaf) -or (Test-Path -LiteralPath $graphBuilderPyc -PathType Leaf))) {
        $prevPyPath = $env:PYTHONPATH
        $env:PYTHONPATH = "$(Join-Path $installRoot 'backend');$installRoot"
        try {
            & $venvPython -m tools.build_local_graph --root $installRoot | Out-Null
        }
        finally {
            $env:PYTHONPATH = $prevPyPath
        }
    }

    $appVersion = '2.1.8'
    $manifest = [ordered]@{
        product = 'DeepPanda'
        version = $appVersion
        install_mode = if ($isUpgrade) { 'upgrade' } else { 'fresh_install' }
        installed_utc = [DateTime]::UtcNow.ToString('o')
        payload_sha256 = $actualHash
        previous_payload_sha256 = $previousPayloadHash
    }
    $manifest | ConvertTo-Json | Set-Content -LiteralPath $marker -Encoding UTF8

    $startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\DeepPanda'
    New-Item -ItemType Directory -Force -Path $startMenu | Out-Null
    $desktopFolder = [Environment]::GetFolderPath('Desktop')
    $shell = New-Object -ComObject WScript.Shell
    $desktopTargets = @((Join-Path $startMenu 'DeepPanda.lnk'))
    if ($desktopFolder -and (Test-Path -LiteralPath $desktopFolder -PathType Container)) {
        $desktopTargets += (Join-Path $desktopFolder 'DeepPanda.lnk')
    }
    foreach ($appLnk in $desktopTargets) {
        $shortcut = $shell.CreateShortcut($appLnk)
        $shortcut.TargetPath = Join-Path $installRoot 'dist\DeepPanda.exe'
        $shortcut.WorkingDirectory = $installRoot
        $shortcut.Description = 'DeepPanda Qt Kontrol Merkezi'
        $shortcut.Save()
    }

    $webLauncherExe = Join-Path $installRoot 'dist\DeepPanda-Web.exe'
    if (Test-Path -LiteralPath $webLauncherExe -PathType Leaf) {
        $webTargets = @(
            (Join-Path $startMenu 'DeepPanda Web Studio.lnk'),
            (Join-Path $installRoot 'dist\DeepPanda Web Studio.lnk')
        )
        if ($desktopFolder -and (Test-Path -LiteralPath $desktopFolder -PathType Container)) {
            $webTargets += (Join-Path $desktopFolder 'DeepPanda Web Studio.lnk')
        }
        foreach ($lnkDest in $webTargets) {
            $webShortcut = $shell.CreateShortcut($lnkDest)
            $webShortcut.TargetPath = $webLauncherExe
            $webShortcut.WorkingDirectory = $installRoot
            $webShortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
            $webShortcut.Description = 'DeepPanda Web Studio (Tarayici Baslatici)'
            $webShortcut.Save()
        }
    }

    $urlContent = "[InternetShortcut]`r`nURL=http://127.0.0.1:8787/`r`nIconIndex=13`r`nIconFile=$env:SystemRoot\System32\shell32.dll`r`n"
    foreach ($urlDest in @(
        (Join-Path $startMenu 'DeepPanda Web Studio (Tarayici).url'),
        (Join-Path $installRoot 'dist\DeepPanda Web Studio (Tarayici).url')
    )) {
        Set-Content -LiteralPath $urlDest -Value $urlContent -Encoding ASCII
    }

    $uninstaller = Join-Path $installRoot 'packaging\windows\Uninstall-DeepPanda.ps1'
    $uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\DeepPanda'
    New-Item -Path $uninstallKey -Force | Out-Null
    $properties = @{
        DisplayName = 'DeepPanda'
        DisplayVersion = $appVersion
        Publisher = 'DeepPanda'
        InstallLocation = $installRoot
        DisplayIcon = (Join-Path $installRoot 'dist\DeepPanda.exe')
        UninstallString = ('powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $uninstaller)
        NoModify = 1
        NoRepair = 1
        EstimatedSize = [int][Math]::Min([Math]::Ceiling($required / 1KB), [int]::MaxValue)
    }
    foreach ($entry in $properties.GetEnumerator()) {
        $propertyType = 'String'
        if ($entry.Value -is [int]) { $propertyType = 'DWord' }
        New-ItemProperty -Path $uninstallKey -Name $entry.Key -Value $entry.Value -PropertyType (
            $propertyType
        ) -Force | Out-Null
    }
    Remove-Item -LiteralPath $progressMarker -Force

    # Enable automatic Windows logon background service (127.0.0.1:8787) and start/open portal on install/upgrade
    if (-not $env:PYTEST_CURRENT_TEST -and $env:DEEPPANDA_NO_POSTLAUNCH -ne '1') {
        $startupMgr = Join-Path $installRoot 'packaging\windows\Manage-SigningAndStartup.ps1'
        if (Test-Path -LiteralPath $startupMgr -PathType Leaf) {
            try {
                & $startupMgr -Action EnableStartup -StartupTarget ServicesOnly -RootPath $installRoot | Out-Null
            } catch {}
        }
        $runWebScript = Join-Path $installRoot 'run-web.ps1'
        if (Test-Path -LiteralPath $runWebScript -PathType Leaf) {
            $rwArgs = if ($Quiet) {
                "-NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runWebScript`" -NoBrowser"
            } else {
                "-NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runWebScript`""
            }
            try {
                Start-Process -FilePath 'powershell.exe' -ArgumentList $rwArgs -WorkingDirectory $installRoot -WindowStyle Hidden | Out-Null
            } catch {}
        }
    }

    $verb = if ($isUpgrade) { "guncellendi (v$appVersion)" } else { "kuruldu (v$appVersion)" }
    $message = "DeepPanda $verb.`r`n`r`nBaslat menusu: DeepPanda`r`nKurulum konumu: $installRoot`r`n`r`nIlk acilista Dil Modeli Secim Sihirbazi ile istediginiz modelleri tek tikla kurabilirsiniz."
    if ($Quiet) {
        Write-Output $message
    }
    else {
        [System.Windows.Forms.MessageBox]::Show(
            $message,
            'DeepPanda Kurulumu',
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Information
        ) | Out-Null
    }
}
catch {
    $message = "Kurulum tamamlanamadi. Hata: " + $_.Exception.Message + "`r`n`r`nKismi dosyalar, duzeltmeden sonra kurulumu tekrar denemek icin birakilmis olabilir."
    if ($Quiet) { Write-Error $message } else { Show-Error $message }
    exit 1
}
finally {
    if ($mutexAcquired) {
        try { $installMutex.ReleaseMutex() } catch {}
    }
    $installMutex.Dispose()
}
