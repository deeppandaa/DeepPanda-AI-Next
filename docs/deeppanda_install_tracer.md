# DeepPanda Install Tracer (`tools/install_tracer.py`)

DeepPanda Install Tracer, Windows ve çalışma alanı dizinlerinde **kurulum/kaldırma öncesi-sonrası ayak izlerini deterministik olarak yakalamak**, farkları hesaplamak ve kalan yetim (orphan) dosyaları **iki aşamalı SHA-256 TOCTOU onayıyla** güvenle temizlemek için tasarlanmış **CLI-öncelikli (CLI-first)** araçtır.

---

## 1. Mimari ve Güvenlik Sınırları

1. **Varsayılan Salt-Okunur Çalışma:** `discover`, `snapshot`, `diff` ve `preview-clean` alt komutları disk veya kayıt defterindeki hedef dosyalarda hiçbir silme/değişiklik yapmaz (`mutated: false`).
2. **İki Aşamalı Onay Kapısı (`preview-clean` → `clean --approved`):**
   - `preview-clean`, silinebilecek her dosyanın o anki `sha256` özetini ve bayt boyutunu sabitleyerek **15 dakika geçerli, tek kullanımlık** bir `plan_id` üretir.
   - `clean` komutu `--approved` bayrağı verilmeden çalıştırılırsa **çıkış kodu `2`** ile reddedilir (`fail-closed`).
3. **TOCTOU (Time-of-Check to Time-of-Use) Koruması:**
   - `clean --approved` yürütülürken her dosya silinmeden hemen önce `sha256` ve `size_bytes` değerleri yeniden hesaplanır; `preview-clean` sonrasında değişmiş hiçbir dosya silinmez (`skipped_changed` listesinde raporlanır).
4. **Symlink / Junction / Sistem Kökü Engeli:**
   - Sembolik bağlantılar ve NTFS `FILE_ATTRIBUTE_REPARSE_POINT` (junction) hedefleri takip edilmez ve silinmez.
   - Sürücü kökleri (`C:\`, `F:\`), `C:\Windows`, `Program Files`, `ProgramData`, kullanıcı profil kökleri ve DeepPanda gizli dosyaları (`.env*`, `license_admin`, `cloud-providers.json`, `settings.ini`) sabit engel listesindedir.
   - Klasörler asla `shutil.rmtree` ile özyinelemeli silinmez; yalnız içindeki onaylı dosyalar kaldırıldıktan sonra gerçekten boş kalan alt klasörler en derinden yukarıya `rmdir()` ile temizlenir.

---

## 2. Beş Adımlı Doğrulama ve Kullanım Akışı

Tüm komutlar hem okunabilir Türkçe çıktı hem de otomasyon/ajan tüketimi için `--json` bayrağını destekler:

### Adım 1 — `discover` (Salt-Okunur Keşif)
Windows `Uninstall` kayıt defteri girdilerini (HKCU / HKLM / WOW6432Node), eksik kurulum klasörlerini ve seçili köklerdeki klasör ayak izlerini listeler:

```powershell
.\.venv\Scripts\python.exe .\tools\install_tracer.py discover --query "DeepPanda" --json
```

### Adım 2 — `snapshot` (Önce / Sonra Anlık Görüntü)
Kurulum veya araç denemesi öncesinde ve sonrasında hedef köklerin SHA-256 anlık görüntüsünü alır:

```powershell
# Kurulum öncesi
.\.venv\Scripts\python.exe .\tools\install_tracer.py snapshot --label before --roots .\.tools .\_tmp --json

# ... kurulum / kaldırma işlemi ...

# Kurulum / kaldırma sonrası
.\.venv\Scripts\python.exe .\tools\install_tracer.py snapshot --label after --roots .\.tools .\_tmp --json
```

İsteğe bağlı olarak `HKCU\Software\...` veya `HKLM\Software\...` kayıt anahtarları da `--registry-keys` ile izlenebilir.

### Adım 3 — `diff` (Deterministik Fark Hesabı)
İki snapshot arasındaki eklenen, değişen ve silinen dosya/klasör/registry kayıtlarını çıkarır:

```powershell
.\.venv\Scripts\python.exe .\tools\install_tracer.py diff --before <BEFORE_ID> --after <AFTER_ID> --json
```

### Adım 4 — `preview-clean` (Silmesiz Temizlik Planı)
Bir `diff` kaydından veya doğrudan `--paths` + `--allowed-roots` parametrelerinden tek kullanımlık plan oluşturur. İsteğe bağlı `--include-registry` bayrağı verildiğinde yalnız güvenli `HKCU\Software\<Uygulama>` altındaki eklenen kayıt defteri değerlerini plana dahil eder (`HKLM` ve `HKCU\Software\Microsoft\Windows` dalları kesin olarak engellenir):

```powershell
.\.venv\Scripts\python.exe .\tools\install_tracer.py preview-clean --diff <DIFF_ID> --include-registry --json
```

### Adım 5 — `clean --approved` (Onaylı ve Denetimli Temizlik)
Üretilen planı TOCTOU kontrolüyle uygular, kayıt defteri adımı varsa silmeden önce otomatik `.reg` + `.json` yedeği (`registry_backup.reg`) alır ve `data/install-tracer/audit/<plan_id>.json` denetim izini yazar (`--backup` ile silme öncesi dosya yedeği de alınabilir):

```powershell
.\.venv\Scripts\python.exe .\tools\install_tracer.py clean --plan-id <PLAN_ID> --approved --backup --json
```

---

## 3. Çıkış Kodları

| Çıkış Kodu | Anlamı |
|---:|---|
| `0` | Komut başarıyla tamamlandı |
| `2` | Eksik `--approved`, süresi dolmuş/tekrar kullanılan plan, izinli kök dışı hedef veya geçersiz parametre |
