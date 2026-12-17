# ADR_DOCUMENTS.md — Mimari Karar Kayıtları

> Dayanak: [CURRENT_STATE.md](./CURRENT_STATE.md), [ARCHITECTURE_GAP_ANALYSIS.md](./ARCHITECTURE_GAP_ANALYSIS.md), [ARCHITECTURE_OPTIONS.md](./ARCHITECTURE_OPTIONS.md). Diyagramlar [TARGET_ARCHITECTURE.md](./TARGET_ARCHITECTURE.md)'de.

---

## ADR-001: Delta vs Snapshot Event Modeli

**Context:** Mevcut `CameraDetectionEvent` her zaman kameranın TÜM slotlarının o anki durumunu taşıyor (snapshot), sadece değişiklikte tetikleniyor. FREE→OCCUPIED/EMPTY→OCCUPIED geçişi event'in içinde temsil edilmiyor (CURRENT_STATE §10).

**Problem:** İş değeri yüksek senaryolar (bir slotun ne zaman/hangi yönde değiştiğini bilmek — örn. uyarı/rezervasyon ihlali tespiti) mevcut modelle üretilemiyor; tüketici taraf (bugün hiç yok, ADR-006 ile eklenecek) her iki ardışık event'i kendi tutup diff almak zorunda kalır, bu da backend'de zaten var olan state'in gereksiz tekrarı olur.

**Options:**
1. Mevcut snapshot modelini koru.
2. Sadece delta'ya geç (previousStatus/currentStatus, tek slot).
3. Delta (normal akış) + Snapshot (yalnızca senkronizasyon amaçlı) — ayrı Avro record, ayrı topic.

**Decision:** Seçenek 3. Normal akışta delta event (`CameraSlotChanged`: `parkInfoId, slotId, previousStatus, currentStatus, version, timestamp, correlationId`), snapshot (`CameraSlotSnapshot`: mevcut `CameraDetectionEvent`'e yakın, tüm kamera durumu) yalnızca ilk bağlantı/restart/periyodik reconciliation için (bkz. ADR-008).

**Trade-offs:** İki event tipinin birlikte bakımı ek karmaşıklık getirir; buna karşılık event boyutu küçülür, geçiş semantiği event'in kendisinde taşınır, reconciliation ayrı ve nadir bir yola indirgenir.

**Consequences:** `CameraDetectionEvent.avsc` yerine iki yeni Avro record gerekir (yeni topic'ler — mevcut v0→v1 refleksiyle tutarlı bir versiyonlama). Backend tarafında delta ve snapshot için ayrı consumer mantığı gerekir (ADR-006 ile aynı consumer'ın iki alt-dalı olabilir).

**Rejected Alternatives:** Seçenek 2 (sadece delta) reddedildi çünkü reconnect/restart/drift senaryolarında (ARCHITECTURE_GAP_ANALYSIS §2: "edge uzun süre offline kalır") delta'lar tek başına yetersiz kalır — kaçırılan bir delta telafi edilemez, snapshot bu riski düşük karmaşıklıkla kapatıyor.

---

## ADR-002: ROI ID vs Kalıcı Slot ID

**Context:** Edge'de `SlotDefinition.id` zaten kalıcı bir kimlik olarak tasarlanmış (ROI index ile aynı, ama id'ler ardışık değil — silinenlerden boşluk kalıyor, CURRENT_STATE §8). Backend'de ise slot anahtarı `{cameraCode}-{slotId}` string'i; kamera değişince (örn. fiziksel kamera değişimi) bu anahtar kopuyor, eski kayıt backend'de temizlenmeden orphan kalıyor (GAP #4).

**Problem:** Slot kimliği, onu üreten kamera donanımına bağımlı — oysa fiziksel park slotu kameradan bağımsız, kalıcı bir iş varlığı.

**Options:**
1. Mevcut haliyle bırak (`{cameraCode}-{slotId}`).
2. Edge'de ayrı bir ROI ID daha tanımla (slot ID'den bağımsız).
3. Backend'de kalıcı `parkSlotId` + ayrı kamera↔slot eşleme kaydı (park-bazlı merkezi mapping).

**Decision:** Seçenek 3. Edge'deki `SlotDefinition.id` değişmez (zaten doğru). Backend'de slot anahtarı artık `{cameraCode}-{slotId}` yerine, ilk kayıtta üretilen kalıcı bir `parkSlotId` olur; hangi kameranın şu an o slotu izlediği ayrı, güncellenebilir bir alanda (`SlotStateDTO.cameraCode` zaten var — sadece anahtar olarak kullanılmaktan çıkarılır, salt bilgi alanına indirgenir) tutulur.

**Trade-offs:** Backend'de mevcut `Map<String, SlotStateDTO>` anahtarlama stratejisinin değişmesi gerekir (küçük, lokalize bir değişiklik — yeni tablo/servis gerekmez). Buna karşılık kamera değişiminde slot geçmişi/kimliği korunur, orphan birikmez.

**Consequences:** `tools/register_slot_layout.py` ve `ParkOccupancyManager.processDetection`'ın anahtar üretim mantığı güncellenmeli; ROI/slot config şemasına bir `version`/`updated_at` alanı eklenmesi de bu ADR kapsamında ele alınmalı (GAP #10).

**Rejected Alternatives:** Seçenek 2 reddedildi — edge'de ROI index zaten kalıcı kimlik olarak davranıyor (CURRENT_STATE §8, id'lerin ardışık olmaması bunu kanıtlıyor), ayrı bir roiId eklemek kanıtlanmamış bir ihtiyaca karmaşıklık eklemek olurdu.

> **Status update (2026-11-24 doğrulama turu):** Backend'de `24ab3ad` commit'i bu ADR'nin yönüne kısmi bir adım attı — `ParkSlotOccupancy`'ye `lastCameraId`/`lastCameraCode` eklendi, entity yorumunda slot key'i kavramsal olarak "bare slotIndex" diye yeniden tanımlandı. Ama asıl karar (Seçenek 3 — kalıcı `parkSlotId` + key'in kamera koduna bağımlılıktan ayrılması) **henüz uygulanmadı**: `ParkOccupancyManager.processDetection` hâlâ edge'den gelen ham, kamera-koduna-bağımlı string'i (`{cameraCode}-{slotId}`) doğrudan key olarak kullanıyor (stripping/normalizasyon yok), edge de hâlâ bu formatı gönderiyor. ADR hâlâ **kabul edilmiş ama uygulanmamış** durumda.
>
> **Status update (2026-11-27): Tamamen uygulandı ve kapatıldı — yukarıdaki
> not artık geçersiz.** Seçenek 3, Aşama 3'te uygulandı: `camera_slot_identity`
> tablosu (`(camera_id, raw_slot_key) → parkSlotId`) + `SlotIdentityResolver`
> (auto-mint + manuel `explicitParkSlotId` carryover) + kalıcı `parkSlotId`
> artık `park_slot_state`'in gerçek anahtarı (`ParkOccupancyManager.
> processDetection/applySlotChange/upsertSlotLayout`, hepsi
> `slotIdentityResolver.resolve(...)` üzerinden). Geriye kalan tek gerçek
> açık: operatör bir kamera donanımı değişiminde `explicitParkSlotId`
> carryover'ını KULLANMAZSA, eski kameraya ait satır sonsuza kadar orphan
> kalıyordu (GAP #4'ün asıl kalan yarısı). Bu, aynı gün ayrı bir PR'da
> (selfpark-backend PR #7, `2698ac0`) kapatıldı: günlük
> `OrphanCameraSlotCleanupScheduler` (varsayılan 48h sessizlik eşiği) uzun
> süre sessiz kalan ACTIVE kameraların orphan `camera_slot_identity`/
> `park_slot_state` satırlarını temizliyor, kamerayı `INACTIVE` işaretliyor;
> `ParkOccupancyManager.touchCameraLiveness` kamera yeniden rapor ederse
> bunu self-healing olarak `ACTIVE`'e geri alıyor. **GAP #4 artık tam
> anlamıyla kapalı.**

---

## ADR-003: Edge State Ownership

**Context:** Bugün fiilen Edge `StateStore` tek "onaylı" state hesaplayıcısı (hysteresis/occlusion/override mantığı orada), ama bu hiçbir yerde açıkça "otorite" olarak tanımlanmamış; backend `ParkSlotOccupancy` kendi başına hiçbir doğrulama yapmadan gelen değeri yazıyor.

**Problem:** Edge ile backend arasında bir tutarsızlık (örn. gecikmeli/sıra dışı mesaj) oluşursa, hangi tarafın "doğru" kabul edileceği kod tarafından tanımlı değil.

**Options:**
1. Backend'i otorite yap (edge sadece ham veri gönderir, onay backend'de).
2. Edge'i otorite yap, backend yalnızca projeksiyon/cache.
3. İkisi eşit, "son yazan kazanır".

**Decision:** Seçenek 2. Edge StateStore state'in tek otoritesi; backend `ParkSlotOccupancy` bunun bir projeksiyonu/cache'idir. Çakışma durumunda (örn. snapshot reconciliation) her zaman edge'in gönderdiği değer esas alınır.

**Trade-offs:** Backend'in kendi başına "akıllı" bir doğrulama/düzeltme yapmaması, hataların edge'de düzeltilmesini gerektirir — ama bu zaten mevcut davranış (backend hiçbir zaman hysteresis uygulamıyor), sadece netleştiriliyor.

**Consequences:** ADR-008 (reconciliation) bu kararın doğrudan uygulamasıdır: snapshot event'i backend projeksiyonunun üzerine koşulsuz yazar.

**Rejected Alternatives:** Seçenek 1 (backend otorite) reddedildi — hysteresis/occlusion/confidence mantığının backend'e taşınması büyük bir yeniden yapılandırma gerektirir ve "mevcut sistemi koru" ilkesini çiğner. Seçenek 3 ("son yazan kazanır") reddedildi — ağ gecikmesi/sıra dışı mesajlarda öngörülemez davranışa yol açar (GAP tablosu, "eski event gelir" senaryosu).

---

## ADR-004: SQLite Transactional Outbox

**Context:** Kullanıcının başlangıç hipotezinin aksine, edge'de hiçbir SQLite/outbox mevcut değil (CURRENT_STATE §4). `MqttPublisher` best-effort'tur ve aktif bir hata (`_last_payload` optimistic update) sessiz veri kaybına yol açabiliyor.

**Problem:** Edge'den backend'e giden tek kanal (MQTT) güvenilmez; süreç yeniden başlarsa veya broker'a erişilemezse, o andaki state değişikliği hiçbir yerde kalıcı olmuyor.

**Options:**
1. Mevcut best-effort publish'i koru, sadece `_last_payload` bug'ını düzelt.
2. SQLite tabanlı outbox ekle (WAL mode, state update + outbox insert aynı transaction'da).
3. PostgreSQL'e geçiş (edge'de ayrı bir DB server).

**Decision:** Seçenek 2. Tek dosya SQLite, WAL mode, şema:
```sql
CREATE TABLE slot_state (slot_id INTEGER PRIMARY KEY, status TEXT, confidence REAL, updated_at INTEGER);
CREATE TABLE outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, slot_id INTEGER, status TEXT, prev_status TEXT,
                      version INTEGER, created_at INTEGER, sent_at INTEGER NULL, attempt_count INTEGER DEFAULT 0);
```
`StateStore._notify` tetiklendiğinde, `slot_state` UPDATE'i ve `outbox` INSERT'i **tek transaction'da** (`BEGIN...COMMIT`) yapılır. Ayrı bir poller thread `sent_at IS NULL` kayıtları MQTT'ye gönderir, ACK/başarı sonrası `sent_at`'i işaretler.

**Trade-offs:** SQLite tek-writer modelidir — [sqlite.org/isolation.html](https://sqlite.org/isolation.html) "yalnızca bir yazıcı aktif olabilir" der; bu edge'in zaten tek-process/tek-thread-yazan yapısına birebir uyuyor, ek bir kısıtlama getirmiyor. WAL mode'da dayanıklılık `PRAGMA synchronous` ayarına bağlı — [sqlite.org/wal.html](https://www.sqlite.org/wal.html) NORMAL modda her commit'te senkron disk yazımı yapılmadığını belirtiyor; gerçek crash-dayanıklılığı için `synchronous=FULL` (veya en azından NORMAL + WAL'ın kendi garantileri, process crash'e karşı yeterli ama OS/disk çökmesine karşı değil) seçilmeli.

**Consequences:** Yeni bir bağımlılık yok (Python'un stdlib `sqlite3` modülü yeterli). Disk I/O, mevcut düşük event hacminde (ARCHITECTURE_OPTIONS §6) önemsiz. Outbox büyümesi için basit bir temizlik politikası gerekir (örn. `sent_at IS NOT NULL AND created_at < now()-7d` olanları sil).

**Rejected Alternatives:** Seçenek 3 (PostgreSQL) reddedildi — somut bir ihtiyaç (çoklu-yazıcı, uzak erişim, büyük veri hacmi) kanıtlanmadı; "gereksiz teknoloji ekleme" ilkesine aykırı olurdu. Seçenek 1 (sadece bug fix) tek başına yetersiz — process restart'ta hâlâ hiçbir kurtarma yok.

---

## ADR-005: Kafka Partition Key

**Context:** Mevcut partition key `cameraCode` (CURRENT_STATE §5). Bugün zararsız çünkü hiç tüketen yok, ama ADR-006 ile bir consumer eklenince sıralama garantisi önem kazanıyor.

**Problem:** Bir parkın birden fazla kamerası olabildiği için (`ParkingCamera.parkInfo` @ManyToOne), `cameraCode` key'i yalnızca kamera-içi sıralamayı garanti ediyor; park-bazlı sıralı okuma garantisi yok.

**Options:**
1. `cameraCode` (mevcut).
2. `parkInfoId`.
3. `parkInfoId:slotId`.

**Decision:** Seçenek 3. Aynı slotun tüm event'leri (delta + snapshot'taki ilgili kayıt) her zaman aynı partition'a düşer, bu da ADR-001'deki version-bazlı sıra kontrolünü (ADR-003/ordering) partition içinde garanti eder.

**Trade-offs:** `parkInfoId` tek başına da kabul edilebilir bir seçenek olurdu (daha az partition çeşitliliği, consumer paralelliği için daha kaba taneli) ama slot-bazlı anahtar, "eski event yeni state'in üzerine yazmasın" kuralının (GAP tablosu) partition içinde natural sırayla desteklenmesini sağlıyor.

**Consequences:** `CameraDetectionEventPublisherService`/yeni delta-publisher'ın key üretimi `cameraCode` yerine `parkInfoId + ":" + slotId` olmalı. Partition sayısı, büyük ölçekte (ARCHITECTURE_OPTIONS §6, 100-1000 otopark) consumer paralelliğini belirleyeceği için topic oluşturulurken gözden geçirilmeli.

**Rejected Alternatives:** Seçenek 1 (mevcut `cameraCode`) reddedildi — park-bazlı tutarlılık garantisi vermiyor. Seçenek 2 (`parkInfoId`) kabul edilebilir ama slot-bazlı anahtar daha güçlü garanti verdiği ve ek maliyeti olmadığı için tercih edilmedi.

---

## ADR-006: Local vs Central WebSocket (Kafka Consumer Tetikli Merkezi Yayın)

**Context:** Bugün merkezi WebSocket yayını, `CameraDetectionMqttHandler` içinde Kafka'yı atlayarak senkron yapılıyor; Kafka topic'i hiç tüketilmiyor (GAP #2, #3). Edge'de ayrıca bağımsız bir yerel WebSocket (`api/ws.py`) zaten var ve doğru çalışıyor.

**Problem:** Mevcut merkezi dağıtım, backend'in tek instance olduğu varsayımına kilitli; Kafka'nın "durable event backbone" olma amacı fiilen gerçekleşmiyor.

**Options:**
1. Mevcut haliyle bırak (handler-içi senkron WS broadcast).
2. Backend içinde bir `@KafkaListener` ekleyip WS yayınını oraya taşı (aynı Spring Boot uygulaması, ayrı Gateway değil).
3. Ayrı bir WebSocket Gateway servisi kur.

**Decision:** Seçenek 2. `CameraDetectionMqttHandler` artık yalnızca MQTT→Kafka publish yapar (ADR-001'deki delta/snapshot event'lerini üretir); yeni bir `@KafkaListener` (`CameraSlotChangeConsumer`) bu event'leri tüketip `ParkOccupancyManager`'ın mevcut DB-yazım mantığını çağırır ve `SimpMessagingTemplate` ile WS'e yayınlar. Edge'deki yerel WebSocket (`api/ws.py`) **değişmeden** korunur.

**Trade-offs:** Bu, Kafka'yı gerçek kritik yola sokar — Kafka erişilemezse merkezi WS güncellemesi de gecikir (bugün bu bağımlılık yok, Kafka publish best-effort ve WS ondan bağımsız). Karşılığında Kafka fiilen "omurga" olur ve çoklu-instance'a geçişin önkoşulu kurulmuş olur.

**Consequences:** Tek instance'da davranış kullanıcı açısından neredeyse aynı kalır (ek bir Kafka round-trip kadar gecikme). Çoklu instance'a geçildiğinde her instance kendi consumer'ından okuyup kendi WS session'larına yayın yapabilir — tam fan-out için Redis (ADR-007) hâlâ gerekebilir ama bu adım olmadan Redis'in bir anlamı olmazdı.

**Rejected Alternatives:** Seçenek 3 (ayrı Gateway) reddedildi — mevcut Spring Boot WS altyapısı (`SimpMessagingTemplate`, zaten test edilmiş) yeterliyken yeni bir servis eklemek "en az karmaşıklık" ilkesine aykırı; kullanıcının "gereksiz servis oluşturma" talimatına da aykırı olurdu.

---

## ADR-007: Redis Kullanım Kararı

**Context:** Kullanıcının başlangıç hipotezi "Kafka → Consumer → Redis → WebSocket" zincirini varsayıyordu; araştırma Redis'in bu akışta **hiç kullanılmadığını** doğruladı (CURRENT_STATE §5, §9).

**Problem:** Redis gerçekten gerekli mi, yoksa önceden eklenmiş bir karmaşıklık mı olurdu?

**Options:**
1. Şimdi Redis Pub/Sub ekle (ADR-006 ile birlikte).
2. Redis'i hiç ekleme, yalnızca tek-instance Kafka Consumer→WS (ADR-006) ile yetin.
3. Çoklu-instance ihtiyacı kanıtlandığında ekle.

**Decision:** Seçenek 3. Bugün backend tek instance (docker-compose'da gözlemlendi) — Redis'in çözeceği problem (WS session'ların instance'lar arası fan-out'u) henüz yok. ADR-006 tamamlanıp gerçek bir yatay ölçekleme ihtiyacı (ARCHITECTURE_OPTIONS §6, ~100+ otopark ölçeği) ortaya çıktığında Redis Pub/Sub eklenir.

**Trade-offs:** Redis Pub/Sub **kalıcı mesajlaşma sağlamaz** — bir subscriber o an bağlı değilse mesaj kaybolur; bu yüzden Kafka'nın yerine asla geçmez, sadece WS instance'lar arası anlık fan-out katmanı olarak konumlanır.

**Consequences:** Bugün hiçbir aksiyon yok. İleride eklenirse: her backend instance Kafka consumer'ından okur → Redis'e publish eder → her instance kendi Redis subscription'ından okuyup yalnızca kendi bağlı WS session'larına dağıtır (yetki filtresi — "bir client yalnızca yetkili olduğu parkın event'lerini almalı" — bu filtre zaten `/topic/parkOccupancy/{parkInfoId}` kanal ayrımıyla kısmen var, STOMP subscription yetkilendirmesi ayrıca denetlenmeli).

**Rejected Alternatives:** Seçenek 1 (şimdiden ekle) reddedildi — kanıtlanmamış ihtiyaca göre teknoloji eklememe ilkesine aykırı, operasyonel yük ekler (izleme, HA, bir bileşen daha).

---

## ADR-008: Reconciliation Stratejisi

**Context:** Bugün hiçbir reconciliation mekanizması yok — edge uzun süre offline kaldığında veya restart olduğunda (CURRENT_STATE §3, "Restart sonrası state"), hiçbir telafi/senkronizasyon adımı yok.

**Problem:** Edge (otorite, ADR-003) ile backend (projeksiyon) arasında zamanla drift oluşabilir; bunu düzeltecek bir mekanizma gerekiyor, ama event replay gibi ağır bir çözüm "en az karmaşıklık" ilkesine aykırı olur.

**Options:**
1. Hiçbir mekanizma yok (mevcut durum).
2. Tam event replay (Kafka'dan topic'in başından okuma).
3. Snapshot-üzerine-yaz (reconnect/restart/periyodik tetiklemeli).

**Decision:** Seçenek 3. Edge, (a) her reconnect/restart sonrası, (b) periyodik olarak (örn. 5 dakikada bir) bir `CameraSlotSnapshot` event'i (ADR-001) gönderir; backend'deki ilgili consumer bu snapshot'ı `ParkSlotOccupancy` üzerine koşulsuz yazar (ADR-003 — edge kazanır).

**Trade-offs:** Event replay'e göre çok daha düşük karmaşıklık ve gecikme; buna karşılık ara geçişlerin ayrıntılı geçmişi reconciliation anında kullanılmaz (bu geçmiş zaten Kafka'nın delta topic'inde retention süresince duruyor, gerekirse ayrı bir analytics ihtiyacı için oradan okunabilir — ADR kapsamı dışı).

**Consequences:** Edge'de outbox'a (ADR-004) bir de "periyodik snapshot tetikleyici" eklenmeli (basit bir timer, mevcut poller thread'e bir dal). Backend'de snapshot event'leri için ayrı (veya aynı consumer'ın ayrı bir dalı olan) bir işleyici gerekir.

**Rejected Alternatives:** Seçenek 2 (tam event replay) reddedildi — büyük partition'larda yavaş, reconnect gecikmesini artırır, ve zaten ADR-003 gereği edge'in "şu an"ki durumu yeterli (geçmiş geçişlerin replay'i iş değeri katmıyor bu senaryoda).

> **Status update (2026-11-25, Aşama 4):** Karar uygulandı. (a) bacağı
> (reconnect/restart) zaten Aşama 2'de vardı (`MqttPublisher.enable_startup_snapshot`);
> bu turda (b) bacağı (periyodik, zaman tabanlı) eklendi — `OutboxWorker.snapshot_once()`,
> `_run` döngüsünde `snapshot_interval` (varsayılan 300s) her geçtiğinde tetiklenir.
> Ayrıca ADR-008'in kapsamına GAP #5'in "donuk/stale state" yarısı da eklendi:
> `StateStore.mark_all_unknown()` + `Pipeline._check_watchdog()` — kamera
> `watchdog.stale_after_seconds` (varsayılan 120s) süresince kare üretmezse
> slotlar ANINDA (hysteresis bypass) UNKNOWN'a çekilir. Backend'de hiçbir
> değişiklik gerekmedi — `ParkOccupancyManager.processDetection` zaten
> gelen her slot için koşulsuz upsert yapıyordu (ADR-003 "edge kazanır"),
> snapshot'ın sıklığı bu davranışı etkilemiyor.
>
> **Düzeltme (2026-11-27, canlı gözlemde bulundu):** Yukarıdaki not,
> "(b) bacağı eklendi" derken periyodik tetiklemenin GERÇEKTEN MQTT'ye
> ulaştığını zımnen varsaymıştı — bu yanlıştı. `MqttPublisher.publish_raw`'ın
> `_last_payload` dedup kontrolü (bağlantı-olayı tetikli `_send_snapshot`
> için eklenmiş, reconnect-storm'da flood önleme amaçlı, meşru bir
> koruma) `OutboxWorker.snapshot_once`'ın periyodik çağrısına da
> uygulanıyordu — sahne değişmediğinde periyodik snapshot HİÇBİR ZAMAN
> gerçekten MQTT'ye gönderilmiyordu, sessizce "başarılı" dönüyordu. Aşama
> 7 deploy sonrası canlı gözlemde bulundu: CAM-002/CAM-003, sahneleri
> durağan olduğu için 164+ dakikadır hiç periyodik snapshot göndermemişti
> (seq=0, `updated_at` donuk). Bu, ADR-008'in "backend bu snapshot'ı
> koşulsuz yazar" kararını tam da en kritik senaryoda (reconciliation'ın
> asıl gerekli olduğu an) etkisiz kılıyordu. **Düzeltme** (`park_slot`
> `main` `bd8ea9b`): `publish_raw`'a `bypass_dedup` parametresi eklendi;
> `_send_snapshot` (bağlantı-olayı, storm koruması gerçek bir ihtiyaç)
> varsayılanla değişmedi, `snapshot_once` (sabit 5dk timer, storm riski
> yok) artık `bypass_dedup=True` geçiriyor. Canlıda doğrulandı: `mosquitto_sub`
> ile 6 dakika dinlemede 3 kameranın hepsi tam 300s arayla ikinci bir
> snapshot gönderdi; CAM-003'ün iki snapshot'ı birebir aynı payload
> olduğu halde ikisi de gerçekten MQTT'ye ulaştı (düzeltmeden önce ikincisi
> sessizce atlanırdı).

---

## ADR-009: Çok Kameralı Sensör Füzyonu için Ortak Fiziksel Koordinat Sistemi

**Context:** Aşama 3 (ADR-002), bir kameranın fiziksel olarak değiştiği senaryoyu çözdü (`camera_slot_identity` + kalıcı `parkSlotId`, carryover ile). Ama farklı bir senaryo hâlâ çözülmedi: birden fazla kamera AYNI ANDA aynı fiziksel slotu farklı açılardan görürse (örn. geniş bir park alanının iki kamerayla kapsanması), her kamera kendi (camera, raw_slot_key) çifti için bağımsız bir `parkSlotId` auto-mint eder — aynı fiziksel yer için iki ayrı kayıt oluşur (çift sayım riski).

**Problem:** Hangi iki (kamera, raw_slot_key) çiftinin aynı fiziksel yeri temsil ettiğini anlamanın bugün bir yolu yok. `tools/mark_perspective.py`'deki her kameranın `perspective_transform`'u, o kameranın kendi karesinde gözle seçilen 4 köşeyle hesaplanıyor (doğrulandı: `config/slots/cam1.json`/`cam2.json`/`cam3.json`'daki 3x3 matrisler birbirinden bağımsız, ortak bir fiziksel referans noktasına oturmuyor) — dolayısıyla iki kameranın minimap x/y'leri karşılaştırılabilir değil.

**Araştırma notu (2026-11-25):** Üretim sistemlerinde genel yaklaşım "asset'i (fiziksel slot) modelle, sensörü değil" — slotlar ortak bir ground-plane/site koordinatında (genelde GeoJSON + homografi, GNSS ile füzyon) tanımlanır, kameralar bu ortak düzleme kalibre edilir. Çapraz-sensör eşleştirme üretim sistemlerinde her zaman insan onaylı yapılır (geometri/yakınlık bazlı öneri + operatör onayı) — otomatik birleştirme, yanlış-birleşme riski nedeniyle tercih edilmiyor.

**Options:**
1. Hiçbir şey yapma — çakışan görüş alanlı kamera kurulumu şimdilik desteklenmiyor kabul edilsin.
2. GPS lat/lng ile her slota koordinat ata (`ParkInfo.lat/lng`'nin slot seviyesine indirgenmesi).
3. Yerel (metre bazlı), saha-ölçümlü ortak referans: `mark_perspective.py`'ye kameralar arası paylaşılan 1-2 fiziksel referans noktası (örn. bir köşe direği, boyalı işaret) eklenir, bir kez şerit metre/lazerle ölçülür; tüm kameraların homografisi bu ortak düzleme oturtulur. Sonuç, `parkSlotId` başına kalıcı bir `siteX`/`siteY` (metre) olarak saklanır — `camera_slot_identity`'den ayrı, yeni bir `park_slot` kaydı (backend).

**Decision:** Seçenek 3. GPS (Seçenek 2) reddedildi — tipik GPS hassasiyeti (3-5m) bitişik park yerlerini (~2.5m) ayırt edemez. Yakınlık-bazlı otomatik "bunlar aynı slot" tespiti/birleştirmesi bilerek KAPSAM DIŞI bırakıldı — Aşama 3'te kurulan operatör-onaylı carryover mekanizması (`PUT /api/v0/camera/{cameraCode}/slots/layout` + `parkSlotId`) bu iş için zaten yeterli bir araç; "bunlar aynı olabilir" diye işaretleyen bir yakınlık sorgusu/rapor ayrı, sonraki bir karar.

**Trade-offs:** Saha ekibinin kurulumda birkaç fiziksel referans noktasını bir kez ölçmesi gerekir — ama bu, zaten var olan `mark_perspective.py` adımına (4 köşe tıklama) doğal bir ek, yeni bir araç/süreç değil.

**Consequences:** Acil değil — bugün tek kameralı her park için Aşama 3 çözümü yeterli. Çakışan görüş alanlı çoklu kamera kurulumu planlandığında (`mark_perspective.py` genişletmesi + backend'de `park_slot` tablosu) uygulanmalı.

> **Not (2026-11-26):** Linkleme mekanizması olarak burada önerilen operatör-onaylı
> yaklaşım, somut bir mimariyle ADR-012'de ele alındı. Ama `camera_slot_identity`/
> `explicitParkSlotId` carryover (Aşama 3) bu amaçla KULLANILMAMALI — Aşama 7'de
> eklenen `UNIQUE(park_info_id, park_slot_id)` kısıtına (V018) çarpar, çünkü o
> kısıt bir `park_slot_id`'ye aynı anda yalnızca bir kameranın bağlı olmasını
> garanti eder. ADR-012, bu kısıta dokunmadan ayrı bir "fiziksel grup" linki +
> Kafka-korelasyonlu füzyon consumer'ı öneriyor — bkz. ADR-012.

**Rejected Alternatives:** Seçenek 1 (hiçbir şey yapmama) kalıcı bir çözüm değil, sadece bugünkü (tek-kamera-per-alan) durumu sürdürür — not olarak bırakıldı ama gerçek bir çoklu-kamera-kesişimi kurulumunda yetersiz kalacağı biliniyor.

---

## ADR-010: Park Occupancy Read-Scaling — Redis Şimdilik Ertelendi

**Context:** Mobil REST polling (`GET /api/v1/parkOccupancy/{parkInfoId}`) her
çağrıda Postgres'e gidiyor; kullanıcı production'da bunun darboğaz olabileceğini
öngörüp Kafka'dan gelen event'lerin Redis'e write-through cache'lenmesini
önerdi. Bir Plan agent tam bir uygulama tasarımı üretti (facade-sınırı
`ParkOccupancyCacheService`, 3 yazım noktasında write-through, okuma yolunda
cache-aside, TTL=60s, Redis erişilemezse fail-open). Ama: bugünkü DB rakamları
gerçek bir yük sorununu KANITLAMIYOR (doğrulandı: `pg_stat_user_tables` →
`park_slot_occupancy` `n_live_tup=1`, tek satırlık dev ortamı) ve proje zaten
**ADR-007**'de (farklı bir amaç için — WS session fan-out, Redis değil) aynı
ilkeyi benimsemişti: "kanıtlanmamış ihtiyaca göre altyapı ekleme." Bu ADR,
ADR-007'yi TERSİNE ÇEVİRMİYOR — iki karar birbirinden bağımsız kullanım
senaryolarını (WS fan-out vs. REST read-cache) ele alıyor, ama aynı ilkeyi
tekrar uyguluyor.

**Problem:** Redis'i şimdi mi eklemeli, yoksa önce daha ucuz/altyapısız
adımlarla mı ilerlemeli?

**Decision:** Redis'i ŞİMDİ EKLEME. Kademeli, her adımı bir öncekinin
yetersizliğiyle gerekçelenen bir eskalasyon sırası izle:

0. **Koşullu upsert (zaten Aşama 7'nin kapsamında):** `(epoch,seq)` koşullu
   upsert, değişmeyen periyodik snapshot'larda 0 satır güncelleyerek gereksiz
   DB yazımını zaten engelliyor — ayrı bir iş kalemi değil.
1. **Ölçüm (GAP #19) — Çözüldü (2026-12-03, selfpark-backend PR #12 + fix
   PR #13):** `http_server_requests_seconds` metriği Grafana'da görünür
   hale getirildi; Hibernate `generate_statistics=true` + `hibernate-micrometer`
   bağımlılığı (PR #12'de eksikti, PR #13'te düzeltildi) ile DB sorgu sayısı
   (`hibernate_statements_total`) artık Prometheus'ta. Üretim kararları
   (Redis dahil) bu verilerle verilecek — sonraki adımlar (2-5) hâlâ
   "kanıtlanmamış ihtiyaç" gerekçesiyle ertelenmiş durumda.
2. **`/summary` endpoint'i (altyapısız):** `GET
   /api/v1/parkOccupancy/{parkInfoId}/summary` — sadece `available_count,
   capacity, updated_at` döner; tam `slots` listesi mevcut detay
   endpoint'inde kalır. Sadece özet gösteren client'lar (örn. harita rozeti)
   tam payload'ı çekmek zorunda kalmaz.
3. **HTTP seviyesinde cache (altyapısız):** `Cache-Control` + `ETag` —
   client değişmeyen veri için `304 Not Modified` alır, payload transferi
   azalır, yeni bir bileşen gerekmez.
4. **Pod-içi Caffeine cache (çok kısa TTL, 1-2 sn):** aynı `parkInfoId`'ye
   kısa pencerede gelen eşzamanlı poll'ları DB'ye gitmeden yanıtlar; backend
   bugün tek instance olduğu için instance'lar arası tutarsızlık riski yok;
   TTL 1-2 sn olduğu için bayatlık pratikte önemsiz.
5. **Redis — yalnızca aşağıdaki tetikleyicilerden biri gerçekleşirse:**

**Tetikleyici eşikler (başlangıç, ilk ölçümlerden sonra güncellenecek):**
- `GET /api/v1/parkOccupancy/{parkInfoId}` p95 gecikmesi, 1-4 adımları
  uygulandıktan SONRA bile > 200ms, VEYA
- HikariCP aktif bağlantı kullanımı sürekli (10 dk+) > %80, VEYA
- Konuma göre "yakın lotlar" (nearby/geo-based search) özelliği yol haritasına
  girerse — bu, bugünkü tek-park-bazlı polling'den çok farklı bir sorgu
  paterni (çoklu park, geo-sorgu) getirir ve kendi başına cache ihtiyacını
  yeniden değerlendirmeyi gerektirir.

**Consequences:** Redis bugün eklenmiyor; ADR-007 ile tutarlı. Adım 1
tamamlanmadan hiçbir eşik gerçek veriyle doğrulanamaz — bu adım diğerlerinden
önce yapılmalı.

**Rejected (şimdilik):** Plan agent'ın ürettiği tam Redis write-through
tasarımı — aşağıda "Aday Tasarım" olarak saklanıyor.

**Appendix — Aday Tasarım (Redis, PLANLANMADI, bir tetikleyici gerçekleşirse
uygulama öncesi YENİDEN DEĞERLENDİRİLECEK):** Orijinal tasarım, cache yazımını
Spring'in `@Transactional` DB-yazım yolunun İÇİNE gömüyordu (uygulama-içi
write-through) — bu, Postgres yazımı ile Redis yazımı arasında bir **dual-write
riski** taşır (biri başarılı, diğeri başarısız olabilir, iki store birbirinden
bağımsız commit/fail olur). **Tercih edilen model şudur:** Redis'i ayrı,
bağımsız bir YAZICI besler — bu yazıcı Kafka'dan DOĞRUDAN okur (Postgres
yazıcısıyla aynı veya koordine bir consumer group'ta), aynı `(epoch,seq)`
koşullu yazım mantığını kendi başına uygular. Böylece Redis ve Postgres, aynı
olay kaynağından (Kafka) birbirinden bağımsız iki projeksiyon olur — biri
diğerine yazarak değil, ikisi de aynı gerçeğin kendi kopyasını üreterek.
Tasarımın geri kalanı (key=`parkOccupancy:{parkInfoId}`, JSON serileştirme,
TTL=60s güvenlik ağı, Redis erişilemezse fail-open) değişmeden kalır. Tam
detay bu konuşmanın Plan agent çıktısında; tetiklenirse bu appendix
genişletilip güncellenecek.

## ADR-011: Edge→Merkez Topoloji Konfigürasyon Dağıtımı (Faz 3, henüz
uygulanmadı, kod değişikliği yok)

**Context:** Park alanındaki slot/ROI tabloları (kameraların neyi nerede
gördüğü) bugün edge'den beslenir — edge, topolojinin kaynağı. Merkez
(backend), bu topolojiyi yalnızca tek yönlü, manuel bir adımla
(`register_slot_layout.py`) öğrenir (bkz. `CURRENT_STATE.md` §8). Ters yön —
merkezden edge'e topoloji config dağıtımı — hiç yok.

**Problem:** Edge'deki bir "lot toplayıcı" bileşeni (kameraların slot/ROI
tanımlarını derleyip tek bir topoloji olarak sunan bileşen) ile merkezin aynı
topoloji SÜRÜMÜNÜ kullandığından nasıl emin olunur? Bugün bu garanti yok —
edge'de bir ROI değişip merkeze manuel adımla yansıtılmazsa, iki taraf
sessizce farklı topolojilerde çalışabilir.

**Decision (Faz 3 — ileride, bu turda kod değişikliği yok):** Merkezden
edge'e bir topoloji config dağıtım yolu eklenecek (örn. edge'in başlangıçta
veya periyodik olarak merkezden `.../config` benzeri bir endpoint'ten kendi
topoloji sürümünü çekmesi/doğrulaması). Edge'deki lot toplayıcı bileşeni ile
merkezin topoloji sürüm numarasını karşılaştırıp uyuşmazlıkta alarm/log
üretmesi hedeflenir — tam API şekli, versiyon karşılaştırma mekanizması ve
`register_slot_layout.py` ile ilişkisi Faz 3'te detaylandırılacak.

**Consequences:** Bugün hiçbir aksiyon yok. Bu ADR, ileride bu konuya
dönüldüğünde başlangıç noktası olarak kayıt altına alınıyor; GAP #4
(kamera değişiminde orphan key) ve ADR-002 ile ilişkili ama onların kapsamını
genişletmiyor — ayrı bir karar.

---

## ADR-012: Çok Kameralı Çakışan Slotlarda Kafka-Korelasyonlu Füzyon (Çözüldü — 2026-12-03, park_slot PR #1 + selfpark-backend PR #16/#18)

**Context:** ADR-009, aynı fiziksel slotu farklı açılardan gören birden
fazla kameranın linklenmesi için operatör-onaylı bir yaklaşım önerdi ve
bunun mevcut `PUT /api/v0/camera/{cameraCode}/slots/layout` +
`explicitParkSlotId` carryover mekanizmasıyla (Aşama 3,
`SlotIdentityResolver.resolve()`) yapılabileceğini varsaydı. Ama bu
oturumda `camera_slot_identity`'ye Aşama 7 kapsamında eklenen **V018**
(`UNIQUE(park_info_id, park_slot_id)` — kamera-sahiplik tasarımının temel
taşı) ile doğrudan çelişiyor: bu kısıt, bir `park_slot_id`'ye aynı anda
yalnızca BİR kameranın bağlı olabilmesini garanti ediyor. `resolve()`'un
carryover dalı, ikinci bir kamerayı aynı `park_slot_id`'ye bağlamaya
çalışırsa bu UNIQUE kısıtına çarpıp DB seviyesinde reddedilir. Yani "iki
farklı kameranın slotlarını aynı fiziksel yer olarak kaydet" senaryosu,
ADR-009'un varsaydığı mekanizmayla bugün mümkün değil.

**Problem:** Aşama 7'nin kamera-sahiplik modeline (V018 dahil) dokunmadan,
aynı fiziksel alanı gören birden fazla kameranın verisini nasıl
ilişkilendirip güven skoruyla birleştirebiliriz (sensör füzyonu) — ve bu
füzyon kararını `anomaly_detection` (GAP #11) için nasıl görünür kılarız?

**Tasarım (Decision):**
- Her kamera kendi `park_slot_id`'sine tek başına sahip olmaya devam eder
  — Aşama 3/7 akışı ve V018 hiç değişmiyor.
- Yeni, hafif bir **"fiziksel grup" link tablosu** eklenir: N adet
  `park_slot_id`'yi "aynı fiziksel alan" olarak gruplar. Grup ataması
  ADR-009'daki "otomatik eşleştirme yapma" ilkesiyle tutarlı şekilde
  operatör-onaylı kalır. **Uygulandı (V024, selfpark-backend):**
  `physical_slot_group(id, park_info_id, label, created_at)` +
  `physical_slot_group_member(id, group_id, raw_slot_id UNIQUE)` —
  `camera_slot_identity`/V018'e dokunmaz, ayrı bir tablo. İlk taslaktan
  FARK: üyelik kanonik `park_slot_id` ile DEĞİL, ham `raw_slot_id`
  (`"{cameraCode}-{slotId}"`, Kafka event'inin üzerinde zaten mevcut) ile
  anahtarlanıyor — kanonik ID ancak Kafka tüketiminden SONRA DB'ye
  yazıldığı için füzyon consumer'ı (bağımsız/eşzamanlı tükettiği için) o
  yazıma güvenemiyordu; implementasyon sırasında bulunan düzeltme.
- Kafka zaten her iki kameranın ham event'lerini (delta+snapshot
  topic'leri, ADR-005 partition key, retention) tutuyor — bu amaçla ek
  bir depolama gerekmiyor.
- **Uygulandı:** yeni bir `PhysicalSlotGroupFusionDetector` (füzyon Streams
  topolojisi), SADECE linklenmiş gruplar için, Kafka'dan her iki kameranın
  ham event'lerini okuyup güven skoruyla birleştirir ve tek bir konsolide
  "grup durumu" kaydını (`PhysicalGroupStatusConsumer` üzerinden) DB'ye
  yazar. Linksiz (bugünkü tüm) slotlar hiç etkilenmez — mevcut doğrudan
  yazım yolu aynen çalışmaya devam eder. Şablon: `GAP #11`/ADR-013
  kapsamında eklenen `CameraSlotHealthAnomalyDetector`'ın Kafka Streams
  deseni (`groupBy().windowedBy().aggregate()` + `suppress
  (untilWindowCloses)` + Kafka tiplerinden ayrıştırılmış saf bir
  değerlendirme fonksiyonu), `groupBy` anahtarı `park_slot_id` yerine
  `group_id` olacak şekilde; `AnomalyDetectionTopologyInitializer`'a aynı
  gevşek `build*Topology(StreamsBuilder)` konvansiyonuyla eklenir. Grup-
  üyeliği çözümlemesi (`park_slot_id` → `group_id`) codebase'de hiç CDC/
  değişiklik-akışı altyapısı olmadığı için bir Kafka-native (GlobalKTable)
  join'le DEĞİL, `groupBy`'dan önceki stateless bir adımda event-başına
  DAO sorgusuyla yapılmalı — mevcut `CameraSlotChangedConsumer`'ın zaten
  her event için DB'ye gitmesiyle aynı konvansiyon.
- `anomaly_detection` (GAP #11), bu korelasyon akışını yeni bir sinyal
  kaynağı olarak kullanabilir: linklenmiş iki kameranın sürekli
  anlaşmazlığı (biri OCCUPIED derken diğeri ısrarla EMPTY) kalibrasyon
  kayması/kalıcı occlusion/kamera bozulması anomalisi olarak işaretlenir.

**Önemli ön-koşul — confidence eksikliği (bu oturumda doğrulandı):** Edge
bugün iki tür güven skoru ÜRETİYOR (per-slot CNN softmax — debug
overlay'deki yüzdeler — ve `VehicleDetector.detect()`'in kendi
`confidence` alanı, `vehicle_detector.py`) ama HİÇBİRİ MQTT'ye
taşınmıyor (`mqtt_publisher.py`'deki `publish_raw`/`publish_slot_changed`
payload'ları sadece `status`/`version` taşıyor). Güven-skoru bazlı füzyon
için edge'in bu skoru event payload'ına eklemesi VE Avro şemasının
(Aşama 2) bunu taşıması gerekir — backend-only bir değişiklik değil,
edge+şema+backend'i birlikte kapsayan ayrı bir iş parçası.

**Not (nüans, bu oturumda bulundu):** Slot'a atanan confidence bugün ZATEN
iki sinyalin karışımı — `pipeline.py`'de bir slot'a bir araç atandığında
CNN softmax confidence'ı `max(confidence, 0.9)` ile `VehicleDetector`
tarafından EZİLİP üzerine yazılıyor (ham CNN skoru o noktada atılıyor).
Confidence payload'a eklenince HANGİ sayının taşınacağı (muhtemelen
ikisi de, ayrı alanlar olarak — ham CNN softmax'ı VE VehicleDetector'ın
nihai/boost'lanmış değeri) implementasyon zamanında netleştirilmeli;
bugün ikisi de edge state'inde ayrı ayrı mevcut, kaybolmuyor.

**Edge'in Rolü — edge backend'den grup/config bilgisi istemeli mi?
(bu oturumda araştırıldı, netleştirildi):** Hayır. Edge runtime'ı
(`src/`, `__main__.py`) hiçbir zaman backend'e outbound REST çağrısı
yapmıyor (tek HTTP kullanımı YouTube manifest indirme, backend'le
ilgisiz); backend'de de kameranın kendi config/grup bilgisini çekebileceği
bir GET endpoint'i yok — kamera kaydı ve slot-layout ikisi de ADMIN/
MANAGER JWT'li, operatör-tetiklemeli endpoint'ler, edge tarafından hiç
çağrılmıyor. `docs/architecture/CURRENT_STATE.md`'nin kendi ifadesiyle
backend→edge yönü "hiç yok, otomatik tetikleyici yok." Bu füzyon
tasarımı bu kurulu ilkeyle tutarlı kalıyor: edge'in davranışı (algıla +
confidence'lı raporla) gruplu olsun olmasın birebir aynı — füzyon kararı
tamamen backend'de, zaten akan Kafka event'leriyle, edge'in katılımı/
bilgisi olmadan veriliyor. Yeni bir backend→edge config-pull kanalı açmak
bu sistemde hiç olmayan bir mimari deseni ilk kez getirirdi; somut bir
operatör-ekranı ihtiyacı (örn. teknisyenin sahada kendi kamerasının
sürekli anlaşmazlıkta olduğunu yerinde görmesi) ortaya çıkarsa ayrıca ele
alınabilir, ama bugün ne böyle bir ihtiyaç ne de gerçek bir kurulum var.

**Options (confidence sinyali geldiğinde füzyon kuralı):**
1. Hiçbir şey yapma — linkleme/korelasyon hiç kurulmaz, bugünkü durum.
2. Basit "yüksek güven kazanır" — iki event çakışırsa yüksek confidence'lı
   olan grup durumunu belirler.
3. Ağırlıklı füzyon — iki kameranın confidence'ı birlikte değerlendirilir
   (ikisi de aynı yöndeyse birleşik güven artar, çakışıyorsa yüksek olan
   ama düşük toplam güvenle işaretlenir), `anomaly_detection` için ek bir
   "düşük güven/anlaşmazlık" etiketi üretilir.

**Decision:** Seçenek 3 — anlaşmazlık durumunu sessizce çözmek yerine
`anomaly_detection`'a görünür kılıyor (ADR-009'un "yanlış-birleşme
riskinden kaçın" ilkesiyle tutarlı, füzyon kararı opak bırakılmıyor).

**Trade-offs:** Seçenek 2 daha basit ama anlaşmazlık bilgisini atıyor —
tekrarlayan kalibrasyon sorunları fark edilmeden kalabilir. Seçenek 3 ek
bir "güven/anlaşmazlık" alanı ve `anomaly_detection` entegrasyonu
gerektiriyor, ama füzyon kararının NEDEN öyle verildiğini izlenebilir
kılıyor.

**Consequences:** Uygulandı (2026-12-03, 3 PR'lık dizi): edge (`park_slot`
PR #1) confidence'ı `outbox`/`mqtt_publisher.py` sınırından MQTT payload'ına
taşıdı; backend (`selfpark-backend` PR #16) aynı confidence'ı Avro şemasına
(`CameraDetectionEvent.confidences`, `CameraSlotChangedEvent.confidence`) ve
DTO/handler/converter zincirine taşıdı; backend (PR #18) `physical_slot_group`/
`physical_slot_group_member`/`physical_slot_group_status` tablolarını,
operatör-onaylı `PhysicalSlotGroupController`'ı ve
`CameraSlotHealthAnomalyDetector` şablonunu izleyen
`PhysicalSlotGroupFusionDetector`'ı (Seçenek 3, ağırlıklı füzyon +
anlaşmazlıkta mevcut `SELFPARK_ANOMALY_ALERTS`'e sinyal) ekledi. Her üç PR
de test edilip deploy edildi, sağlık kontrolüyle doğrulandı. Gerçek
çakışan-görüş-alanlı bir kurulum hâlâ yok — bu implementasyon test
edilemeyecek bir varsayımla ilerledi, gerçek kurulum geldiğinde
`evaluateGroupWindow`'daki eşikler/kurallar yeniden kalibre edilmeli.

**Rejected Alternatives:** `camera_slot_identity`/`explicitParkSlotId`
carryover'ı doğrudan linkleme için kullanmak — V018'in UNIQUE kısıtına
çarpıyor, reddedildi. Role-bazlı statik öncelik (örn. "ENTRY_FACING
kamerası her zaman kazanır") değerlendirildi ama anlaşmazlığı veriden
(confidence) değil varsayımdan çözdüğü için, ve `anomaly_detection`'a
hiçbir sinyal üretmediği için Seçenek 3 lehine bırakıldı. Edge'in
backend'den kendi grup/çakışma durumunu sorgulaması (yeni bir backend→
edge config-pull kanalı) — bu sistemde hiç var olmamış, belgelenmiş
şekilde "yok" olan bir yönü ilk kez açardı ve edge'in davranışını
değiştirmediği için gereksiz; reddedildi (bkz. "Edge'in Rolü").

---

## ADR-013: GAP #11 — Kamera Doluluk Sinyalini `anomaly_detection`'a Bağlama (Çözüldü — 2026-12-01, selfpark-backend PR #10)

> **Status update (2026-12-08 doküman hijyeni turu): Uygulandı ve kapatıldı.**
> `ARCHITECTURE_GAP_ANALYSIS.md` madde 11 PR #10 ile çözüldü olarak kayıtlı
> (2026-12-01); bu ADR'nin başlığı/altındaki metin o tarihten sonra
> güncellenmemiş kalmıştı — sadece başlık düzeltildi, Context/Decision
> metni aşağıda tarihsel kayıt olarak bırakıldı.

**Context:** Edge (`park_slot`), `PredictionLog` (`src/park_slot/services/prediction_log.py`)
üzerinden zaten üç proxy operasyonel sinyal hesaplıyor:
- `flip_rate_per_hour`: slot başına saatte onaylı durum değişimi sayısı
  (anormal yüksekse kararsız tahmin/bozuk polygon işareti).
- `unknown_rate`: durum değişimlerinin UNKNOWN'a düşme oranı (güven
  çöküşü/olası drift).
- `avg_confidence`: pencere içindeki ortalama CNN güveni.

Ama bu üçü de **tamamen pod-local** — `StateStore.on_change` callback'i
olarak sadece bellekte/JSONL'e yazılıyor, `routes.py`'nin kendi debug HTTP
endpoint'inden (`/quality` benzeri) okunabiliyor, hiçbir Kafka topic'ine
yayınlanmıyor. Backend'deki `anomaly_detection` modülü ise bugün SADECE
`selfpark.event.parkEntry.v0`/`parkExit.v0` (bariyer/turnike) event'lerini
tüketiyor (`ParkingAnomalyDetector`) — kamera doluluk verisine hiç
dokunmuyor. Madde 2'nin (Kafka'nın camera detection akışında gerçek bir
omurga olması) çözülmüş olması (Aşama 2/6) bu GAP'ın ön-koşuluydu ve artık
sağlanmış durumda.

**Problem:** `flip_rate`/`unknown_rate`/`avg_confidence` sinyalini merkezi
analize (GAP #11) nasıl taşırız — edge'in zaten hesapladığı değeri periyodik
olarak mı yayınlatırız, yoksa backend'de yeniden mi hesaplarız?

**Anahtar bulgu (bu oturumda doğrulandı):** `flip_rate_per_hour` ve
`unknown_rate`'in ikisi de, edge veya Avro şemasında HİÇBİR değişiklik
gerekmeden, zaten Kafka'da akan `selfpark.mqtt.cameraSlotChanged.v1`
(`CameraSlotChangedEvent.avsc`) event'lerinden türetilebilir — şema zaten
`cameraCode`, `parkInfoId`, `slotId`, `currentStatus` (UNKNOWN dahil),
`timestamp` alanlarını taşıyor; bu event her onaylı durum değişiminde (yani
`PredictionLog.record()`'u tetikleyen AYNI `StateStore.on_change` çağrısında)
üretiliyor. Tek eksik olan `avg_confidence` — bu ADR-012'nin zaten tespit
ettiği AYNI ön-koşula bağımlı (confidence skoru `mqtt_publisher.py`'nin
payload'ına hiç taşınmıyor, bkz. ADR-012 "Önemli ön-koşul" bölümü).

**Tasarım (Decision):** Backend'de yeni bir gerçek-zamanlı Kafka Streams
topolojisi, `SensorDataAnomalyDetector`'ın (battery degradation için 5-dk
tumbling window kullanan) KURULU paternini izleyerek:

- Yeni `CameraSlotHealthAnomalyDetector`, `selfpark.mqtt.cameraSlotChanged.v1`'i
  **ikinci, bağımsız bir consumer group** ile tüketir (mevcut
  `CentralEventConsumer`'ın `selfpark-group`'uyla çakışmaz — Kafka'da aynı
  topic'i birden fazla consumer group'un bağımsız okuması zaten standart).
- `(cameraCode, slotId)` anahtarıyla 1 saatlik tumbling window (edge'in
  kendi `flip_rate_per_hour` biriminiyle tutarlı): pencere içindeki
  durum-değişim sayısı (`flip_rate`) ve `currentStatus=="UNKNOWN"` oranı
  (`unknown_rate`) hesaplanır.
- Eşik aşıldığında (ilk değerler placeholder, gerçek operasyonel veriyle
  kalibre edilmeli — ADR-007'nin "kanıtlanmamış ihtiyaca göre karar verme"
  ilkesiyle tutarlı): mevcut genel `AnomalyDetectedEvent` şeması
  (`entityType="PARKING_SLOT"`, `entityId="{cameraCode}-{slotId}"`,
  `anomalyType=UNSTABLE_SLOT_DETECTION` / `HIGH_UNKNOWN_RATE`) ile
  `selfpark.anomaly.alerts.v0`'a (zaten var, zaten `ConnectorReconciler`
  auto-bind ile Elasticsearch'e bağlı) yazılır — `ParkingAnomalyDetector`/
  `LockBoxAnomalyDetector`'ın bugün kullandığı AYNI çıkış yolu.
- `avg_confidence`-bazlı bir anomali tipi (örn. `CONFIDENCE_COLLAPSE`) BU
  TOPOLOJİYE sonradan eklenebilir, ama confidence skoru payload'a/şemaya
  taşınana kadar (ADR-012'nin ön-koşulu) uygulanamaz — şimdilik kapsam dışı.

**Neden `anomaly-detection-metrics` (`anomaly.detection.event.metrics.v0`,
METRIC kategorisi) topic'i değil:** Registry'de tanımlı ama bugün hiçbir
üretici/tüketicisi olmayan (tamamen boş) bir topic — kullanmak yeni,
test edilmemiş bir wiring açardı. `selfpark.anomaly.alerts.v0` zaten canlı,
zaten Elasticsearch'e bağlı, zaten aynı türde (ALERT kategorisi) alert'ler
taşıyor; mevcut yolu yeniden kullanmak ek risk almıyor.

**Options (edge'den mi backend'de mi hesapla):**
1. **Backend'de yeniden hesapla** (seçilen) — edge/Avro'ya hiç dokunmadan,
   zaten akan veriden Kafka Streams ile türet.
2. Edge'in zaten hesapladığı `get_quality_metrics()` çıktısını periyodik
   olarak (yeni bir "edge health" producer'ı ile) Kafka'ya yayınlat.

**Decision:** Seçenek 1. Seçenek 2, aynı agregasyon mantığını iki yerde
(edge + varsayımsal backend-side dashboard) tutmayı gerektirirdi; ayrıca
ADR-003'ün (Edge State Ownership) sınırıyla daha tutarlı: edge gerçek-zamanlı
yerel doğruluğun sahibi, backend zaten-replike-edilmiş merkezi/analitik
görünümün sahibi — operasyonel sağlık metriğini merkezi tarafta, merkezi
veriden türetmek bu ayrımı bozmuyor. Ayrıca Seçenek 1, 3 kamera pod'unun
hiçbirini değiştirmeden/redeploy etmeden uygulanabilir (daha düşük risk).

**Trade-offs:** Seçenek 1, edge'in `PredictionLog`'unun TAM OLARAK gördüğü
ham-kare seviyesindeki titreşimi değil, zaten Kafka'ya ulaşmış onaylı
değişiklikleri görür — pratikte aynı veri (her ikisi de AYNI
`StateStore.on_change` tetikleyicisine dayanıyor) ama edge'in outbox'ı
(Aşama 1) bir mesajı iletemezse (nadir, retry'lı) backend'in penceresi o
mesajı asla görmez; edge'in kendi `PredictionLog`'u yine de görür/loglar.
Kabul edilebilir: Aşama 1'in outbox+retry'ı zaten bu kaybı nadir kılıyor, ve
backend'in görüşü downstream tüketiciler (anomaly_detection, Elasticsearch,
operatör dashboard'u) için zaten "gerçekte ne işlendi"nin tek otoriter
kaynağı.

**Consequences:** Bugün uygulanmıyor — P3, acil değil. Uygulandığında:
yeni bir `CameraSlotHealthAnomalyDetector` sınıfı +
`AnomalyDetectionTopologyInitializer`'a kayıt + eşik değerleri için
`application.yml`'de yeni bir `@ConfigurationProperties` bloğu (ADR-010'un
kademeli/tetikleyici-eşik yaklaşımıyla tutarlı: önce placeholder eşiklerle
canlıya çık, gerçek veriyle kalibre et). `avg_confidence` sinyali, ADR-012'nin
confidence-plumbing ön-koşulu çözülürse bu AYNI topolojiye ücretsiz bir
yükseltme olarak eklenebilir — iki ADR'nin ön-koşulu paylaşıldığı için
hangisi önce yapılırsa diğerine kısayol açar.

**Rejected Alternatives:** Edge'in `get_quality_metrics()`'ini periyodik
Kafka producer'ı ile yayınlatmak (Seçenek 2, yukarıda) — gereksiz ikinci bir
edge→Kafka kanalı ve agregasyon mantığı duplikasyonu nedeniyle reddedildi.
`anomaly-detection-metrics` placeholder topic'ini aktifleştirmek — mevcut,
test edilmiş `selfpark.anomaly.alerts.v0` yolu yerine kullanmanın somut bir
faydası yok, sadece ek risk.

---

## ADR-014: Çoklu-Instance Hazırlığı — Kafka RF≥2 + WS Fan-out + MQTT Tek-Aktif-Bridge (GAP #8/#14/#15) (TAMAMLANDI — üç alt-karar da kapandı, 2026-12-10, bkz. altındaki durum notu)

> **Status update (2026-12-08 doküman hijyeni turu): üç alt-kararın durumu
> BAĞIMSIZ, tek bir başlık altında toplandığı için daha önce hepsi "henüz
> uygulanmadı" gösterilmişti.** Alt-karar 1 (GAP #8, Kafka RF≥2): kod
> `feature/adr014-gap8-kafka-rf3` dalında yazıldı, PR #22 **açık/merge
> edilmedi** — hâlâ açık. Alt-karar 2 (GAP #14, Redis Pub/Sub relay): PR
> #23 ile **2026-12-04'te merge edildi — ÇÖZÜLDÜ**, aşağıdaki "Alt-karar 2"
> bölümünde ayrıca işaretlendi. Alt-karar 3 (GAP #15, MQTT tek-aktif-bridge):
> hiç kod yazılmadı — hâlâ açık (tasarım aşağıda duruyor).
>
> **Status update (2026-12-09):** Alt-karar 1 (GAP #8) artık **ÇÖZÜLDÜ** —
> PR #22, runbook'un "Yol 1" adımlarıyla merge edildi ve deploy edildi;
> deploy sırasında bulunan 2 ek sorun (port çakışması + broker-seviyesi
> `default.replication.factor` eksikliği) PR #37'de düzeltildi.
> `kafka-topics --describe` ile RF=3/ISR=1,2,3 doğrulandı. Not: 3 broker da
> aynı Docker host'ta çalışıyor — bu, broker-process seviyesinde
> yedeklilik sağlıyor, host-seviyesinde değil. Alt-karar 3 (GAP #15) hâlâ
> açık, kod yazılmadı; 2026-12-09'da seçenekler (broker-native köprü,
> Kafka Connect connector, bu ADR'nin kendi Postgres lease tasarımı)
> lisans/mimari açısından yeniden değerlendirildi, Postgres lease önerisi
> doğrulandı (bkz. `CONNECTIVITY_STATUS_REPORT_2026-12-09.md` §7.2).
>
> **Status update (2026-12-10): Alt-karar 3 (GAP #15) de ÇÖZÜLDÜ —
> ADR-014'ün üç alt-kararı artık tamamen kapalı.** Postgres-lease tabanlı
> tek-aktif-bridge, aşağıdaki "Alt-karar 3" bölümündeki tasarımla birebir
> uygulandı (selfpark-backend PR #44, takip düzeltmeleri PR #46/#47:
> gerçek Postgres ile failover testi + mosquitto persistence/redelivery
> testi). Detay ve PR referansları: `OPEN_ITEMS.md` (park_slot) satır 23
> (OI-O/OI-K).

**Backend-only** (selfpark-backend) — park_slot/edge'de hiçbir değişiklik gerekmiyor; edge zaten MQTT'ye tek bir yayıncı olarak konuşuyor, bu ADR'nin üç alt-kararı da MQTT broker'ın ARKASINDAKİ (backend) tarafı ilgilendiriyor.

**Context:** `docker-compose.yaml`'daki açık uyarı yorumu (satır 141-149) ve `ARCHITECTURE_GAP_ANALYSIS.md` madde 8/14/15, `selfpark-backend`'e `deploy.replicas>1` eklenmeden ÖNCE kapatılması gereken üç bağımsız P1 önkoşulu işaret ediyor:
- **GAP #8:** Kafka tek-broker (KRaft, RF=1 her yerde) — gerçek SPOF, `acks=all` ek replica olmadığı için kozmetik.
- **GAP #14:** WS broadcast'i backend'in kendi in-memory STOMP broker'ına yapılıyor (`WebSocketConfig.java:27`, `enableSimpleBroker`, harici relay yok) — `replicas>1` olunca farklı bir instance'a bağlı client, güncellemeyi WS'den hiç görmez.
- **GAP #15:** MQTT girişi `cleanSession=true` + auto-ack (`MqttConnectionConfig.java`) + sabit `mqtt.client.id=smartlock-server` (`application.yml:369`); iki handler da (`CameraDetectionMqttHandler`, `CameraSlotChangedMqttHandler`) Kafka'ya best-effort async publish edip dönen `CompletableFuture`'ı hiç tüketmiyor.

Bugün backend tek instance, 3 kamera canlı — üçü de aktif bir üretim sorunu değil (GAP analizinin kendi notu: "gerçek üretim ölçeğine kadar aciliyeti yok"). Kullanıcı bu paketi şimdi **tasarlamayı**, ama uygulamayı `replicas>1`'e geçiş kararı fiilen alınana kadar ERTELEMEYİ seçti (ADR-009/012 ile aynı kapsam disiplini).

**Not (adlandırma):** `IMPLEMENTATION_ROADMAP.md`'de bu iş daha önce yer tutucu olarak "Aşama 8" diye anılmıştı (Aşama 7'nin "Kapsam dışı" notunda). O isim sonradan farklı, ilişkisiz bir işe verildi (selfpark-backend PR #8/#9, Kafka poison-pill dayanıklılığı + topic auto-create kapatma, "Aşama 8a/8b"). Bu paket fiilen uygulanacağı zaman **"Aşama 9"** olarak adlandırılmalı — roadmap'teki "Aşama 8" referansları artık yanıltıcı, sadece tarihsel.

### Alt-karar 1 — GAP #8: Kafka RF≥2

**Durum: Çözüldü (selfpark-backend PR #22 + #37, 2026-12-09 merge+deploy; RF=3/ISR=1,2,3 doğrulandı).**

**Options:** (1) mevcut tek-broker'ı bırak, (2) 3-broker KRaft, RF=3, `min.insync.replicas=2`, (3) 2-broker, RF=2, `min.insync.replicas=1`.

**Decision:** Seçenek 2. Seçenek 3 reddedildi — RF=2/min.insync=1'de tek broker kaybında ISR 1'e düşer; ardından İKİNCİ bir broker kaybında (arka arkaya) veri kaybı riski RF=3'e göre çok daha yüksek, "neredeyse aynı karmaşıklık için daha az güvence".

**Operasyonel uyarı (kod değişikliği değil, planlama gerektirir):** Kafka'da bir topic'in RF'si `kafka-topics.sh --alter` ile DOĞRUDAN artırılamaz — `kafka-reassign-partitions.sh` ile replica atamasının elle genişletilmesi gerekir. `docker-compose.yaml`'a 2 broker eklemek ve `KafkaTopicInitializer`'ın `default-replication-factor`'ını 3'e çekmek sadece YENİ oluşturulacak topic'leri etkiler — var olan ~9-13 topic (STREAM+DLQ) için tek seferlik bir reassignment runbook'u ayrıca gerekir.

**Trade-offs:** 3 broker, local dev-compose'ta bile +2 container (CPU/RAM) ve KRaft controller quorum'unun 3 node'a çıkması anlamına gelir. Bugünkü 3-kameralık ölçekte bu maliyetin karşılığı yok — GAP #8'in kendi "yalnızca gerçek üretim ölçeğinde" notuyla tutarlı, bu yüzden erteleniyor.

**Consequences (uygulanırsa):** `docker-compose.yaml`'a `kafka-broker-2`/`kafka-broker-3`, `KAFKA_CONTROLLER_QUORUM_VOTERS` güncellemesi, `KAFKA_DEFAULT_REPLICATION_FACTOR` env'i 3'e, var olan topic'ler için reassignment runbook'u.

### Alt-karar 2 — GAP #14: WS fan-out → Redis Pub/Sub relay

**Durum: Çözüldü (selfpark-backend PR #23, 2026-12-04 merge).**

**Decision:** Redis Pub/Sub relay (kullanıcı onayı, 2026-12-03) — ADR-007'nin zaten öngördüğü tetikleyici an: "ADR-006 tamamlanıp gerçek bir yatay ölçekleme ihtiyacı ortaya çıktığında Redis Pub/Sub eklenir." Ayrı bir Kafka fan-out topic'i alternatifi reddedildi — her instance'ın TÜM delta'ları tüketmek zorunda kalması (gereksiz yük tekrarı) ve ADR-007'nin zaten kaydedilmiş kararını görmezden gelmesi nedeniyle.

**Mekanizma (implementasyon zamanında netleşecek, bu ADR olası yolu kaydediyor):** Gerçek bir STOMP broker relay (RabbitMQ) DEĞİL — Redis'i ikinci bir dağıtım katmanı olarak kullanmak: `CameraSlotChangeConsumer` kendi `SimpMessagingTemplate`'ine yazmanın yanında aynı payload'ı Redis'e `publish` eder; her instance kendi `RedisMessageListenerContainer`'ıyla dinler ve SADECE kendi bağlı WS session'larına dağıtır. RabbitMQ eklemeden Redis Pub/Sub ile aynı sonucu (instance'lar-arası fan-out) almak "en az karmaşıklık" ilkesiyle tutarlı.

**Trade-offs:** Redis Pub/Sub kalıcı değildir (ADR-007'de zaten not edildi) — bir instance Redis'e bağlı değilken mesaj kaybolursa, o instance'a bağlı WS client'ları güncellemeyi WS'den kaçırır (REST ile hâlâ çekilebilir, anlık değil). Kafka'nın yerine geçmiyor, sadece son-kilometre WS dağıtımı.

**Consequences:** Yeni bileşen: Redis (`docker-compose.yaml`'a `redis` servisi). `CameraSlotChangeConsumer`'a Redis publish adımı + her instance'ta bir dinleyici eklenir. STOMP subscription yetkilendirmesi (ADR-007'de "ayrıca denetlenmeli" diye işaretlenmişti) bu PR'a dahil edilmeli.

**Yeniden değerlendirme (2026-12-04):** Bu kararın iki varyantı — instance başına benzersiz `groupId`'li ikinci bir Kafka consumer, ve `assign()` ile grup/committed-offset kullanmayan elle yazılmış bir poll-loop — implementasyon (PR #23) zaten açıkken tekrar maliyet-fayda analizine sokuldu. Sonuç değişmedi: her iki varyant da aynı read-amplification profilini taşıyor (bugün `application.yml`'de her topic `default-partitions: 1`, yani paylaşılan `selfpark-group` zaten tek anda sadece BİR replikayı aktif tüketici yapıyor — R benzersiz-grup'lu consumer R× fetch'i AYNI partition leader broker'a yükler), Redis'le aynı "durabilite kazancı sıfır" garantisine sahip (ikisi de best-effort, replay yok), ve Kafka-kaynaklı olmayan 5 REST-tetiklemeli broadcast'e (personel/parkInfo/giriş-çıkış) hiç genişlemiyor — Redis'in trivially genişleyebildiği yer. PR #23 mimari olarak değiştirilmeden merge edilmeye uygun kabul edildi; bu not, aynı soru yeni bir bilgi olmadan üçüncü kez açılmasın diyedir.

### Alt-karar 3 — GAP #15: MQTT girişi → Tek-aktif-bridge (leader election)

**Durum: Çözüldü (selfpark-backend PR #44, 2026-12-09/10; takip düzeltmeleri PR #46/#47).**

**Decision:** Tek-aktif-bridge (kullanıcı onayı, 2026-12-03) — sadece BİR backend instance MQTT broker'a (mosquitto) bağlanır, diğerleri pasif kalır. GAP analizinin kendi önerisi olan "clientId benzersizleştir" alternatifi tek başına YETERSİZ — MQTT pub/sub'da paylaşılan subscription olmadan her mesaj TÜM bağlı client'lara gider (N instance = her event N kere işlenir); "clientId benzersizleştir + `$share/` shared subscription" alternatifi de reddedildi, çünkü mosquitto'nun bunu MQTTv3.1.1 client'lar için güvenilir desteklediği doğrulanmamış, ve bu projenin tekrarlanan "kanıtlanmamış/doğrulanmamış bir broker-özel davranışa bağımlı kalma" karşıtı tercihiyle (ADR-006/007'nin reddettiği alternatiflerle aynı mantık) tutarsız.

**Mekanizma:** Postgres tabanlı lease (`SELECT ... FOR UPDATE SKIP LOCKED` ile kilitlenen tek satırlı bir leader tablosu + periyodik heartbeat/renew). Lease'i tutan instance MQTT adapter'ı (`MessageProducer.start()`) aktif eder, diğerleri pasif kalır (`stop()`); lease süresi dolup yenilenmezse başka bir instance devralır. ZooKeeper/etcd tabanlı leader election alternatifi reddedildi — Postgres zaten var, yeni bir operasyonel bileşen gerektirmiyor.

**Trade-offs:** Lease'i tutan instance çökerse, yeni lider seçilene kadar (lease timeout, örn. 10-15s heartbeat + 30s timeout) MQTT girişi durur — kısa ama sıfır değil. Tamamen aktif-aktif bir modelden (duplicate-delivery riskiyle gelirdi) daha güvenli, ama "anlık" değil.

**Consequences:** `manualAcks=true` + senkron Kafka send sıralaması (GAP #15'in orijinal önerisi) artık GEREKSİZ — tek-aktif modelde zaten tek bir instance var, aynı anda iki yazım riski yok; bu bir basitleşme. `mqtt.client.id` sabit kalabilir (tek instance bağlandığı için çakışma riski yok). Yeni: lease tablosu + scheduler + MQTT adapter'ın runtime start/stop'a bağlanması.

> **Gerçekleşen (PR #44, 2026-12-09/10):** `mqtt.client.id` sabit kaldığı doğru çıktı. Ancak mevcut manuel ack (PR #34/C1, Kafka ack'i MQTT ack'inden önce bekleten mekanizma) "gereksiz" diye KALDIRILMADI — tek-aktif modelde de korundu, iki korumanın (lease + manuel ack) birlikte çalışması tercih edildi. Detay: `OPEN_ITEMS.md` satır 23 (OI-O), bileşen (b).

**İlginç bulgu (bu paketin kapsamı değil, not edilmeye değer):** Aşama 7'nin `(epoch,seq)` koşullu upsert'i, aktif-aktif alternatifte oluşacak duplicate-delivery'yi DB seviyesinde zaten zararsız kılıyordu (aynı `(epoch,seq)` ile gelen ikinci bir yazım `WHERE (epoch,seq) daha yeni` koşuluna çarpıp no-op olurdu) — bu, tek-aktif-bridge'in "zorunlu" değil "daha az karmaşık ve öngörülebilir" olduğu için seçildiğini gösteriyor, DB bütünlüğü için aktif-aktif de teknik olarak güvenli olurdu (sadece MQTT/Kafka yükü ve DLQ gürültüsü N'e katlanırdı).

**Rejected Alternatives:** "Şimdi implement et" (kapsam sorusu) — kullanıcı reddetti, GAP #8'in kendi "yalnızca gerçek üretim ölçeğinde" notuyla tutarlı. Ayrı Kafka fan-out topic'i (GAP #14) — ADR-007'nin kararını görmezden gelirdi. clientId benzersizleştirme + shared subscription (GAP #15) — doğrulanmamış broker davranışına bağımlılık.

---

## ADR-015: GAP #18 — `notifyInterestedUsers`/`notifyOccupancyFilled` Hedefleme (Park Subscription Modeli) (Çözüldü — 2026-12-03, selfpark-backend PR #14+#15)

> **Status update (2026-12-08 doküman hijyeni turu): Uygulandı ve kapatıldı.**
> `ARCHITECTURE_GAP_ANALYSIS.md` madde 18 PR #14+#15 ile çözüldü, deploy
> sonrası sağlık kontrolüyle doğrulanmış olarak kayıtlı (2026-12-03); bu
> ADR'nin başlığı o tarihten sonra güncellenmemiş kalmıştı — Context/Decision
> metni aşağıda tarihsel kayıt olarak bırakıldı.

**Not (konum düzeltmesi):** `ARCHITECTURE_GAP_ANALYSIS.md` madde 18'in kod referansı (`ParkOccupancyManager.java:267-270`) stale — GAP #16/17 PR'ında (PR #11) bu iki hook `ParkOccupancyManager`'dan `OccupancySocketNotifier.java:55-69`'a taşındı, gap satırı güncellenmemiş kalmıştı.

**Context:** `OccupancySocketNotifier.onSlotOccupancyChanged` (AFTER_COMMIT) iki yöne de log-only stub çağırıyor: `becameAvailable` → `notifyInterestedUsers`, `becameOccupied` → `notifyOccupancyFilled`. İkisi de aynı TODO-stub konvansiyonunu taşıyor ("hedefleme/abonelik kuralı henüz tanımlı değil") — ikisinin de çözümü aynı eksik parça: **hangi kullanıcıların bir `parkInfoId` ile ilgilendiğini tutan bir tablo yok.**

Mevcut altyapı taraması:
- `NotificationToken(id, userId: String, token, registeredDateTime)` — sadece cihaz push-token'ını `userId`'ye bağlıyor, `parkInfoId` alanı yok.
- `POST /api/v1/notificationToken` — `SecurityConfiguration.java:75,84` ile **`.permitAll()`**, login/JWT gerektirmiyor; `userId` client'ın gönderdiği serbest bir string, gerçek `User` entity'sine FK değil.
- `FirebaseMessagingService.sendNotificationByToken` — token bazlı gönderim zaten çalışıyor, sadece "kime gönder" kararı eksik.
- `models.user.User` entity'si var (gerçek login/JWT akışı için), ama `notificationToken` akışı bugün BUNA hiç dokunmuyor — iki dünya (kayıtlı kullanıcı vs anonim push-token sahibi) şu an kasıtlı/fiilen ayrık.

**Problem (kullanıcı tarafından netleştirildi, 2026-12-03):** Bir parkla "ilgilenen" kişi sistemde kayıtlı bir hesap sahibi OLABİLİR ama olmak ZORUNDA değil — ilk ele alışta bu, hedefleme kimliğinin FK'siz/anonim olması gerektiği şeklinde yorumlanmıştı.

**Not (düzeltme, aynı gün):** Kullanıcı mobil app akışını netleştirdi — bir kullanıcı parkı seçip boş slotları görebilmesi için uygulamada ZATEN authenticate olmuş bir oturum açmış olacak; abonelik isteği de bu oturumun `Principal`'ı ile atılacak. Yani bu ÖZEL akış (park seçip abone olma) için anonim/FK'siz kimlik senaryosu gerçekçi değil — aşağıdaki Options/Decision bu netleşmeyle güncellendi.

**Options:**
1. Yeni abonelik tablosu, `NotificationToken.userId` ile AYNI gevşek (FK'siz) string kimlik üzerinden — `notificationToken`'ın anonim-dostu deseniyle tutarlı ama kullanıcının netleştirdiği gerçek akışla (zaten authenticate) örtüşmüyor.
2. **Abonelik kaydını gerçek `User` entity'sine FK ile bağla, `userId`'yi request body'den DEĞİL `@AuthenticationPrincipal`'dan al** (seçilen) — `PaymentController.not3dSecure`'ın zaten kullandığı `@AuthenticationPrincipal AuthenticatedUser user` → `user.getId()` paterniyle birebir aynı.
3. Kalıcı abonelik tablosu yerine ephemeral hedefleme: sadece o an `/topic/parkOccupancy/{id}`'e WS ile bağlı session'lara push dene.

**Decision:** Seçenek 2. Seçenek 1 artık reddedildi — kullanıcının netleştirdiği gerçek akışta (park seçme/occupancy görme zaten login gerektiriyor) `userId`'yi client'tan serbest bir alan olarak almak gereksiz bir güvenlik açığı olurdu (başka bir kullanıcının id'siyle sahte abonelik oluşturulabilirdi); mevcut `PaymentController` emsali zaten gerçek `User` FK + `Principal` paternini kanıtlıyor. Seçenek 3 reddedildi — push bildiriminin TÜM amacı kullanıcı uygulamayı/WS bağlantısını açık tutmasa da bildirim alması (ADR-006/007'nin WS'i "anlık, kalıcı değil" olarak sınırlamasıyla aynı mantık); sadece o an bağlı session'ları hedeflemek push'u WS broadcast'in (zaten var) gereksiz bir kopyasına indirger.

**Mekanizma (implementasyon zamanında netleşecek, bu ADR olası yolu kaydediyor):**
- Yeni tablo: `park_subscription(user_id BIGINT NOT NULL REFERENCES _user(id), park_info_id BIGINT NOT NULL REFERENCES park_info(id), created_at, PRIMARY KEY(user_id, park_info_id))` — gerçek FK, `User.id` (`Long`) ile aynı tip.
- Yeni, authenticated REST endpoint'leri (`PaymentController`'ın `@PreAuthorize("hasAnyRole('USER','MANAGER','ADMIN')")` + `@AuthenticationPrincipal AuthenticatedUser user` paterniyle): `POST /api/v1/parkSubscriptions {parkInfoId}` (opt-in, `userId` body'den DEĞİL principal'dan), `DELETE /api/v1/parkSubscriptions/{parkInfoId}` (opt-out).
- `OccupancySocketNotifier.notifyInterestedUsers`/`notifyOccupancyFilled`: log-only stub yerine `ParkSubscriptionDao.findAllByParkInfoId(parkInfo.getId())` ile `userId` (`Long`) listesi çekilir; her `userId` için `NotificationTokenDao.findAllByUserId(String.valueOf(userId))` ile token(lar) bulunur (bkz. Trade-offs — tip dönüşümü); her token için `FirebaseMessagingService.sendNotificationByToken` çağrılır.
- Gönderim `AlertNotificationService.processAnomalyAlert`'in zaten kullandığı `@Async("taskExecutor")` paterniyle asenkron yapılır — AFTER_COMMIT listener'ın WS broadcast'ini (zaten aynı metodda, önce çalışıyor) FCM ağ çağrısı için bloke etmemesi için; bir token'ın gönderimi patlarsa (zaten `FirebaseMessagingService`'in kendi `catch`'i var) diğer token'ları etkilememeli.

**Trade-offs:** `NotificationToken.userId` (`String`, `.permitAll()`, FK'siz) ile yeni `park_subscription.user_id` (`Long`, authenticated, `User` FK'li) arasında tip farkı var — join için `String.valueOf(userId)` dönüşümü yapılacak. Kullanıcı doğruladı (2026-12-03): mobil app `notificationToken` kaydı sırasında userId alanına zaten authenticate olmuş kullanıcının gerçek id'sini string olarak gönderiyor — dönüşüm güvenli, ek doğrulama/iş kalemi gerekmiyor. Abonelik yönetimi (opt-in/opt-out UI) bu ADR'nin kapsamı dışında.

**Consequences (uygulanırsa):** Yeni Flyway migration'ı (`park_subscription` tablosu), yeni `ParkSubscription` entity + `ParkSubscriptionDao`, yeni `ParkSubscriptionController` (iki endpoint, authenticated + `@PreAuthorize`), `OccupancySocketNotifier`'da iki metodun log-only gövdesi gerçek gönderimle değiştirilir + `@Async` task executor bağımlılığı eklenir. `ARCHITECTURE_GAP_ANALYSIS.md` madde 18 (ve madde 6'nın notifyOccupancyFilled notu) bu ADR'ye referans verecek şekilde güncellenir.

**Rejected Alternatives:** `NotificationToken.userId` ile aynı FK'siz/anonim string kimlik (Seçenek 1) — ilk yorumlamada "ilgilenen kişi kayıtsız da olabilir" varsayımına dayanıyordu, kullanıcının gerçek app akışını netleştirmesiyle (zaten authenticate) geçersiz kaldı. Ephemeral/WS-session-bazlı hedefleme (Seçenek 3) — push'un WS'den bağımsız olma amacını ortadan kaldırırdı.

---

## ADR-016: Redis Snapshot Cache — `parkOccupancy` okumalarını DB yükünden ayırma (GAP #24) (TAMAMLANDI — PR #32 merge edildi ve deploy edildi, 2026-12-08)

**Onay durumu (2026-12-04):** 2026-12-04 doğrulama turunda eksik bulunan 3 madde
(aggregate version, Lua ile atomik version-kontrolü + HSET + PUBLISH, istemci
version-boşluğu tespiti) kullanıcı onayıyla aşağıya eklendi — ADR artık
**onaylı tasarım**, uygulamaya (kod) henüz geçilmedi.

> **Durum notu (2026-12-08, 2026-12-09'da güncellendi):** Uygulama
> `selfpark-backend` PR #32 ile **merge edildi ve deploy edildi** —
> cache-aside okuma, tek Lua script
> (version+HSET+PEXPIRE+PUBLISH), AFTER_COMMIT'te tek birleşik listener,
> single-flight okuma ve 5 dakikalık TTL koda geçmiş durumda. **"Madde 1"
> (aggregate version'ın wall-clock yerine park başına monotonik bir DB sayacına
> taşınması) de TAMAMLANDI** — aşağıdaki "Aggregate version (A3)" bölümündeki
> eski wall-clock tasarımı artık geçerli değil, bölümün altındaki "Revize
> (2026-12-08)" notuna bakın. PR #32'ye ayrıca code review'da (medium) bulunan
> 2 düzeltme eklendi: (1) `ParkOccupancyManager.loadSingleFlight`'taki
> self-invocation ("this." çağrısı) Spring AOP proxy'sini bypass ettiği için
> `@Transactional(isolation = REPEATABLE_READ)`'i sessizce atlıyordu — `@Lazy`
> self-injection (`self` alanı) ile düzeltildi; (2) `upsertSlotLayout` hiçbir
> entry yazılmasa da (tümü sahiplik nedeniyle reddedilse/layout boşsa)
> `occupancy_version`'ı artırıp event yayınlıyordu — `anyWritten` kapısı
> eklendi. Her iki düzeltme de "önce kaldırıp testin gerçekten kırıldığını
> kanıtla, sonra geri ekle" yöntemiyle doğrulandı. Bu notlar PR #32 merge
> edilince gözden geçirilecek.

**Context:** Redis'in ADR-014/GAP #14'teki rolü (Pub/Sub — WS fan-out, veri saklamaz) ile bu ADR'nin rolü (key-value — snapshot cache) birbirinden farklı: biri "push" (broadcast fan-out), bu "pull" (REST + WS subscribe-time snapshot okuması). `ParkOccupancyManager.getOccupancy()` her çağrıda doğrudan Postgres'i okuyor (`ARCHITECTURE_GAP_ANALYSIS.md` madde 24); amaç, istemci/poll sıklığı büyüdüğünde bu okumaları DB'den ayırmak. Kafka → consumer (sahiplik + `(epoch,seq)` koşullu upsert, Postgres commit) → AFTER_COMMIT akışı zaten var (Aşama 7); bu ADR sadece AFTER_COMMIT'in sonuna bir Redis adımı ekliyor. Postgres doğruluk kaynağı kalır, Redis türetilmiş/fail-open bir katmandır.

**Options:** (1) Cache-aside + event-driven invalidation (evict), (2) Event-driven refresh (write-through'a benzer ama tek bir listener'da, evict değil, DB'den okuyup Redis'e yazma), (3) Write-through (her yazım yolu kendi Redis yazımını yapar), (4) Sadece TTL.

**Decision:** Seçenek 2. Seçenek 1 (evict) reddedildi — yoğun bir parkta saniyede birden fazla slot değişimi varsa, her değişiklikte sadece silmek, bir sonraki okumanın (muhtemelen aynı anda birden fazla istemciden) DB'ye aynı anda düşmesine (cache stampede) yol açar; event-driven refresh aynı tetikleyiciyi kullanıp DB'den BİR KEZ okuyup Redis'e yazdığı için bu riski taşımaz. Seçenek 3 (write-through) reddedildi — A9'da doğrulanan 7 yazım yolunun (aşağıda) her birine ayrı ayrı Redis yazımı dağıtılırdı, event-driven refresh ise tek bir merkezi listener'da kalır. Seçenek 4 (sadece TTL) reddedildi — gereksiz yere büyük bir staleness penceresi kabul ederdi, event zaten var.

**Mekanizma:**
- Key: `snapshot:park:{parkInfoId}` → bir Redis **Hash** (`payload` alanı: `ParkOccupancyDTO` JSON'u, `WsFanoutPublisher`'ın kullandığı aynı Jackson `ObjectMapper`'la; `version` alanı: aşağıdaki aggregate version).
- `ParkOccupancyManager.getOccupancy()` cache-aside sarmalayıcı: Redis'te varsa `HGET ... payload`'dan oku, yoksa (miss veya Redis erişilemez — A6 ile aynı fail-open disiplini) DB'den oku ve dönerken Redis'e yazmayı DENE (yazım başarısız olursa sadece log+metrik, isteği patlatma).
- Yeni `ParkOccupancySnapshotCacheRefresher` (`@EventListener`/`@TransactionalEventListener(AFTER_COMMIT)`, `OccupancySocketNotifier` ile AYNI noktada tetiklenir, ayrı bean): `SlotOccupancyChangedEvent` geldiğinde `getOccupancy(parkInfoId)`'i DB'den YENİDEN hesaplar (mevcut `ParkOccupancyManager.buildDto` yolunu kullanır) ve aşağıdaki Lua script'iyle atomik olarak yazar. Aynı listener yeni `ParkInfoChangedEvent`'i de dinler (bkz. A9).
- TTL: 10 saniye (sadece güvenlik ağı — refresh event'i kaçırılırsa veya Redis/uygulama arada yeniden başlarsa en fazla 10s bayat veri).
- `ParkOccupancyController` ve `ParkOccupancySubscriptionSnapshotListener`'da HİÇBİR değişiklik gerekmiyor — ikisi de zaten sadece `getOccupancy()` üzerinden gidiyor (A8'de doğrulandı).

**Aggregate version (A3):** `ParkOccupancyDTO`'ya kalıcı/DB'de saklanan bir alan EKLENMİYOR (migration gerektirmez) — version sadece Redis'teki cache girdisinin kendi alanı, `System.currentTimeMillis()` (refresh anının duvar saati, milisaniye). Amaç DB'de bir doğruluk kaynağı olmak değil, SADECE Redis yazımını "en son kazanır" yarışına karşı korumak (bkz. A4). **Kısıt (bilerek kabul edildi):** duvar saati tek bir instance içinde monotonik ama birden fazla backend instance'ı arasında saat kayması (clock skew) varsa teorik olarak bozulabilir — bu cache zaten fail-open/best-effort olduğu için (Postgres doğruluk kaynağı kalıyor) bu risk kabul edilebilir; kesin bir garanti gerekseydi `park_slot_state`'in `(epoch,seq)` çiftinden türetilen bir aggregate sayaç gerekirdi, bu ADR'nin kapsamına girecek karmaşıklığı (tüm slotların epoch/seq'ini tek bir karşılaştırılabilir sayıya indirgeme) bu turda haklı bulmuyoruz.

> **Revize (2026-12-08):** Yukarıdaki wall-clock tasarımı ve "bilerek kabul
> edilen" clock-skew kısıtı PR #32'de TERK EDİLDİ. `ParkOccupancyDTO.version`
> artık `park_info.occupancy_version` adında, park başına monotonik bir DB
> sayacı (migration `V025`, `BIGINT NOT NULL DEFAULT 0`) — her gerçek kabul/
> değişiklikte (`processDetection`/`applySlotChange`/`upsertSlotLayout`/
> `recomputeAndPublishOccupancy` kabul dalları, `ParkInfoController.add`/
> `updateParkInfo`) native bir `UPDATE ... SET occupancy_version =
> occupancy_version + 1` ile atomik olarak artırılır. Okuma tarafı da
> (`ParkInfoDao.findOccupancyVersion`) native/scalar bir `SELECT` —
> Hibernate'in asla kapatılamayan 1. seviye (Session) cache'ini KASITLI olarak
> bypass eder; sebep: OSIV açıkken (bu projenin varsayılanı, `application.yml`'da
> açıkça kapatılmamış) `OccupancySocketNotifier`'ın AFTER_COMMIT dinleyicisi
> isteğin Session'ını paylaşabilir, bu durumda bellekteki `ParkInfo` entity'si
> artırımdan ÖNCEKİ bayat `occupancy_version` değerini taşıyabilirdi.
> `loadOccupancyFromDatabase` ayrıca `@Transactional(isolation = REPEATABLE_READ)`
> taşıyor — capacity/version/slot okumaları (3 ayrı sorgu) aynı DB anlık
> görüntüsüne bağlanır; bunun gerekçesi, iki ayrı okumanın "muhtemelen bir
> sonraki doğru yazımla kendini düzeltir" varsayımının güvenilir olmaması
> (yanlış/yanlış-zamanlı bir (version, içerik) çiftinin, doğru veri aynı/daha
> düşük bir version'la gelirse Lua guard'ı tarafından KALICI olarak reddedilebilmesi).
> Bu değişiklik gerçek Postgres+Redis'e karşı iki yeni entegrasyon testiyle
> (persistence-context eşleşmesi, REPEATABLE_READ'in eşzamanlı bir yazımı
> görmediğinin kanıtı — izolasyon kaldırılınca testlerin GERÇEKTEN kırıldığı
> doğrulanarak) kanıtlandı.

**HTTP ETag (A8):** `ParkOccupancyDTO.updatedAt` ZATEN var (`ParkOccupancyManager.buildDto`, tüm slotların `detectedAt`'ından max alınarak hesaplanıyor — A8'de doğrulandı, yeni alan gerekmiyor); HTTP `ETag`/`Cache-Control` bu alandan türetilir (örn. `updatedAt.toEpochSecond()`'un hash'i) — yukarıdaki cache-içi `version` alanıyla KARIŞTIRILMAMALI, ikisi farklı amaçlara hizmet eder (ETag → HTTP katmanı, version → Redis yazım yarışı koruması).

**Lua ile atomik version-kontrolü + HSET + PUBLISH (A4):** Refresh listener düz `SET`/`HSET` yerine şu script'i `EVAL` eder (KEYS[1]=cache key, KEYS[2]=değişiklik kanalı `snapshot:park:{id}:changed`, ARGV[1]=yeni version, ARGV[2]=JSON payload):
```lua
local currentVersion = tonumber(redis.call('HGET', KEYS[1], 'version') or '0')
local newVersion = tonumber(ARGV[1])
if newVersion > currentVersion then
  redis.call('HSET', KEYS[1], 'version', newVersion, 'payload', ARGV[2])
  redis.call('PUBLISH', KEYS[2], ARGV[2])
  return 1
end
return 0
```
Bu, `HGET`+karşılaştırma+`HSET`+`PUBLISH`'i TEK bir atomik Redis komutuna indirir — iki `AFTER_COMMIT` tetiklemesi (örn. aynı parkın farklı slotları için eşzamanlı commit'ler) yarış durumuna düşüp ESKİ bir sonucun YENİ bir sonucun üzerine yazmasını engeller. `snapshot:park:{id}:changed` kanalı bugün hiçbir subscriber'ı yok (ADR-014'ün WS fan-out kanalından BAĞIMSIZ, ayrı bir kanal) — ileride cache'e doğrudan abone olmak isteyen bir iç bileşen için hazır bırakılıyor, bu ADR'nin bugünkü kapsamında zorunlu bir tüketici yok.

**İstemci version-boşluğu tespiti (A5):** Bugünkü WS mesajları (ADR-014) zaten TAM bir `ParkOccupancyDTO` taşıyor (delta değil) — bu yüzden "boşluk" istemci için VERİ KAYBI anlamına gelmez, her mesaj kendi başına yeterli/doğru bir anlık görüntüdür. İstemci sözleşmesi: (1) son uygulanan `version`'ı yerel olarak sakla; (2) gelen mesajın `version`'ı ≤ son uygulanana ise mesajı YOK SAY (eski/sıra dışı — Lua script zaten cache'in kendisini bu durumdan koruyor, ama WS fallback yayınında - A6 - farklı instance'lara düşen mesajlar sırayla gelmeyebilir, istemci kendi tarafında da bu kontrolü tekrarlamalı); (3) version'ı büyük bir SIÇRAMAYLA ilerlese de (ara mesajlar kaçmış olsa da) MEVCUT mesaj zaten tam bir anlık görüntü olduğu için yeniden senkronizasyon gerekmez; (4) istemci yalnızca WEBSOCKET BAĞLANTISI KOPUP YENİDEN KURULDUĞUNDA (reconnect/resubscribe) önce `GET /parkOccupancy/{id}` ile REST'ten taze bir anlık görüntü çeker, WS'i sadece o andan sonraki CANLI kuyruğun bir optimizasyonu olarak görür — WS asla tek doğruluk kaynağı sayılmaz.

**Redis kesintisi (A6 ile aynı disiplin):** Cache miss/Redis erişilemez → DB'den oku, isteği HİÇBİR ZAMAN patlatma (fail-open okuma). Redis'e yazım başarısız olursa (refresh listener'da) sadece log+metrik — SlotOccupancyChangedEvent'in kendisi (WS fan-out, A6'da zaten düzeltildi) bundan etkilenmez, iki mekanizma birbirinden bağımsız hata izolasyonuna sahip. Redis geri geldiğinde cache "ilk okumada ısınır" (lazy, toplu bir warm-up işi YOK) — bir sonraki `getOccupancy()` çağrısı miss alır, DB'den okur, Redis'e yazar.

**Roller arası ayrım (A7):** Anahtar önekleri farklı (`snapshot:park:{id}` vs ADR-014'ün `ws:` kanalı — tam adı implementasyon zamanında netleşecek), ayrı Micrometer metrikleri (`snapshot_cache_hit_total`/`snapshot_cache_miss_total`/`snapshot_cache_write_failed_total` — mevcut kod genelinde tek bir `selfpark_`/ortak önek YOK, C1'de not edildi, bu metrikler de aynı önek-siz konvansiyonu izleyecek), ayrı hata yönetimi (cache okuma/yazma hatası WS fan-out hatasından bağımsız yakalanır).

**Yazım yolları — invalidation/refresh kapsamı (A9, düzeltilmiş liste):** Doğrulanan 7 yazım yolundan 4'ü (`ParkOccupancyManager.processDetection`, `applySlotChange`, `upsertSlotLayout`, `recomputeAndPublishOccupancy`) ZATEN `SlotOccupancyChangedEvent` yayınlıyor — ek değişiklik gerekmiyor. Kalan 3'ü (`ParkInfoManager`/`ParkInfoController` katmanında, capacity/emptyCapacity'yi de değiştirebiliyor) hiçbir event yayınlamıyordu:
- `ParkInfoController.updateParkInfo` → artık (B2 güvenlik düzeltmesiyle birlikte) yeni bir `ParkInfoChangedEvent(parkInfoId)` yayınlayacak.
- `ParkInfoController.add` (yeni park oluşturma) → aynı event'i yayınlayacak (yeni parkInfoId ile — cache'te zaten yok, ama ileride tutarlılık için).
- `ParkInfoManager.update(ParkInfo)` (controller'daki mapping'siz, erişilemez `put()` metodunun tek çağırdığı dead-code service metodu) → SİLİNECEK, bu ADR'nin kapsamında değil ama aynı PR'da temizlenecek (çağıran da yok olacağı için birlikte gider).
`physical_slot_group_status` yazan `PhysicalGroupStatusConsumer` BİLEREK bu listeye dahil değil — `getOccupancy()` bu tabloyu hiç okumuyor (B1/GAP #25, ayrı bir açık madde), füzyon sonucu occupancy'ye yansıtılana kadar bu cache'in bir girdisi değil.

**Redis Streams değerlendirmesi (A10):** Fan-out (ADR-014) için zaten Pub/Sub seçildi, bu ADR onu değiştirmiyor. Bu ADR'nin kendi okuma-yolu kapsamında Streams'e hiç gerek yok — basit `GET`/`SET` yeterli, consumer-group/ACK semantiği (iş dağıtımı) burada çözülmesi gereken bir problem değil. Streams, "REST'ten tetiklenen, tam olarak bir kez yapılması gereken kısa işler" için uygun olabilir ama Kafka zaten mevcut olduğu için bu projede öncelik Kafka'da — Streams eklemek Kafka ile tekrarlayan bir iş olurdu (rejected alternatives'e not edildi).

**Redis bellek politikası (A11):** Bugün tek bir Redis (`redis:7-alpine`, `docker-compose.yaml`) hem Pub/Sub (ADR-014) hem bu cache için kullanılacak; persistence (RDB/AOF) veya `maxmemory-policy` açıkça ayarlı DEĞİL (Redis varsayılanları: `maxmemory-policy noeviction`, `maxmemory 0`/sınırsız). Bu cache verisi kaybolursa fail-open DB'ye düşer — kalıcılık gerekmiyor, bu yüzden varsayılan ayarlar bugün YETERLİ. **Uyarı:** ileride Redis'e KAYBOLMAMASI gereken bir veri (örn. gerçek bir Streams kullanım alanı) eklenirse, ayrı bir Redis instance'ı (noeviction + AOF zorunlu) gerekir — bu cache'in "best-effort, kaybolabilir" doğası o zaman aynı instance'ı paylaşmaya uygun olmayabilir.

**Trade-offs:** Redis kalıcı değil — kısa kesintide fail-open (DB'ye düşer), doğruluk kaybı yok, sadece performans. `ParkInfoController.add`/`updateParkInfo`'ya yeni event-publish hook'u eklenmesi gerekiyor, unutulursa TTL (10s) en fazla 10s bayat veri verir (sessiz veri kaybı değil, sınırlı staleness).

**Consequences:** Yeni bağımlılık yok (Redis zaten ADR-014/PR #23 ile geliyor, aynı instance paylaşılıyor; Lua script için `RedisTemplate.execute(RedisScript, ...)` - Spring Data Redis'in zaten sağladığı bir mekanizma, ek kütüphane gerekmez). Yeni kod: 1 cache-aside sarmalayıcı (`getOccupancy()` içinde), 1 refresh listener (`ParkOccupancySnapshotCacheRefresher`, Lua script'i `DefaultRedisScript` olarak yükler), 1 yeni event (`ParkInfoChangedEvent`), `ParkInfoController.add`/`updateParkInfo`'ya event-publish çağrısı, `ParkInfoManager.update(ParkInfo)` + çağıran dead-code `put()` metodunun silinmesi. İstemci tarafı (A5): mobil/web istemcinin version-boşluğu kontrolü ve reconnect-sonrası REST resync'i — bu backend ADR'sinin kapsamı dışında, ayrı bir istemci iş kalemi olarak izlenmeli.

**Rejected Alternatives:** Cache-aside + evict (Seçenek 1, cache stampede riski). Write-through (Seçenek 3, 7 yazım yoluna dağılmış coupling). Sadece-TTL (Seçenek 4, gereksiz staleness). Redis Streams bu ADR'nin okuma-yolu kapsamı için (Kafka ile tekrarlayan iş).

---

## Kaynaklar (Section 8 doğrulaması)

- Kafka idempotent producer gereksinimleri (`acks=all`, `retries>0`, `max.in.flight.requests.per.connection≤5`): [Confluent — Optimizing for Durability](https://docs.confluent.io/cloud/current/client-apps/optimizing/durability.md), [Conduktor — Idempotent Producers](https://docs.conduktor.io/learn/advanced/producers/idempotent-producers)
- SQLite tek-yazıcı modeli ve WAL dayanıklılığı: [sqlite.org/isolation.html](https://sqlite.org/isolation.html), [sqlite.org/wal.html](https://www.sqlite.org/wal.html)
- MQTT QoS/retained message semantiği: [NATS — QoS, sessions, and retained messages](https://docs.nats.io/learn/mqtt/qos-sessions-and-retained), [MQTT v3.1 protokol referansı](https://public.dhe.ibm.com/software/dw/webservices/ws-mqtt/mqtt-v3r1.html)
- Avro şema evrimi (map value tipi dahil, genel promosyon kuralları): [Confluent — Schema Evolution and Compatibility](https://docs.confluent.io/platform/current/schema-registry/fundamentals/schema-evolution.md), [Expedia — Practical Schema Evolution with Avro](https://medium.com/expedia-group-tech/practical-schema-evolution-with-avro-c07af8ba1725)

> Not: Yukarıdaki web kaynakları ikincil/vendor dokümantasyonudur (arama, resmi Apache Kafka/Avro spesifikasyon sayfalarının tam metnini döndürmedi); ADR'lerdeki iddialar bu kaynaklarla tutarlı ama kritik bir üretim kararından önce resmi Apache Kafka/Avro spesifikasyonlarıyla çapraz doğrulanması önerilir.
