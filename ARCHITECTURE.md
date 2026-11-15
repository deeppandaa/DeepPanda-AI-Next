# DeepPanda AI Next — mimari ve tamamlanma ağacı

Son gözden geçirme: 12 Kasım 2026. Bu belge mevcut kaynak ağacını, doğrulanmış
çalıştırma sınırlarını ve tek kuruculu temiz başlangıç hedefini birlikte tanımlar.
Plan; GitHub'a yayın, commit veya mevcut kullanıcı verilerini temizleme izni vermez.

## Mevcut mimari ağacı

```text
DeepPanda AI Next
├─ Windows kurulum ve başlatma
│  ├─ packaging/windows/DeepPanda-Setup.exe üretimi
│  ├─ Kullanıcı kapsamlı kurulum: %LOCALAPPDATA%\Programs\DeepPanda
│  ├─ Sabit SHA-256 ile doğrulanan Python 3.12.10 runtime
│  ├─ Qt launcher → run-desktop.ps1 → desktop.app
│  ├─ tools/deeppanda_doctor.py  Salt-okunur kurulum/servis denetimi
│  ├─ switch-compose-profile.ps1  Onaylı, volume-silmeden profil geçişi
│  ├─ tools/run-isolated-python.ps1  Salt-okunur kaynaklı, ağsız CLI konteyneri
│  ├─ tools/build_local_graph.py  Kaynak göndermeyen AST grafiği üretimi
│  └─ Windows kaldırma kaydı ve Başlat menüsü kısayolu
├─ İstemciler
│  ├─ desktop/       PySide6 kontrol merkezi; API ve yerel Windows araçlarına erişir
│  └─ frontend/      Nginx ile sunulan web istemcisi; yalnızca API'ye bağlanır
├─ API ve yetenekler
│  ├─ backend/app/   FastAPI uygulaması
│  └─ backend/app/plugins/
│     ├─ contracts.py + gateway.py  Sabit eklenti manifesti ve tek dispatch kapısı
│     ├─ *.py                         Yerel model, veri, iş, analiz ve entegrasyon eklentileri
│     ├─ workspace.py                 Sınırlı workspace dosya/komut aracı
│     └─ mcp_bridge.py                Yapılandırılmış harici MCP istemci köprüsü
├─ Yerel araç yürütme
│  ├─ Desktop tarafında onaylı Windows host araçları ve MCP oturumları
│  ├─ Python runner: Windows Job Object ile alt süreç ağacı ömrü sınırı
│  └─ Docker Compose: API, web (isteğe bağlı), Ollama, FreeLLMAPI,
│                     Redis, Qdrant ve SQLite yöneticisi (isteğe bağlı)
├─ Makineye / kullanıcıya ait durum
│  ├─ .env, .ai-next-cloud.env, .freellmapi.env ve MCP kimlik bilgileri
│  ├─ desktop/settings.ini ve proje araç ayarları
│  ├─ data/ içindeki SQLite, görevler, işler ve yedekler
│  ├─ .tools/ ve .venv/ içindeki indirilen araçlar ve Python paketleri
│  ├─ Docker named volume'larındaki veritabanları ve Ollama modelleri
│  └─ models/, runtimes/ ve kullanıcı projects/ içerikleri
└─ Test ve doğrulama
   ├─ backend/tests/ + desktop/tests/
   ├─ projects/<örnek>/test_*.py  Her örnek kendi çalışma dizininde çalıştırılır
   ├─ Docker Compose profil/sağlık kontrolleri
   └─ packaging/windows/ kurulum, hash ve payload kontrolleri
```

### Şu an kanıtlanmış paket sınırı

- Setup EXE, kaynak kodu, sabitlenmiş Python runtime'ını ve launcher'ı taşır;
  payload'a gizli `.env`, MCP ayarı, kullanıcı projeleri veya `data/` dosyaları
  konulmaz.
- Qt/Python bağımlılıkları kurulumda PyPI'den alınır. Docker Desktop/Engine,
  Docker image'ları, model ağırlıkları, hesaplar ve sağlayıcı anahtarları Setup
  EXE içinde değildir. Dolayısıyla mevcut EXE tek kurulum dosyasıdır, fakat tek
  başına çevrimdışı çalışan eksiksiz AI yığını değildir.
- `docker compose up` sabit `deeppanda-ai-next` projesini ve ona ait named
  volume'ları kullanır. Bu davranış mevcut verileri korumak içindir; temiz
  başlangıç bu volume'ları silerek yapılmamalıdır.
- Sistem sayfasındaki temiz profil geçişi `deeppanda-ai-clean` adlı ayrı Compose
  projesi/volume namespace'i kullanır. Aynı loopback portlarını paylaştığından
  geçişte diğer profil durdurulur; Compose `down` volume silme bayrağı olmadan
  çalışır. İlk kullanımda boş veri alanı açılır, sonraki geçişlerde bu alan
  korunur. Kaynak klasörü ve sağlayıcı ayarları profiller arasında ortaktır.
- Python runner'daki Job Object süreç ağacının yaşam döngüsünü sınırlar; tek
  başına dosya sistemi, ağ veya işletim sistemi izolasyonu sağlamaz. Bu nedenle
  onaysız veya güvenilmeyen kod için genel amaçlı sandbox olarak tanıtılmamalıdır.
- `tools/run-isolated-python.ps1`, hazır API imajında CLI projelerini ağsız,
  salt-okunur kaynak ağacı, salt-okunur root, düşürülmüş Linux yetkileri ve
  kaynak limitleriyle çalıştırır. Docker daemon/VM güven sınırıdır; bu da
  Windows Sandbox veya güçlü hypervisor ayrımının eşdeğeri değildir. Windows
  Sandbox bu makinede BIOS sanallaştırması kapalı olduğu için kullanılamıyor.
- `tools/build_local_graph.py`, kaynak metnini grafiğe kopyalamadan Python AST
  tanım ve import kenarlarını üretir. Bu yerel sorgu indeksi Graphify semantik
  topluluk analizi değildir ve Claude Code'a kaynak göndermez.
- "Güvenli/açığı yok" mutlak bir doğrulama sonucu değildir. Hedef; en az yetki,
  gizli bilgi sınırları, açık onay, doğrulanabilir paket ve test edilmiş geri
  dönüş davranışıdır.

## Hedef kurulum ve temiz başlangıç ağacı

```text
DeepPanda-Setup.exe
├─ Paket manifesti + SHA-256 doğrulama
├─ Kullanıcı kapsamlı uygulama dosyaları
│  ├─ Qt kontrol merkezi + backend/frontend kaynakları
│  ├─ Sabit Python runtime + lisans bildirimleri + doğrulanmış bağımlılıklar
│  └─ Doctor / tanılama / servis yönetimi aracı
├─ Ayrı kullanıcı profili
│  ├─ config/    sırlar ve yerel ayarlar; kurulum dosyalarından ayrı
│  ├─ data/      oturum, veritabanı ve kullanıcı projeleri
│  ├─ cache/     Python, MCP ve geçici indirmeler
│  └─ logs/      sır içermeyen, boyutu sınırlı tanılama
├─ İlk çalıştırma denetimi
│  ├─ Windows/Python/Qt/Docker/Compose/port/disk ön koşulları
│  ├─ Compose dosyası doğrulama ve ayarların gizli değerleri göstermeden kontrolü
│  ├─ Kullanıcı tarafından seçilen GPU veya açık CPU modu
│  └─ Model ve büyük container indirmeleri için ayrı onay
├─ Servis katmanı
│  ├─ Ayrı ve görünür Compose proje/veri namespace'i
│  ├─ Image'lar sabit sürüm/digest ile ve indirildikten sonra doğrulanır
│  └─ API, web ve isteğe bağlı yönetici için readiness/health kontrolleri
└─ Kaldırma / yeni profil
   ├─ Uygulama kaldırma, kullanıcı verisi ve Docker volume'larından ayrıdır
   ├─ "Temiz başlangıç" yeni boş profil/volume oluşturur; eskisini silmez
   └─ Yedekleme, reset ve eski veriyi silme ayrı, açıkça adlandırılmış işlemlerdir
```

### Güven sınırları

1. **Kurulum dosyaları:** imzalı veya hash'i doğrulanmış, değişmez uygulama
   içeriği; çalıştırma sırasında ayar/veri yazılmaz.
2. **Kullanıcı verisi:** uygulama ikilisinden ayrı; kaldırma ve yükseltme sırasında
   korunur. Hiçbir `clean` işlemi Docker volume'larını örtük olarak silmez.
3. **Sırlar:** pakete, log'a, tanılama raporuna veya model istemine alınmaz;
   yalnız gerekli alt sürece aktarılır ve görüntülemede maskelenir.
4. **Araçlar:** manifest/şema ile listelenir; eylem başına izin ve etki görünür.
   Dosya yazma, komut yürütme, ağ iletimi ve kalıcı sistem değişikliği onaylıdır.
5. **Servisler:** varsayılan olarak loopback adreslerine bağlanır. Docker daemon
   erişimi yüksek yetkili kabul edilir; basit bir uygulama sandbox'ı değildir.
6. **Harici MCP/bulut:** açıkça yapılandırılır; sağlayıcı hesabı ve kullanıcı
   anahtarı kurulumdan bağımsızdır. İsteğe bağlı entegrasyonlar kapalı/eksikse
   durum açıkça raporlanır.

## Geliştirme ve kabul ağacı

| Aşama | Çıktı | Kabul ölçütü |
|---|---|---|
| 0. Mimari envanter | Bu ağaç ve açık sınırlar | Kaynak, Compose, paket ve veri sınırları birbiriyle tutarlı; yayın yapılmaz |
| 1. Durum ayrımı | Kurulum, kullanıcı ayarı, veri ve önbellek için belirlenmiş yollar | Eski ayarlar kaybolmadan taşınabilir; sır içermeyen migration testi |
| 2. Doctor / ilk çalıştırma | Qt ve komut satırında ortak, salt-okunur ön kontrol | Eksik bağımlılığı doğru teşhis eder; sırları yazdırmaz; testlerde sahte Docker/HTTP |
| 3. Araç kataloğu ve izinler | Makinece okunabilir yetenek/izin kataloğu | UI/API aynı kaynaktan; her yazma/komut/ağ eylemi açık etki ve onay taşır |
| 4. Tek kuruculu paket | Tek Setup EXE ve sürümlü paket manifesti | Payload gizli veri içermez; doğrulanabilir; bağımlılık ve lisans bildirimi tam |
| 5. Temiz başlangıç | Mevcut kurulumdan ayrı, boş ve tekrar kurulabilir profil | Eski volume/veri korunur; servisler hazır; API/UI smoke testleri geçer |
| 6. Yayın hazırlığı | İmzalı/hash'li yerel artefakt ve kurulum belgeleri | Kullanıcı ayrıca isterse yayınlanır; bu çalışma sırasında otomatik push yok |

### Sıradaki iş sırası

1. Aşamaları bu belgeye göre uygularken mevcut test/örnek ve Docker çalışma
   durumunu koru; hiçbir gizli ayarı veya modeli inceleme çıktısına kopyalama.
2. Önce kurulumun yüklediği dosya yolu ile `desktop/settings.ini`, proje `.venv`,
   `data/` ve MCP önbelleği arasındaki sahiplik/taşıma kurallarını test et.
3. Doctor aracını mevcut Qt Sistem/diagnostics akışıyla birleştir; aynı iş için
   ikinci bir komut yüzeyi üretme.
4. Paketleme, servis imajlarını veya modelleri zorla gömmek yerine, kurulum
   manifestinde neyin dahil/harici olduğunu ve ilk çalıştırma indirmelerini
   açıkça belirtir. Tam çevrimdışı paket ayrı boyut/lisans kabulü gerektirir.
5. İzole kabul profilinde yükle → denetle → başlat → API/Qt doğrula → kaldır
   akışını çalıştır. Mevcut canlı profili reset testinde hedef olarak kullanma.
