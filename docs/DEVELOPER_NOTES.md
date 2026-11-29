# Geliştirici Notları

## 29 Kasım 2026: Tam denetim, güvenlik düzeltmeleri, v1.2.1

### Yapılanlar

- Tam test paketi: 842 geçti, 1 atlandı, 0 hata.
- Güvenlik düzeltmeleri: `windows_watchdog` (`shell=True` kaldırıldı), `yara_engine` (`eval` yerine AST), `research` ve `chat_attachments` (`defusedxml`). Ayrıntı: [SECURITY_SCAN_REPORT.md](../SECURITY_SCAN_REPORT.md).
- Test düzeltmeleri: karar kartı sayısı 13→14, pencere genişliği testi `offscreen` platformunda atlanır.
- Belgeler: `INSTALL.md` eklendi, README güncellendi.

### Olay: toplu otomatik düzeltme betiği

`fix_bandit_issues.py` `ROOT.rglob("*.py")` ile **bütün klasörü** (`.venv`, `.tools`, `runtimes`, `_arsiv` dahil) gezdi. 19.063 dosyanın başına, özyinelemeli (kendini çağıran) bir `safe_extract` yardımcısı ekledi. `from __future__` satırlarını dosya başından uzaklaştırdığı için testlerin tamamı toplanamaz hale geldi. Ayrıca `shell=True` ifadelerini sildi, `hashlib.sha1` yerine `sha256` yazdı.

**Dersler**

1. Regex ile toplu kod değiştirme yapılmaz. Bandit bulguları tek tek, bağlamıyla incelenerek düzeltilir.
2. Otomasyon yalnızca git ile takip edilen proje dizinlerinde çalışmalı (`backend/app`, `desktop`, `tools`, `graphify`). `.venv`, `.tools`, `runtimes` her zaman hariç tutulmalı.
3. Toplu işlemden önce `git status` temiz olmalı, sonra `git diff --stat` ile kapsam kontrol edilmeli.

**Onarım**

- Takipli dosyalar `git checkout HEAD` ile geri alındı.
- Takipsiz dosyalardan eklenen blok birebir silindi (log: `fix_bandit_issues.log`).
- `.venv`: `*.dist-info/RECORD` sha256 özetleriyle doğrulandı, değişen 20 dosyalık 14 paket yeniden kuruldu.
- Python 3.12.10 standart kütüphanesi sağlam bir kurulumla karşılaştırıldı, 4 dosya geri yüklendi.

### Açık işler

| Konu | Not |
|---|---|
| `.tools` önbelleği | `RECORD` özeti yok, doğrulanamadı. Yeniden indirmek en güvenlisi. |
| `dist\` EXE'leri | Düzeltmelerden önce derlendi. Yeniden derle + yeniden imzala. |
| Gerçek kod imzalama sertifikası | Şu an kendinden imzalı geliştirici sertifikası kullanılıyor. |
| API imajı | `defusedxml` için `docker compose build --no-cache api` gerekir. |
| `file:` şeması | `tools/ab_benchmark_suite.py` ve `tools/benchmark-ollama.py` taban adres şemasını denetlemiyor (düşük risk). |
| `offscreen` yerleşim testi | Gerçek font ölçümü gerektirdiğinden CI'da atlanır. Windows'ta yerel çalıştırın. |
