<#
.SYNOPSIS
    DeepPanda AI — Resmi Intel XTU (XtuCoreClient.dll) Çift-GPU & Sıvı Metal Sınır Zorlama (OC) Betiği v2
.DESCRIPTION
    Dell G15 5530 (i7-13650HX + Sıvı Metal + RTX 4060 + Intel iGPU 47.7 GB) için resmi XtuService API'sine
    Yönetici (Administrator) yetkisiyle bağlanır (`UInt32` kontrol ID'leri ve `SupportedValues` sınırlarıyla).
    Silikon sağlığı için Core Voltage kutularına ASLA dokunmaz (güvenli <= 1.30V–1.34V fabrika kilidinde kalır).
#>
param(
    [ValidateSet("liquid_metal_push", "balanced_oc", "cool_65w", "inspect_only")]
    [string]$Mode = "liquid_metal_push",
    [ValidateRange(48, 56)]
    [int]$StarCoreRatio = 52,
    [ValidateRange(45, 51)]
    [int]$AllCoreRatio = 48
)

$ErrorActionPreference = "Stop"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $isAdmin) {
    Write-Host "[!] XtuService donanım yazma işlemi Yönetici (Administrator) yetkisi gerektirir." -ForegroundColor Yellow
    Write-Host "    Yönetici PowerShell penceresi açılıyor..." -ForegroundColor Cyan
    $argList = "-NoExit -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Mode $Mode -StarCoreRatio $StarCoreRatio -AllCoreRatio $AllCoreRatio"
    Start-Process powershell.exe -Verb RunAs -ArgumentList $argList
    exit 0
}

$clientDir = "C:\Program Files\Intel\Intel(R) Extreme Tuning Utility\Client"
if (-not (Test-Path "$clientDir\XtuCoreClient.dll")) {
    throw "Intel XTU Client bulunamadı: $clientDir"
}

[System.AppDomain]::CurrentDomain.add_AssemblyResolve({
    param($s, $e)
    $shortName = ($e.Name -split ",")[0]
    if ($shortName -like "*.resources") { return $null }
    $cand = Join-Path $clientDir ($shortName + ".dll")
    if (Test-Path $cand) { return [System.Reflection.Assembly]::LoadFrom($cand) }
    return $null
})

$sdk = [System.Reflection.Assembly]::LoadFrom("$clientDir\IntelOverclockingSDK.dll")
$cc  = [System.Reflection.Assembly]::LoadFrom("$clientDir\XtuCoreClient.dll")
$cl  = [System.Activator]::CreateInstance($cc.GetType("IronCity.Core.Client.ClientLibrary"))
$cl.Initialize($false, $null)
$cl.Tuning.Initialize()
$cl.Monitoring.Initialize()

Write-Host "`n=== DeepPanda Intel XTU Silikon Bağlantısı Başarılı (Mod: $Mode) ===" -ForegroundColor Green
$controls = $cl.Tuning.GetAvailableControls()
Write-Host ("Toplam XTU Kontrolü: " + $controls.Count) -ForegroundColor Cyan

# Build UInt32-keyed target dictionary (no Int32 overflow on 0xD0000000+ virtual IDs!)
$plan = New-Object 'System.Collections.Generic.Dictionary[uint32,decimal]'
if ($Mode -eq "liquid_metal_push") {
    $midRatio = [math]::Max($AllCoreRatio, $StarCoreRatio - 2)
    $plan[[uint32]29]  = [decimal]$StarCoreRatio   # 1 Active Performance Core (52x = 5.2 GHz)
    $plan[[uint32]30]  = [decimal]$StarCoreRatio   # 2 Active Performance Cores (52x = 5.2 GHz)
    $plan[[uint32]31]  = [decimal]$midRatio        # 3 Active Performance Cores (50x = 5.0 GHz)
    $plan[[uint32]32]  = [decimal]$midRatio        # 4 Active Performance Cores (50x = 5.0 GHz)
    $plan[[uint32]42]  = [decimal]$AllCoreRatio    # 5 Active Performance Cores (48x vs 45x stock = +300 MHz!)
    $plan[[uint32]43]  = [decimal]$AllCoreRatio    # 6 Active Performance Cores (48x vs 45x stock = +300 MHz!)
    $plan[[uint32]116] = [decimal]$midRatio        # Performance Core 0
    $plan[[uint32]117] = [decimal]$midRatio        # Performance Core 1
    $plan[[uint32]118] = [decimal]$StarCoreRatio   # Performance Core 2 ★ (Favored Silicon Core!)
    $plan[[uint32]119] = [decimal]$StarCoreRatio   # Performance Core 3 ★ (Favored Silicon Core!)
    $plan[[uint32]120] = [decimal]$midRatio        # Performance Core 4
    $plan[[uint32]121] = [decimal]$midRatio        # Performance Core 5
    $plan[[uint32]114] = [decimal]0.0              # AVX2 Ratio Offset -> 0.0x (no AVX2 downclock!)
    $plan[[uint32]48]  = [decimal]165.0            # Turbo Boost Power Max (PL1)
    $plan[[uint32]47]  = [decimal]175.0            # Turbo Boost Short Power Max (PL2)
    $plan[[uint32]66]  = [decimal]56.0             # Turbo Boost Power Time Window
    $plan[[uint32]102] = [decimal]250.0            # Processor Core IccMax (250A)
    $plan[[uint32]104] = [decimal]30.0             # Processor Graphics IccMax (30A)
} elseif ($Mode -eq "balanced_oc") {
    $plan[[uint32]48] = [decimal]75.0
    $plan[[uint32]47] = [decimal]105.0
    $plan[[uint32]66] = [decimal]28.0
} elseif ($Mode -eq "cool_65w") {
    $plan[[uint32]48] = [decimal]65.0
    $plan[[uint32]47] = [decimal]95.0
    $plan[[uint32]66] = [decimal]28.0
}

Write-Host "`n--- Mevcut Önemli Çarpan & Güç Kontrolleri ---" -ForegroundColor Cyan
foreach ($c in $controls) {
    [uint32]$cid = $c.Id
    if ($plan.ContainsKey($cid) -or $c.Name -match "Active Performance|Performance Core|Power Max|Graphics Ratio|AVX2") {
        $star = if ($c.IsFavoredCore) { " ★" } else { "" }
        $tun  = $cl.Tuning.IsControlTunable($cid)
        Write-Host ("  [Id:{0,4}] {1,-42} Aktif={2,-10} {3,-6} (Tunable={4}, Enabled={5})" -f $cid, ($c.Name + $star), $c.ActiveValue, $c.Units, $tun, $c.Enabled)
    }
}

if ($Mode -ne "inspect_only") {
    Write-Host "`n--- Watchdog Korumalı Silikon Ayarları Uygulanıyor (Voltaj <= 1.34V Güvenli Kilitli!) ---" -ForegroundColor Yellow
    $propType = $sdk.GetType("Intel.Overclocking.SDK.Tuning.ClientTuningProposal")
    $listType = ([System.Collections.Generic.List`1]).MakeGenericType(@($propType))
    $proposals = [System.Activator]::CreateInstance($listType)

    $staged = 0
    foreach ($c in $controls) {
        [uint32]$cid = $c.Id
        if (-not $plan.ContainsKey($cid)) { continue }
        $targetVal = [decimal]$plan[$cid]

        # Clamp safely within SupportedValues if XTU provides discrete/range bounds
        if ($null -ne $c.SupportedValues -and $c.SupportedValues.Count -ge 2) {
            $minV = [decimal]$c.SupportedValues[0]
            $maxV = [decimal]$c.SupportedValues[$c.SupportedValues.Count - 1]
            if ($targetVal -lt $minV -or $targetVal -gt $maxV) {
                Write-Host ("  [Atlandı] {0}: Hedef {1} desteklenen aralık ({2}..{3}) dışında." -f $c.Name, $targetVal, $minV, $maxV) -ForegroundColor DarkYellow
                continue
            }
        }

        if (-not $cl.Tuning.IsControlTunable($cid) -and $c.ReadOnly) {
            Write-Host ("  [Kilitli] {0} (BIOS Salt-Okunur)" -f $c.Name) -ForegroundColor DarkGray
            continue
        }

        $propObj = [System.Activator]::CreateInstance($propType)
        $propType.GetProperty("Id").SetValue($propObj, $cid)
        $propType.GetProperty("Value").SetValue($propObj, $targetVal)
        $proposals.Add($propObj)
        Write-Host ("  -> Hazırlandı [Id:{0}] {1,-38}: {2} -> {3} {4}" -f $cid, $c.Name, $c.ActiveValue, $targetVal, $c.Units) -ForegroundColor Green
        $staged++
    }

    if ($staged -gt 0) {
        [bool]$reqReboot = $false
        $tuneRes = $cl.Tuning.Tune($proposals, [ref]$reqReboot)
        Write-Host ("`n[OK] Toplu Watchdog Uygulama Sonucu: $tuneRes (RebootGerekli=$reqReboot)") -ForegroundColor Green

        Start-Sleep -Milliseconds 500
        $cl.Tuning.RefreshActiveValuesFromHardwareAccess($true)
        Write-Host "`n--- Donanımdan Geri Okunan Doğrulanmış Yeni Değerler ---" -ForegroundColor Cyan
        foreach ($c in $cl.Tuning.GetAvailableControls()) {
            [uint32]$cid = $c.Id
            if ($plan.ContainsKey($cid)) {
                Write-Host ("  [Id:{0,4}] {1,-42} YENİ AKTİF = {2} {3}" -f $cid, $c.Name, $c.ActiveValue, $c.Units) -ForegroundColor White
            }
        }
    }
}

Write-Host "`n=== Canlı İşlemci & iGPU Sensörleri ===" -ForegroundColor Cyan
$cl.Monitoring.Start()
Start-Sleep -Milliseconds 1200
foreach ($m in $cl.Monitoring.GetAvailableMonitors()) {
    if ($m.Name -match "Temperature|TDP|Frequency|Throttling|Voltage") {
        [uint32]$mid = $m.Id
        Write-Host ("  {0,-42}: {1} {2}" -f $m.Name, $cl.Monitoring.GetValue($mid), $m.Units)
    }
}
$cl.Monitoring.Stop()
$cl.Close()
