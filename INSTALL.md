# DeepPanda AI Next, Kurulum Kılavuzu

Bu belge Windows 11 + Docker Desktop kurulumunu özetler. Ayrıntılar için [README.md](README.md), güvenlik durumu için [SECURITY_SCAN_REPORT.md](SECURITY_SCAN_REPORT.md) dosyasına bakın.

## Gereksinimler

- Windows 11, PowerShell 5.1+
- Docker Desktop (Compose v2). GPU kullanımı için NVIDIA sürücüsü ve WSL desteği
- Tüm kaynak klasörleri **aynı kök dizinde** olmalıdır (`backend`, `desktop`, `tools`, `packaging`, ...)

## 1. Hızlı kurulum (Setup.exe)

`dist\DeepPanda-Setup.exe` dosyasını çalıştırın. Önce özetini doğrulayın:

```powershell
(Get-FileHash .\dist\DeepPanda-Setup.exe -Algorithm SHA256).Hash.ToLower()
Get-Content .\dist\DeepPanda-Setup.sha256
```

İki değer aynı olmalıdır. Paket **geliştirici sertifikasıyla** imzalıdır. SmartScreen uyarısı beklenir. Kamuya dağıtım için gerçek bir kod imzalama sertifikası kullanın (aşağıya bakın).

## 2. Kaynaktan kurulum

```powershell
# Yapıyı doğrular, hiçbir şey başlatmaz:
.\install-desktop.ps1 -VerifyOnly
# Kurar ve Docker servislerini başlatır:
.\install-desktop.ps1 -StartServices
```

Yeni, boş bir Docker kurulumu için:

```powershell
.\setup_freellmapi.ps1
docker compose up --build -d
docker compose exec ollama ollama pull qwen2.5-coder:7b
```

> [!IMPORTANT]
> `.freellmapi.env` içindeki `ENCRYPTION_KEY` değerini mevcut veriyle birlikte koruyun. Yeniden üretmek kayıtlı sağlayıcı anahtarlarını okunamaz yapar.

GPU yoksa:

```powershell
docker compose -f docker-compose.yml -f docker-compose.cpu.yml up -d
```

Sağlık kontrolü: `http://127.0.0.1:8787/api/health`. Web arayüzü: `http://127.0.0.1:8788` (`--profile web`).

## 3. Docker imajlarını yeniden derleme

Bağımlılıklar veya kod değiştiğinde (ör. `defusedxml` eklendi) imajı önbelleksiz derleyin:

```powershell
docker compose build --no-cache api
docker compose up -d --no-deps api
```

Dockerfile'lar root olmayan kullanıcıyla çalışır ve `hadolint` ile denetlenir:

```powershell
Get-Content backend\Dockerfile -Raw | docker run --rm -i hadolint/hadolint
```

## 4. Python ortamı ve testler

```powershell
$env:PYTHONPATH = "backend;."
.\.venv\Scripts\python.exe -m pytest backend/tests desktop/tests -q -rs
```

Beklenen sonuç: tüm testler geçer. `QT_QPA_PLATFORM=offscreen` ile çalıştırılırsa pencere genişliği testi bilerek **atlanır** (offscreen platformunda Segoe UI yoktur). Zaman aşımı korumalı çalıştırıcı için: `.\.venv\Scripts\python.exe .\backend\run_tests.py -- -q`.

> [!WARNING]
> Depoyu tarayan otomatik "düzeltme" betikleri **`.venv`, `.tools` ve `runtimes` klasörlerini dışarıda bırakmalıdır**. Önceki bir betik buraları bozmuştu (bkz. [geliştirici notları](docs/DEVELOPER_NOTES.md)).

## 5. Güvenlik taramaları

```powershell
python -m bandit -r backend/app desktop tools graphify -x desktop/tests,tools/node_modules -f json -o security_reports/bandit_app.json
python -m pip_audit --path .venv/Lib/site-packages -f json -o security_reports/pip_audit_venv.json
```

## 6. İmzalama (Authenticode)

```powershell
# Durum:
.\packaging\windows\Manage-SigningAndStartup.ps1 -Action Status -Json
# Geliştirici sertifikasıyla imzala (kamu güveni yok):
.\packaging\windows\Manage-SigningAndStartup.ps1 -Action SignBinaries -CreateSelfSignedDevCert
# Gerçek sertifikayla imzala:
.\packaging\windows\Manage-SigningAndStartup.ps1 -Action SignBinaries -CertificateThumbprint <PARMAK_IZI> -TimestampServer <ZAMAN_DAMGASI_URL>
```

İmzadan sonra `DeepPanda-Setup.sha256` otomatik güncellenir. Kaynağı değiştirdikten sonra EXE'leri **yeniden derleyip yeniden imzalayın**.

## Sorun giderme

| Belirti | Çözüm |
|---|---|
| `No module named 'tools'` | Testleri depo kökünden ve `PYTHONPATH="backend;."` ile çalıştırın. |
| `No module named 'ast_grep_py'` | Sistem Python'u yerine proje `.venv` ortamını kullanın. |
| `from __future__ imports must occur at the beginning` | Bir betik dosya başına kod eklemiş. `git diff` ile inceleyip `git checkout -- <dosya>` yapın. |
