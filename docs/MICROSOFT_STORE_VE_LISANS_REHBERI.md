# DeepPanda AI Next — VANA1 Lisans Yönetimi ve Microsoft Store Yayınlama Rehberi (v1.3.2)

Bu rehber, **DeepPanda AI Next** için uçtan uca çevrimdışı **VANA1 Ed25519** lisanslama sisteminin yönetimini ve uygulamanın **Microsoft Store (Partner Center — `.msix` veya Win32 `.exe`)** ile **Microsoft WinGet (`winget-pkgs`)** kanallarında yayınlanma adımlarını açıklar.

---

## 1. VANA1 Ed25519 Lisans Mimarisi

DeepPanda, sunucu bağımlılığı olmadan %100 çevrimdışı doğrulanabilen **Ed25519** kriptografik imza tabanlı `VANA1.<payload_b64url>.<signature_b64url>` lisans formatını kullanır:

| Bileşen | Dosya / Konum | Rolü |
| :--- | :--- | :--- |
| **Çalışma Zamanı Doğrulayıcı** | `backend/app/plugins/licensing.py` | Yalnızca **açık anahtarı (`PUBLIC_KEY_B64`)** içerir; imza, süre, cihaz kimliği (`machine_id`), saat geri alma (`clock_rollback`), aylık kota ve MSIX dağıtım kanalını (`distribution_channel`) doğrular. |
| **Yönetici Lisans Stüdyosu (GUI)** | `dist\DeepPanda-License-Studio.exe` (`tools/deeppanda_keygen_gui.py`) | 6 sekmeli yönetici arayüzü: **✦ Tekil Üret**, **⊞ Toplu CSV**, **⇄ Cihaz Transferi**, **🔍 Çözümleyici**, **▤ Lisans Defteri**, **🔐 Anahtar & Sunucu**. |
| **Komut Satırı Üretici (CLI)** | `tools/deeppanda_keygen.py` | Otomasyon, e-ticaret/webhook entegrasyonu ve cihaz transferi (`transfer`) için CLI aracı. |
| **Özel İmzalama Anahtarları** | `tools/license_admin/` *(yalnızca geliştirici makinesinde)* | `license_private_key.pem` ve `issued_licenses.json` burada tutulur. `.gitignore` ve `Build-DeepPandaSetup.ps1` / `Build-MicrosoftStorePackage.ps1` tarafından müşteri paketlerinden **kesin olarak dışlanır**. |

> [!CAUTION]
> `tools/license_admin/license_private_key.pem` dosyasını asla müşteri kurulum paketlerine eklemeyin veya Git'e göndermeyin. Yedek kopyasını şifreli harici bir kasada saklayın.

### 1.1 Planlar ve Varsayılan Kotalar

| Plan Kodu | Süre | Aylık İstek Kotası | Maksimum Cihaz |
| :--- | :--- | :--- | :--- |
| `trial` | 30 gün (ilk açılışta otomatik) | 250 | 1 |
| `monthly` | 30 gün | 5.000 | 2 |
| `quarterly` | 90 gün | 20.000 | 3 |
| `annual` | 365 gün | 100.000 | 5 |
| `lifetime` | 100 yıl (36.500 gün) | 1.000.000 | 10 |

### 1.2 Müşteriye Lisans Üretme ve Cihaz Transferi

#### A) Görsel Stüdyo (`DeepPanda-License-Studio.exe`) ile:
1. `.\dist\DeepPanda-License-Studio.exe` uygulamasını açın.
2. Müşteriden uygulama içindeki **Lisans Merkezi** ekranında görünen **Kurulum Kimliğini (`Installation ID`)** isteyin (veya çoklu cihaz kampanyası için *Evrensel Lisans* kutusunu işaretleyin).
3. **✦ Tekil Üret** sekmesinden planı (`monthly`, `quarterly`, `annual`, `lifetime`) ve müşteri adını girip **Lisans Üret ve İmzala** düğmesine basın.
4. Müşteri bilgisayar değiştirdiğinde **⇄ Cihaz Transferi** sekmesine eski `VANA1...` anahtarını ve yeni bilgisayarın `Installation ID` değerini yapıştırın; kalan gün sayısı korunarak yeni cihaza kilitli anahtar üretilir ve lisans defterine işlenir.

#### B) CLI (`tools/deeppanda_keygen.py`) ile:
```powershell
# Tekil cihaz kilitli ömür boyu lisans üretimi:
.\.venv\Scripts\python.exe .\tools\deeppanda_keygen.py issue `
  --customer "Müşteri Adı" `
  --plan lifetime `
  --machine-id "A9F4-6D4E-..."

# Eski cihazdan yeni cihaza kalan süreyi koruyarak lisans transferi:
.\.venv\Scripts\python.exe .\tools\deeppanda_keygen.py transfer `
  --old-key "VANA1...." `
  --new-machine-id "B12C-88EF-..."
```

### 1.3 Ticari Dağıtımda Zorunlu Lisans Kapısını (`LICENSE_ENFORCEMENT`) Açma

Geliştirme ortamında varsayılan `LICENSE_ENFORCEMENT=off` durumundadır. Müşterilere dağıttığınız ticari sürümde 30 günlük deneme bittiğinde tüm `/api/*` ve `/v1/*` uç noktalarının geçerli lisans istemesini (`HTTP 402 Payment Required`) zorunlu kılmak için `.env` veya sunucu ortam değişkeninde şu ayarı etkinleştirin:

```ini
LICENSE_ENFORCEMENT=on
```

---

## 2. Microsoft Store (Partner Center) Yayınlama Adımları

Microsoft Store masaüstü uygulamaları için **iki resmi dağıtım yolunu** destekler. Her ikisi de bu depoda hazır hale getirilmiştir:

1. **Yol A — MSIX Paketi (`dist\DeepPanda-Store.msix`) [Önerilen Tam Mağaza Deneyimi]:** Microsoft'un kendi sertifikasıyla imzalanır, SmartScreen uyarısı vermez, tek tıkla kurulur ve otomatik güncellenir.
2. **Yol B — Win32 Kurucu (`dist\DeepPanda-Setup.exe` + `/quiet`):** HTTPS indirme bağlantısı (ör. GitHub Releases) üzerinden Partner Center'a doğrudan `.exe` olarak eklenir.

### 2.1 Microsoft Partner Center Hesabı ve Kimlik Bilgilerini Alma

1. `https://partner.microsoft.com/dashboard` adresinden **Windows & Xbox Developer** hesabı açın (Bireysel hesap tek seferlik ~19 USD, Şirket hesabı ~99 USD).
2. **Apps and games -> New product -> MSIX or PWA app** adımıyla **`DeepPanda AI`** adını rezerve edin.
3. Sol menüden **Product management -> Product identity** sayfasını açın ve Microsoft'un size atadığı şu 3 değeri kopyalayın (**Kayıtlı Resmi `DeepPanda AI` Kimliğiniz**):
   - **Store ID:** `9ND83RZ2W84R` (`https://apps.microsoft.com/detail/9ND83RZ2W84R`)
   - **Package Family Name (PFN):** `DeepPanda.DeepPandaAI_mc4azn1jmda5a`
   - `Package/Identity/Name`: **`DeepPanda.DeepPandaAI`**
   - `Package/Identity/Publisher`: **`CN=A61A0E3A-3B0F-4875-87D5-B946F640BAAD`**
   - `Package/Properties/PublisherDisplayName`: **`DeepPanda`**

### 2.2 Partner Center Kimliğiyle `.msix` Paketini Üretme

PowerShell'de proje kök dizininde (`F:\DeepPanda Agentic Al`) tek komutla mağaza yüklemesine hazır `.msix` paketini üretin:

```powershell
.\packaging\microsoft-store\Build-MicrosoftStorePackage.ps1 `
  -IdentityName "DeepPanda.DeepPandaAI" `
  -Publisher "CN=A61A0E3A-3B0F-4875-87D5-B946F640BAAD" `
  -PublisherDisplayName "DeepPanda" `
  -DisplayName "DeepPanda AI" `
  -Version "1.3.3.0" `
  -OutputName "DeepPanda-Store-PartnerCenter.msix"
```

> [!NOTE]
> Partner Center'a yükleyeceğiniz `.msix` paketini kendiniz imzalamanız **gerekmez** (`-SignThumbprint` parametresini boş bırakabilirsiniz); Microsoft mağaza incelemesi tamamlandığında paketi kendi güvenilir kök CA sertifikasıyla otomatik imzalar. Yerel makinede test kurulumu için ise `-SignThumbprint "8072E0FAD0210A9869E8DE501959A96CD88D16F2"` parametresini verebilirsiniz.

Bu betik otomatik olarak:
- Doğrulanmış müşteri yükünü (`DeepPandaPayload.zip` + `.sha256`) derler ve içinde **hiçbir özel anahtar (`license_admin`, `.pem`, `.pfx`, `.env`) bulunmadığını** denetler,
- Mağaza görsel karolarını (`44x44`, `50x50`, `150x150`, `310x150`, `310x310` PNG) üretir,
- Salt-okunur `C:\Program Files\WindowsApps` kısıtlamasıyla %100 uyumlu `DeepPanda-StoreLauncher.exe` önyükleyicisini derler (ilk çalıştırmada çalışma dizinini `%LOCALAPPDATA%\Programs\DeepPanda` altına hazırlar ve `DEEPPANDA_DISTRIBUTION_CHANNEL=microsoft_store_msix` bilgisini aktarır),
- Windows SDK `MakeAppx.exe` ile şema doğrulamasından geçmiş `dist\DeepPanda-Store.msix` dosyasını oluşturur.

### 2.3 `runFullTrust` Onay Notu (Certification Notes — Kopyala/Yapıştır)

MSIX paketi masaüstü uygulaması (`Windows.FullTrustApplication` / `rescap:runFullTrust`) olduğu için Partner Center gönderim ekranındaki **Notes for certification** kutusuna aşağıdaki açıklamayı yapıştırın:

> **English (Recommended for Microsoft Store Reviewers):**
> DeepPanda AI is a local-first desktop AI developer studio (PySide6 Qt desktop client + localhost FastAPI runtime on `127.0.0.1:8787`). It uses the `runFullTrust` Desktop Bridge capability strictly to stage its Python/Qt user-mode runtime under `%LOCALAPPDATA%\Programs\DeepPanda` (never requiring Administrator/UAC elevation) and communicate with local developer tools (such as local Ollama GPU inference). Upon launch, users immediately receive a full offline 30-day trial without needing any external account or payment; optional offline VANA1 license keys unlock extended plans. To test: launch DeepPanda AI from Start Menu; the Control Center opens directly in offline trial mode.

### 2.4 Zorunlu Gizlilik Politikası (Privacy Policy URL)

`internetClient` yetkisi bulunan her Microsoft Store uygulaması için herkese açık bir **Gizlilik Politikası URL'si** girilmesi zorunludur. GitHub deponuzda veya web sitenizde (ör. `https://github.com/deeppandaa/DeepPanda-AI-Next/blob/main/SECURITY.md` ya da kurumsal alan adınızda `/privacy`) verilerin varsayılan olarak kullanıcının kendi bilgisayarında (`%LOCALAPPDATA%\DeepPanda\ai_data`) tutulduğunu belirten sayfayı **Privacy Policy URL** alanına ekleyin.

---

## 3. Microsoft WinGet (`winget install DeepPanda.DeepPandaAI`) Yayını

`Build-MicrosoftStorePackage.ps1` her çalıştırıldığında resmi **Microsoft `winget-pkgs` (şema `1.6.0`)** manifest dosyalarını `packaging/microsoft-store/winget/` klasörüne güncel SHA-256 özetiyle yazar:

- `DeepPanda.DeepPandaAI.yaml`
- `DeepPanda.DeepPandaAI.installer.yaml`
- `DeepPanda.DeepPandaAI.locale.tr-TR.yaml`

GitHub Release (`v1.3.2`) altına `dist\DeepPanda-Setup.exe` dosyasını yükledikten sonra bu 3 YAML dosyasını `microsoft/winget-pkgs` deposuna (`manifests/d/DeepPanda/DeepPandaAI/1.3.2/`) Pull Request olarak göndererek tüm Windows 10/11 kullanıcılarının terminalden `winget install DeepPanda.DeepPandaAI` komutuyla kurulum yapmasını sağlayabilirsiniz.
