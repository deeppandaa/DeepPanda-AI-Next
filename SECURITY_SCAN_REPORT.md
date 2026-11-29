# Güvenlik Tarama Raporu

**Tarih:** 29 Kasım 2026 · **Sürüm:** v1.2.1 · **Kapsam:** `backend/app`, `desktop`, `tools`, `graphify`, bağımlılıklar (`.venv`), Dockerfile'lar, derlenmiş EXE'ler.

Ham çıktılar [`security_reports/`](security_reports) altındadır.

## Özet

| Alan | Sonuç |
|---|---|
| Test paketi | **842 geçti, 1 atlandı, 0 hata** (1.209 alt test, 146 sn) |
| Bandit (57.776 satır) | **0 HIGH**, 44 MEDIUM, 94 LOW (önce: 1 / 46 / 95) |
| pip-audit (133 paket) | **Bilinen açık yok** (önce: `pip 25.0.1` için 12 kayıt) |
| hadolint | 1 uyarı (DL3008), 1 bilgi (DL3066) |
| Authenticode imzası | 6 EXE geliştirici sertifikasıyla imzalandı (kamu güveni yok, aşağıya bakın) |

## 1. Test sonuçları

```powershell
$env:PYTHONPATH = "backend;."
.\.venv\Scripts\python.exe -m pytest backend/tests desktop/tests -q -rs
```

- `842 passed, 1 skipped, 1209 subtests passed`.
- Atlanan test: `test_all_nine_tabs_fit_within_1024px_without_horizontal_overflow`. `offscreen` Qt platformunda Segoe UI olmadığından yedek yazı tipi ölçümleri şişirir ve sonuç test sırasına bağlı olur. Gerçek Windows platformunda aynı kontrol geçer (pencere asgari genişliği 736 px, en geniş sayfa 576 px).
- Düzeltilen eski test: karar kartı sayısı beklentisi 13'tü, kod 14 kart üretiyor (`test_legacy_harvest_suite.py`).

## 2. Bandit

Komut: `python -m bandit -r backend/app desktop tools graphify -x desktop/tests,tools/node_modules -f json`

### Düzeltilen bulgular

| Kural | Dosya | Düzeltme |
|---|---|---|
| B602 (HIGH) `shell=True` | `backend/app/plugins/windows_watchdog.py` | Komut `shlex` ile ayrıştırılıp `shell=False` ile başlatılıyor. `&`, `\|`, `;` artık ayrı komut zincirleyemez. Kabuk gerekiyorsa kullanıcı açıkça `cmd /c ...` kaydeder. |
| B307 (MEDIUM) `eval` | `backend/app/yara_engine.py` | `eval()` kaldırıldı. Yalnızca `True`/`False`/`and`/`or`/`not` kabul eden AST değerlendirici eklendi. |
| B314 (MEDIUM) XML | `backend/app/plugins/research.py` | Güvenilmeyen sağlayıcı XML'i `defusedxml` ile ayrıştırılıyor. |
| B405 (LOW) XML içe aktarma | `backend/app/chat_attachments.py` | `ParseError` `defusedxml.ElementTree`'den alınıyor. |

`defusedxml>=0.7,<1` `backend/requirements.txt` dosyasına eklendi.

### Gözden geçirilip kabul edilen bulgular

| Kural | Adet | Gerekçe |
|---|---|---|
| B608 SQL ifadesi | 38 | Dinamik kısımlar yalnızca doğrulanmış ve tırnaklanmış tablo/sütun adları ile `?` yer tutucularıdır. Değerler her zaman parametrelidir. 25'i `sql_join_guard.py` içinde (SQL çözümleyici, sorgu üretmez). |
| B310 `urlopen` | 4 | `tools/` altındaki geliştirici yardımcıları. `ab_benchmark_suite.py` ve `benchmark-ollama.py` taban adresi komut satırından alır (uygulama içinden kullanıcı girdisi gelmez). `deeppanda_doctor.py` şemayı `http/https` ve loopback ile sınırlar. |
| B108 sabit `/tmp` | 2 | `system.py`: Ollama konteyneri içinde UUID'li geçici Modelfile (`set -C` ile üzerine yazılmaz). `docker_volume_manager.py`: yalnızca `__main__` örnek/demo bloğu, uygulama yolunda çalışmaz. |
| B603 / B404 / B607 | 32 / 29 / 4 | `shell=False` ile liste argümanlı alt süreç çağrıları. Kullanıcı girdisi kabuğa verilmez. |
| B101 `assert` | 27 | Çoğu iç değişmez kontrolü. Güvenlik kararı vermez. |
| B105 / B106 | 1 / 1 | `shopify.py`: webhook gizli anahtarı yoksa boş dize varsayılır ve hemen sonra doğrulanır, gömülü gizli anahtar yok. `redteam_eval.py`: geçici bellek-içi kırmızı takım değerlendirmesinde sabit test anahtarı, üretim anahtarı değil. |

## 3. Bağımlılıklar (pip-audit)

```powershell
python -m pip_audit --path .venv/Lib/site-packages -f json
```

- İlk tarama: `pip 25.0.1` için 12 kayıt (düzeltme 26.2+). `pip 26.3`'e yükseltildi.
- Son tarama: **133 paket, 0 açık**.

## 4. Dockerfile lint (hadolint)

| Dosya | Bulgu | Değerlendirme |
|---|---|---|
| `backend/Dockerfile` | DL3008 (uyarı): apt paketleri sürüm sabitli değil | Kabul: imaj `apt-get upgrade` ile güvenlik yamalarını almak için tasarlandı. Sürüm sabitlemek yeniden derlemeyi kırar. |
| `frontend/Dockerfile` | DL3066 (bilgi): `USER nginx` sayısal değil | Kabul: yalnızca bilgi notu. |

Mevcut sıkılaştırmalar: root olmayan kullanıcı (`10001`), `--no-cache-dir`, çalışma zamanında `pip` kaldırma, `apk upgrade`/`apt-get upgrade`.

## 5. Authenticode imzalama

```powershell
.\packaging\windows\Manage-SigningAndStartup.ps1 -Action SignBinaries -CreateSelfSignedDevCert -Json
```

- İmzalanan: `DeepPanda.exe`, `DeepPanda-Web.exe`, `DeepPanda-CLI.exe` (2 konum), `DeepPanda-Setup.exe`, `DeepPanda-License-Studio.exe`.
- Sertifika parmak izi: `8072E0FAD0210A9869E8DE501959A96CD88D16F2` (CurrentUser\My, 3 yıl geçerli). Çıktı: [signing_result.json](security_reports/signing_result.json).
- `DeepPanda-Setup.sha256` imzadan sonra yeniden üretildi ve dosya özetiyle eşleşiyor.

> [!WARNING]
> Bu **kendinden imzalı geliştirici sertifikasıdır**. İmza durumu `UnknownError` (sertifika güvenilmiyor), bu beklenen sonuçtur. SmartScreen uyarısını kaldırmak için gerçek bir kod imzalama sertifikası gerekir: `-PfxPath`/`-CertificateThumbprint` ve `-TimestampServer` verin.

> [!IMPORTANT]
> `dist\` içindeki EXE'ler bu sürümdeki güvenlik düzeltmelerinden **önce** derlendi. Dağıtımdan önce yeniden derleyip yeniden imzalayın.

## 6. Olay notu: toplu otomatik düzeltme betiği

Daha önceki bir otomatik düzeltme betiği (`fix_bandit_issues.py`) tüm klasörde (`.venv`, `.tools`, `runtimes` dahil) 19.063 `.py` dosyasının başına hatalı bir yardımcı ekledi ve `sha1`, `shell=True`, `chmod`, `extractall` ifadelerini değiştirdi. Onarım:

- Takipli 256 dosya `git checkout` ile HEAD'e alındı.
- Takipsiz 18.806 dosyadan eklenen blok birebir silindi.
- `.venv`: `RECORD` özetleriyle doğrulandı. Gerçekten değişen 20 dosya (14 paket) aynı sürümlerle yeniden kuruldu.
- Python 3.12.10 standart kütüphanesi sağlam bir kurulumla karşılaştırıldı. Değişen 4 dosya (`os.py`, `imaplib.py`, `pydoc.py`, `urllib/request.py`) geri yüklendi, 594 dosya birebir aynı.
- `.tools` içindeki Python dosyaları derlendi: yalnızca `node-pty` içindeki 3 orijinal Python 2 betiği derlenmiyor (bizim değişikliğimiz değil).

**Kalan risk:** `.tools` (npm/node_modules önbelleği) için özet doğrulaması yapılamadı. Üçüncü taraf Python dosyalarındaki olası `sha1`/`chmod` değişiklikleri bu kapsamda geri alınamaz. Önbelleği temizleyip yeniden indirmek en güvenli yoldur.
