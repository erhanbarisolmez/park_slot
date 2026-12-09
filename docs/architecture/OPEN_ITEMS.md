# OPEN_ITEMS.md — Açık işler, kararlar ve bekleyen doğrulamalar

> **Bu dosyanın amacı:** oturumlar arası kaybolan bağlamı kalıcı hale getirmek.
> Her oturum **bu dosyayı okuyarak başlar**; her iş biriminin sonunda (commit/PR
> öncesi) **bu dosya güncellenir** (bkz. her iki reponun `CLAUDE.md`'si).
> Kaynak: 2026-12-08 tarihli "SelfPark — Production Hazırlık İncelemesi" raporu
> (5 paralel araştırma + doğrudan kod incelemesi, `park_slot` + `selfpark-backend-v0-main`)
> + kullanıcının rapor sonrası verdiği kararlar + 2026-12-08'deki ikinci güncelleme turu
> (PR-D tamamlandı, bu dosyanın kendisi kararlarla senkronlandı).

---

## 1. Kabul edilen öncelik sırası (kullanıcı onayı, 2026-12-08)

**A → B → C → D → H → G → F → E → J → K → I → L → M → N**

Not: Bu sıra kullanıcı tarafından rapor sonrası verildi; aşağıdaki tablo bu
sırayla listelenmiştir (P0/P1/P2/P3 etiketleri referans amaçlı, fiili sıra
BU listedir).

| # | PR | Kapsam | Bağımlılık | Durum |
|---|---|---|---|---|
| 1 | PR-A | Twilio/Iyzico anahtar rotasyonu **ÖNCE**, ardından JWT anahtar rotasyonu + `.env.example` scrub (**öncelik düzeltmesi, 2026-12-08**: ilk sırada JWT değil Twilio/Iyzico) | Yok | **Açık** |
| 2 | PR-B | `passwordUpdate` IDOR fix (hedef=oturum kullanıcısı) | Yok | **Açık — zamanlama netleşti (2026-12-09): Kafka/Redis/geliştirme işi bitene kadar bekliyor, öncelik sırasındaki yerinde (2.) kalıyor.** |
| 3 | PR-C | DLQ ack-önce-publish-sonra race fix (`CentralEventConsumer.routeToDLQ`) | Yok | **Açık** |
| 4 | PR-D | ADR-016 `occupancy_version` DB sayacı (wall-clock'tan taşı) + `REPEATABLE_READ` + race testi + ADR doc senkronu | Yok | **TAMAMLANDI — merge edildi (selfpark-backend PR #32, 2026-12-08).** Code review'da (medium) bulunan 2 ek düzeltme de merge edildi: self-invocation'ın `REPEATABLE_READ`'i atlaması (`@Lazy self`), `upsertSlotLayout`'un no-op'ta version artırması (`anyWritten` kapısı). Canlıya deploy edildi, `/actuator/health` UP doğrulandı. |
| 5 | PR-H | Doküman hijyeni: ADR-013/014/015/016 başlıkları + NAMING_CONVENTIONS.md metrik örneği + GAP#14 satırı + bu dosya | Yok | **TAMAMLANDI** — ADR-016 kısmı ayrı bir doküman-only PR'da (park_slot PR #2) merge edildi; ADR-013/014/015/GAP#14/NAMING_CONVENTIONS/CLAUDE.md düzeltmeleri BU PR'da. |
| 6 | PR-G | Observability: ~7-8 eksik alert kuralı (DLQ, poison-pill, future-epoch, cache-stale, redis-down, kamera-tazeliği) | Yok, metriklerin çoğu zaten var | **Açık** |
| 7 | PR-F | Audit kolonları (`updatedAt`/`updatedBy`) User/ParkInfo + manager-atama endpoint'i | Yok | **Açık** |
| 8 | PR-E | Kafka/Redis/MQTT transport auth (SASL/TLS, requirepass, mTLS/ACL) | Dışarı açılmadan ÖNCE zorunlu | **Açık** |
| 9 | PR-J | Kafka RF=1→3 (PR #22'yi runbook'u izleyerek merge et) | Ayrı bakım penceresi | **TAMAMLANDI (2026-12-09)** — PR #22 merge edildi, runbook'un "Yol 1" adımlarıyla deploy edildi; deploy sırasında bulunan 2 ek sorun (port çakışması + `default.replication.factor`) PR #37'de düzeltildi. `kafka-topics --describe` RF=3/ISR=1,2,3 doğrulandı. |
| 10 | PR-K | MQTT tek-aktif-bridge lease (GAP#15) | PR-J'den sonra, `replicas>1`'den önce zorunlu | **Açık — 2026-12-09'da 3 alternatif (EMQX/HiveMQ native bridge, Kafka Connect MQTT source connector, mevcut ADR-014 alt-karar 3/Postgres lease) web araştırmasıyla karşılaştırıldı. Öneri: mevcut Postgres lease tasarımı (D) — diğer ikisi lisans kısıtlı (HiveMQ tamamen Enterprise, EMQX HA'da ücretli) ve her ikisi de backend'in `parkInfoId` DB-lookup'ını kaybediyor. Karar/uygulama onayı bekliyor.** |
| 11 | PR-I | GAP#23 ödeme/kilit idempotency-key + unique constraint | Yok | **Açık** |
| 12 | PR-L | Backend rollback runbook + zamanlanmış Postgres backup + Redis eviction policy | Yok | **Açık** |
| 13 | PR-M | GAP#25 füzyon→occupancy bağlantısı | Soru 2 CEVAPLANDI (aşağıda) — ürün kararı: evet, bağlanmalı | **Açık (uygulama bekliyor, karar netleşti)** |
| 14 | PR-N | KVKK plaka verisi saklama/silme politikası — Claude'un rolü: **teknik envantar üretmek** (hangi tablo/kolonda plaka/kullanıcı verisi saklanıyor, ne kadar süreyle, kim okuyabiliyor); **politika kararı hukuk/ürün sahipliğinde**, Claude karar vermez | Soru 4 CEVAPLANDI (aşağıda) | **Açık (teknik envanter dokümanı yazılmadı)** |
| 15 | — | **(YENİ, 2026-12-08) C1:** `CameraDetectionMqttHandler`/`CameraSlotChangedMqttHandler` Kafka'ya async publish ediyor ama `CompletableFuture`'ı beklemiyor — MQTT ack, Kafka send-success'e bağlı değil → publish başarısız olursa mesaj sessizce kaybolabiliyor. Öneri: PR-C (DLQ ack-önce/publish-sonra race) ile birleştirilip tek PR'da çözülmeli. | PR-C ile aynı hata sınıfı, aynı PR'da ele alınmalı | **Çözüldü ve canlıya deploy edildi (2026-12-09) — selfpark-backend PR #34 (`fix/c1-mqtt-ack-kafka-publish-confirm`), merge edildi + `docker compose up -d --build` ile deploy edildi, `/actuator/health` → `UP` doğrulandı. Manuel MQTT ack artık Kafka publish'in `CompletableFuture` sonucuna bağlı (16/16 yeni test geçti).** |
| 16 | — | **(YENİ, 2026-12-08) C2:** Schema Registry compatibility modu hiçbir yerde explicit set edilmemiş, Confluent'ın örtük BACKWARD varsayılanına bağımlı. | Yok | **Açık — küçük, öncelik sırasına eklenmedi. 2026-12-09'da kodla yeniden doğrulandı (tam repo taraması), hâlâ geçerli.** |
| 17 | — | **(YENİ, 2026-12-09) C3:** backend dokümanları (`README.md`, `ARCHITECTURE.md`, `docs/camera/README.md`, `docs/kafka/kafka-architecture-guide.md`) topic'i `cameraDetection.v0` diye anıyor, gerçek kod/config `v1` kullanıyor. | Yok | **Çözüldü (2026-12-09)** — selfpark-backend PR #38 ile düzeltildi (4 dosya, topic adı + DLQ adı + naming-convention tablosu), merge edildi. |
| 18 | — | **(YENİ, 2026-12-09) C4:** park_slot'un `Settings`'inde (`src/park_slot/settings.py:117-127`) `mqtt.*` alanları için env var override yok — broker adresi/port/auth sadece YAML'dan değiştirilebiliyor, k8s'te per-environment config için kısıtlama. | Yok | **Açık — küçük, `CONNECTIVITY_STATUS_REPORT_2026-12-09.md`'de bulundu** |
| 19 | — | **(YENİ, 2026-12-09) C5:** MQTT bağlantı durumu (`is_connected()`) hiçbir yerde `/health`/`/metrics`'e yansımıyor; `Outbox.pending_count()` (`outbox.py:164-168`) tanımlı ama hiçbir çağıran yok. | Yok | **Açık — küçük, `CONNECTIVITY_STATUS_REPORT_2026-12-09.md`'de bulundu** |
| 20 | — | **(YENİ, 2026-12-09 ikinci tur) C6 — kritik:** Backend'in MQTT bağlantısı `cleanSession=true` (`MqttConnectionConfig.java:40`) — PR#34'ün (C1) "ack'i Kafka publish başarısına bağla" korumasını taşıma katmanında deliyor: backend çöker/kopersa, ack'si bekletilmiş bir mesaj broker tarafından yeniden teslim edilmiyor (kalıcı oturum yok). | C1/PR#34 ile aynı hata sınıfı | **Açık — öncelik/kapsam kararı bekliyor (PR-C ile birleştirilsin mi, ayrı mı?)** |
| 21 | — | **(YENİ, 2026-12-09 ikinci tur) C7:** Edge, MQTT PUBACK'ini beklemeden (`mqtt_publisher.py:208-243,265-288`, sadece yerel `rc==0` kontrolü) outbox satırını "gönderildi" işaretliyor (`outbox.py:282-316`) — cihaz gerçek teslimden önce güç/ağ kaybederse mesaj kalıcı olarak kaybolabilir (sadece 300s periyodik snapshot ile telafi). | C6 ile aynı kayıp zincirinin edge tarafı | **Açık — öncelik/kapsam kararı bekliyor** |
| 22 | — | **(YENİ, 2026-12-09 ikinci tur) C8:** `ParkInfoController`'ın capacity/park-bilgisi düzenlemeleri `occupancy_version`'ı artırıyor ama `onParkInfoChanged` → `tryRefresh(..., wsDestination=null)` ile çağrıldığından WS'e hiç yayın gitmiyor (sadece cache güncelleniyor) — diğer 4 yazım yolunun tersine. Kendi kendini iyileştiriyor (sonraki slot olayı "gap" sanılıp resync tetikler) ama capacity değişikliği sonrası hiç slot olayı gelmezse client reconnect'e kadar öğrenmiyor. | Yok | **Açık — küçük bir kod değişikliğiyle düzeltilsin mi yoksa dokümante edilsin mi, karar bekliyor** |

### PR-B zamanlaması — ÇÖZÜLDÜ (2026-12-09, kullanıcıya doğrudan soruldu)

Kullanıcı bir mesajda "passwordUpdate hotfix'i ŞİMDİ yapılsın, ertelenmesin"
demişti (rapor sonrası karar belgesinde), ama hemen ardından gelen bir başka
mesajda tüm güvenlik/doküman işi ertelenmiş ve bu ikinci mesajın PR-B'yi de
kapsayıp kapsamadığı netleşmemişti. **2026-12-09'da doğrudan soruldu ve
cevaplandı: Kafka/Redis/geliştirme işi bitene kadar PR-B beklesin** —
öncelik sırasındaki yerinde (2.) kalıyor, şimdi ayrıca hızlandırılmıyor.

---

## 2. Açık sorular — CEVAPLANDI (kullanıcı kararı, 2026-12-08), bir daha SORULMASIN

1. **JWT/Twilio/Iyzico anahtar rotasyonu sırası** → Twilio/Iyzico ÖNCE, JWT
   SONRA (öncelik düzeltmesi — ilk raporlanan sıra ters tutulmuştu). PR-B ile
   birleştirilmiyor, ayrı PR (PR-A).
2. **GAP#25 — füzyon sonucu occupancy'ye yansımalı mı?** → EVET, bilinçli bir
   eksiklik değil, bağlanmalı (PR-M'nin kapsamı bu karardan geliyor).
3. **ADR-010'un kademeli eskalasyon sırası PR#32'de atlandı, eşik kanıtı yok** →
   **Geriye dönük kabul edildi.** Şimdi ayrıca ölçüm/kanıt istenmiyor.
4. **KVKK/plaka verisi saklama politikası sahibi kim?** → Teknik tespit/envanter
   **Claude'un işi** (PR-N), nihai politika kararı **hukuk/ürün sahipliğinde** —
   Claude bu kararı vermez, sadece malzemeyi hazırlar.
5. **`passwordUpdate` hotfix zamanlaması** → **ÇÖZÜLDÜ (2026-12-09)** —
   Kafka/Redis/geliştirme işi bitene kadar PR-B beklesin, bkz. yukarıdaki
   "PR-B zamanlaması" notu. Artık 5 sorunun hepsi kapandı.

---

## 2b. Açık sorular — 2026-12-09 ikinci tur, HENÜZ CEVAPLANMADI

1. **GAP#15 (PR-K) köprü mimarisi** → öneri D (Postgres lease, satır 10) —
   uygulamaya geçilsin mi?
2. **Misafir (girişsiz) WS erişimi** → REST'in `permitAll` listesi ile WS'in
   JWT-zorunlu kuralı arasındaki asimetri kasıtlı görünmüyor. 3 seçenek:
   (i) anonim CONNECT + kısıtlı SUBSCRIBE + rate-limit, (ii) REST'i de
   kapatmak, (iii) mevcut durumu bilinçli kabul etmek. Hangisi?
3. **C6 (satır 20, `cleanSession=true`) önceliği** → PR-C ile birleştirilsin
   mi, ayrı bir madde mi, hangi öncelikte?
4. **C8 (satır 22, ParkInfo capacity-WS boşluğu)** → küçük bir kod
   değişikliğiyle düzeltilsin mi yoksa şimdilik dokümante edilsin mi?
5. **Uçtan uca gecikme SLO hedefi** → önerilen p95 &lt;8s kabul mü, farklı
   bir sayı mı? (bugünkü koddan ölçülemez, bu bir hedef — bkz. C6/C7'nin
   çözümü + edge-time'ın tele taşınması önkoşul.)
6. **Twilio/Iyzico anahtar yenileme tarihi** → PR-A'nın içine JWT ile
   birlikte gömülü, ayrı/tarihli bir satır yok. Tarih kullanıcı tarafından
   mı verilecek, yoksa genel "kullanıcı aksiyonu bekliyor" olarak mı kalsın?

Kaynak: `selfpark-backend-v0-main/docs/CONNECTIVITY_STATUS_REPORT_2026-12-09.md`
§7 ve canlı sayfa https://claude.ai/artifact/FbqdmikV4hFJAeB6DvgCTx §7
("Bekleyen kararlar").

---

## 3. Zaten çözülmüş / kapanmış maddeler (bir daha SORULMASIN)

- Edge NTP/clock-skew sağlık kontrolü — `park_slot/src/park_slot/services/ntp_check.py`, fail-safe pause mekanizması var.
- Kamera sahiplik kontrolü (`isOwnedByCallingCamera`) — backend'in 3 yazım yolunun (processDetection/applySlotChange/upsertSlotLayout) hepsinde uygulanıyor.
- `OccupancySocketNotifier`'ın AFTER_COMMIT listener'larında hata sızıntısı yok — her ikisi de `catch (Exception e)` ile sarılı (DataAccessException değil, genel Exception).
- `ParkInfoController.add` zaten `hasAnyRole('ADMIN')` — MANAGER park oluşturamıyor, ürün kararı gerekmiyor.
- GAP#26 (olay zamanı/yayın zamanı tutarsızlığı) zaten `ARCHITECTURE_GAP_ANALYSIS.md` madde 26'da resmi kayıtlı (P3, açık) — yeniden "kayıp" olarak raporlanmasın.
- A6 (Redis kesintisinde fail-open) gerçek Testcontainers Redis durdurmayla test edilmiş (`WsFanoutRedisOutageIntegrationTest`), mock değil.
- **ADR-016'nın "madde 1" eksiği (version'ın wall-clock'tan DB sayacına taşınması)** — selfpark-backend PR #32 ile TAMAMLANDI/merge edildi, canlıya deploy edildi (2026-12-08). ADR dokümanı (park_slot PR #2) ve bu dosya (PR-D satırı) senkronlandı.
- ADR-013/ADR-015/GAP#14 satırlarının "henüz uygulanmadı" diyen bayat başlıkları — bu PR'da düzeltildi (bkz. bölüm 4).
- **`CURRENT_STATE.md`'nin tam yeniden doğrulaması (2026-12-08):** 5 paralel taramayla her bölüm güncel koda karşı kontrol edildi; §2 (uçtan uca akış), §4 (SQLite/outbox — TAMAMEN YANLIŞ çıktı), §6 (anomaly_detection bağlantısı), §7 (MQTT altyapısı, 2 satır), §10 (FREE↔OCCUPIED bildirimi — TAMAMEN YANLIŞ çıktı), §11 (veri sahipliği) güncellendi; orijinal metin silinmedi, altına tarihli "Güncelleme" blokları eklendi. Tam konsolide özet: `selfpark-backend-v0-main/docs/STATUS_REPORT_2026-12-08.md`.
- **`selfpark.mqtt.cameraDetection.v1` tüketim durumu (2026-12-09 doğrulandı):** 2026-12-08 turunda UNKNOWN/NEEDS VERIFICATION olarak işaretlenmişti. 2 Explore agent'ıyla (backend + park_slot) hedefli yeniden doğrulamada çözüldü — topic Kafka Streams ile değil ama `CentralEventConsumer`'ın generic `@KafkaListener`'ı → `CameraSlotChangeConsumer` → `ParkOccupancyService.processDetection` zinciriyle gerçekten tüketiliyor (ADR-006 tam-snapshot yolu), write-only/dead topic değil. `CURRENT_STATE.md` §2/§5 ve `UNKNOWN / NEEDS VERIFICATION` listesi güncellendi.
- **Kafka RF=1→3 (GAP #8, PR #22)** — merge edildi, runbook'un "Yol 1" adımları (local dev, Kafka event geçmişi sıfırlandı, Postgres etkilenmedi) uygulanarak deploy edildi (2026-12-09). Deploy'u gerçekten uygularken 2 ek gerçek sorun bulundu ve PR #37'de düzeltildi: (1) `kafka-broker-2`'nin host portu `alertmanager` ile çakışıyordu, (2) hiçbir broker'da `default.replication.factor` set edilmemişti — Kafka Streams'in kendi dahili repartition/changelog topic'leri (KafkaTopicRegistry'den geçmeyen) bu nedenle RF=1'de kalıp broker-seviyesi `min.insync.replicas=2` ile çakışıyor, her yazımı kalıcı `NOT_ENOUGH_REPLICAS` ile tıkıyordu (anomaly_detection'ın TÜM Kafka Streams topolojileri etkileniyordu). Düzeltme sonrası doğrulandı: `kafka-topics --describe` RF=3/ISR=1,2,3, `/actuator/health` UP.
- **anomaly_detection'daki boş ML iskeletleri (`ml/`, `ml_based/`, `rule_based/` — Isolation Forest/One-Class SVM/Mahalanobis gibi metodlar şu an "Phase 5'te yapılacak" yorumuyla 0/false dönen stub) — kapsam kararı verildi (2026-12-09):** **P3, ayrı bir karar olarak bırakıldı.** Gerçek ML mühendisliği işi (veri etiketleme, model seçimi/değerlendirme) bu mimari turunun (Kafka/Redis/WS pozisyonlama + cross-domain korelasyon altyapısı) ön koşulu değil — kod yazılmadı, roadmap'e not düşüldü. Not: bu, kamera-özel `CameraSlotHealthAnomalyDetector`/`PhysicalSlotGroupFusionDetector` (eşik-tabanlı, zaten implemente ve merge edilmiş) ile aynı şey değil — kilit/sensör/ödeme domain'lerindeki genel ML iskeletleri hakkında.

---

## 4. Dokümanlar arası çelişkiler

1. ADR-013/014/015 başlıkları "henüz uygulanmadı" diyordu, GAP tablosu/PR'lar merge edildiğini gösteriyordu — **düzeltildi** (bu PR).
2. GAP#14 tablo satırı PR#23'ün merge durumuyla çelişiyordu — **düzeltildi** (bu PR).
3. **ADR-010 vs ADR-016/PR#32** (eskalasyon sırası atlandı, eşik kanıtı yok) — **ÇÖZÜLDÜ**: kullanıcı geriye dönük kabul etti (bkz. bölüm 2, soru 3).
4. NAMING_CONVENTIONS.md'nin örnek metriği (`ws_fanout_redis_publish_failed_total`) kodda yoktu — **düzeltildi** (bu PR).
5. Görevin kendi varsayımı ("ANPR/KVKK muhtemelen non-issue") kodla çelişiyordu (gerçek plaka+kullanıcı verisi saklanıyor) — **sahiplik netleşti** (bkz. bölüm 2, soru 4), teknik envanter dokümanı (PR-N) hâlâ yazılmadı.
6. **(YENİ, 2026-12-09) C3 — backend dokümanları `cameraDetection.v0` diyor, kod `v1` kullanıyor:** `README.md:185,240`, `ARCHITECTURE.md:39,535,600,602`, `docs/camera/README.md`, `docs/kafka/kafka-architecture-guide.md:764,1498` hâlâ `v0` referanslıydı; gerçek kod/config (`application.yml:252`, `TopicKey.java`, `CameraDetectionEventConverter.java:25`, tüm testler) `v1` kullanıyor — **düzeltildi (selfpark-backend PR #38, 2026-12-09, merge edildi)**.
7. **(YENİ, 2026-12-09 ikinci tur) ADR-014 alt-karar 1 / GAP#8 ve ADR-016 / GAP#24'ün bayat "henüz uygulanmadı"/"merge edilmedi" başlıkları:** PR#22 ve PR#32 gerçekte merge+deploy edilmişti ama `ADR_DOCUMENTS.md` ve `ARCHITECTURE_GAP_ANALYSIS.md`'deki durum notları bunu yansıtmıyordu (2026-12-08'deki PR-H hijyen turu, PR#32 merge olmadan ÖNCE çalışmıştı, geri dönüp düzeltilmemişti) — **bu PR'da düzeltildi**.
8. **(YENİ, 2026-12-09 ikinci tur) `IMPLEMENTATION_ROADMAP.md:36` yanıltıcı "prod'a dağıtıldı (CI→ghcr→ArgoCD)" iddiası:** backend hiçbir zaman gerçek bir ArgoCD/k8s production'a gitmedi, her zaman `docker compose up -d --build` — aynı dosyanın 67. satırı bunu doğru söylüyor, dosya kendi içinde çelişiyordu — **bu PR'da düzeltildi**.
9. **(YENİ, 2026-12-09 ikinci tur) `ParkOccupancyDTO.java` javadoc'u** hâlâ eski wall-clock tasarımını anlatıyordu (gerçek tasarım: DB-persisted sayaç, ADR-016/PR#32) — **düzeltildi (selfpark-backend PR #41, yorum-only)**.
10. **İsim çakışması uyarısı (düzeltilmedi, sadece not):** Bu dosyanın "PR-C" etiketi (satır 25, DLQ race) ile Kasım ayındaki tamamen farklı, zaten merge olmuş "PR (c): enforce geçişi + JSONB kaldırma" (selfpark-backend #6, epoch/seq serisi) aynı harfi paylaşıyor — karışıklık riski, gelecekte yeniden adlandırma düşünülebilir.

---

## 5. Kaynak

Bu dosyanın tam gerekçesi/kanıtları (file:line) için 2026-12-08 tarihli oturumun tam raporuna bakın (bu oturumda chat içinde üretildi, henüz ayrı bir arşiv dosyası yok — gelecekte bu dosyaya taşınabilir). PR-D'nin tamamlanma detayları için: `selfpark-backend` PR #32 (commit mesajı + testler) ve park_slot PR #2 (ADR-016 doküman senkronu).

**2026-12-09 ek tur:** C1'in canlı deploy durumu (PR #34) ve `cameraDetection.v1`
tüketim sorusu, 2 paralel Explore agent'ıyla (biri backend, biri park_slot
kod sapması kontrolü) hedefli olarak yeniden doğrulandı — yeni bulgular bu
dosyaya ve `CURRENT_STATE.md`'ye işlendi, `selfpark-backend-v0-main/docs/STATUS_REPORT_2026-12-08.md`'ye de ayrı bir güncelleme bloğu eklendi (PR #36).

**2026-12-09 bağlantı turu:** park_slot (edge MQTT), Kafka, Redis ve
WebSocket/STOMP istemcilerinin bağlantı/dayanıklılık durumu 4 paralel kod
incelemesi + canlı sistem doğrulamasıyla ayrıca tarandı — tam rapor
`selfpark-backend-v0-main/docs/CONNECTIVITY_STATUS_REPORT_2026-12-09.md`
(PR #40). Sonuç: PR-E'nin kapsadığı 3 alt-madde (Kafka/Redis/MQTT auth-TLS
yokluğu) ve PR-L (Redis eviction policy) somut kanıtla yeniden doğrulandı,
değişmemiş; C4/C5 yeni bulundu (satır 18-19).

**2026-12-09 ikinci tur (aynı gün, kullanıcının 9 soru başlıklı görevi):**
5 paralel kod incelemesi (biri web araştırmalı) ile backend MQTT ack/kayıp
zinciri, GAP#15 köprü alternatifleri, edge LWT/gecikme, mobil sözleşme
`occupancy_version` denetimi, Kafka RF=3/Redis bellek düzeltmesi, güvenlik
PR durumu (PR-A/B/C hiçbiri gerçek PR değil, `application.yml:366`'da
git'e commit edilmiş JWT secret default'u bulundu) ve doküman tutarlılığı
yanıtlandı. Tam rapor:
`selfpark-backend-v0-main/docs/CONNECTIVITY_STATUS_REPORT_2026-12-09.md` §7
(PR #41) ve canlı sayfa https://claude.ai/artifact/FbqdmikV4hFJAeB6DvgCTx.
Yeni bulgular C6/C7/C8 (satır 20-22) ve §2b'deki 6 açık soru bu turdan geldi;
ADR/GAP doküman düzeltmeleri bölüm 4, madde 7-9'da.
