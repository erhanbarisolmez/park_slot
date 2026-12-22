# NAMING_CONVENTIONS.md — Kafka / metrik / event metadata adlandırma kuralları

> Bu doküman mevcut kod ve `selfpark-backend-v0-main/src/main/resources/application.yml`
> taraması sonucunda yazıldı (2026-12-04). Amaç: zaten var olan, kısmen tutarlı
> deseni belgelemek ve tespit edilen sapmaları düzeltmek — sıfırdan yeni bir
> şema dayatmak değil.

## 1. Kafka topic adlandırması

**Kural:** `{domain}.{tür}.{isim}.v{n}` (bkz. `application.yml:163` kendi yorumu).

- `domain`: `smartlock`, `selfpark` (bugünkü iki gerçek domain).
- `tür`: `mqtt` (edge'den gelen ham event), `event` (iş olayı), `anomaly` (anomali sinyali).
- `isim`: camelCase entity/akış adı.
- `v{n}`: şema versiyonu — bugün neredeyse her yerde `v0`; sadece
  `selfpark.mqtt.cameraDetection.v1`/`selfpark.mqtt.cameraSlotChanged.v1` `v1`
  (Aşama 7/epoch-seq alanı eklenince bump edildi, kodda ayrıca belgeli bir
  "ne zaman bump edilir" kuralı yok — bu doküman bu kuralı netleştiriyor:
  **geriye uyumsuz bir alan/anlam değişikliğinde `v{n}` artırılır**).

**Örnekler (uygun):** `smartlock.mqtt.sensorData.v0`, `smartlock.event.deviceOperations.v0`,
`selfpark.event.parkEntry.v0`, `selfpark.mqtt.cameraSlotChanged.v1`,
`selfpark.anomaly.physicalGroupStatus.v0`.

**Sapmalar (tespit edildi, düzeltilmesi önerilir — ayrı bir PR, bu dokümanın kapsamı
sadece tespit etmek):**
- `anomaly.detection.event.alerts.v0`/`anomaly.detection.event.batch.v0`/
  **`anomaly.detection.event.metrics.v0`** (2026-12-17: üçüncü topic eklendi,
  `application.yml` ile doğrulandı — önceki liste bunu atlamıştı) — 4 segment
  (`anomaly.detection` bileşik bir domain gibi davranıyor). Önerilen düzeltme:
  domain `anomaly`, isim `alerts`/`batch`/`metrics` → `anomaly.event.alerts.v0`/`anomaly.event.batch.v0`/`anomaly.event.metrics.v0`.
- `anomaly.detection.v0` — sadece 2 segment, `tür`/`isim` ayrımı yok. Önerilen:
  `anomaly.anomaly.detected.v0` yerine muhtemelen `anomaly.event.detected.v0`
  (gerçek düzeltme topic'i kullanan tüketicilerle birlikte, tek bir PR'da
  yapılmalı — bu doküman sadece sapmayı kaydediyor).

## 2. Kafka consumer group ID

**Kural (gözlemlenen, sayı azlığından ötürü kesin değil):** `selfpark-{amaç}`.

Bugün sadece 3 gerçek değer var: `selfpark-group` (ana, TÜM event topic'leri
için paylaşılan — domain bazında ayrılmamış), `selfpark-dlq-group`,
`selfpark-anomaly-detection` (Kafka Streams `application-id`, fonksiyonel
olarak bir group id). **Not:** `selfpark-group`'un domain-bazsız olması
(smartlock VE selfpark event'leri aynı group'ta) Bölüm C3'ün (domain bazlı
hata politikası) ön koşullarından biri — ayrı bir iş kalemi, bu dokümanın
kapsamı dışında.

## 3. Micrometer metrik adları

**Gerçek durum: önek/namespace konvansiyonu YOK.** Her metrik `{konu}_{durum}_total`
(Prometheus-style snake_case, sayaçlarda `_total` soneki) ama `selfpark_` veya
eşdeğer bir uygulama öneki hiçbir yerde yok — örnekler: `stale_event_rejected_total`,
`handler_transient_failure_attempts_total`, `dlq_consumer_deserialization_failure_total`.
**Bu doküman bir önek EKLEMEYİ zorunlu kılmıyor** (geriye dönük 10+ metriği
yeniden adlandırmak ayrı, riskli bir iş olurdu) — sadece BUNDAN SONRAKİ yeni
metriklerin de aynı `{konu}_{durum}_total` deseniyle, eklenebilecekse ilgili
alt-sistemi ayırt eden bir etiketle (`camera_code`, `topic` gibi, zaten yapılan
pattern) yazılmasını öneriyor. A6/ADR-016'daki yeni metrikler
(`snapshot_cache_hit_total`, `snapshot_cache_miss_total`,
`snapshot_cache_write_failed_total` vb.) bu deseni izliyor. (2026-12-08 düzeltmesi:
önceki örnek `ws_fanout_redis_publish_failed_total` kodda yok — ADR-016'nın
birleşik tek-listener/tek-Lua-script tasarımı cache yazımı ve WS yayınını AYNI
Redis çağrısından geçirdiği için ayrı bir `ws_fanout_*` sayacı hiç oluşturulmadı,
ikisi de ortak `snapshot_cache_write_failed_total`'a düşüyor.)

## 4. Event metadata zarfı (CloudEvents'e kısmi hazırlık)

**Zaten var olan ortak zarf** (incelenen 13 `.avsc` şemasının HEPSİNDE):
`eventId` (UUID string), `timestamp` (epoch millis — bkz. aşağıdaki NOT),
`correlationId` (nullable string), `schemaVersion` (string), `metadata`
(nullable `map<string,string>`, serbest etiketleme). `source` + `eventType`
(genellikle `metadata` içinde bir anahtar olarak) hemen hemen her yerde var,
**smartlock'un 4 şemasında (`TransactionEvent`, `LockBoxEvent`,
`LockDeviceEvent`, `PaymentEvent`) `source` YOK** — bu 4 şema yerine kendi
`eventType` alanını ayırt edici olarak kullanıyor.

**ÖNEMLİ — `timestamp` alanının anlamı TUTARLI DEĞİL, kod okunarak doğrulandı:**
- MQTT kökenli event'lerde (`CameraDetectionEventConverter`,
  `CameraSlotChangedEventConverter`, `SensorDataEventConverter`) `timestamp`,
  edge'den/sensörden gelen HAM zaman damgasından (`Instant.ofEpochMilli(timestamp)`)
  türetiliyor — bu **gerçek olay zamanı** (olay fiziksel olarak ne zaman
  gerçekleşti).
- Diğer çoğu producer'da (`ParkEntryEventPublisherService`,
  `ParkExitEventPublisherService`, anomaly detector'ların ürettiği
  `AnomalyDetectedEvent`, `PaymentEventPublisherService` vb.) `timestamp`,
  `Instant.now()` ile event'in KAFKA'YA YAYINLANDIĞI an set ediliyor — bu
  **üretim/yayın zamanı**, gerçek iş olayının (örn. ödemenin fiilen ne zaman
  gerçekleştiği) birebir aynısı OLMAYABİLİR (ağ gecikmesi, retry, batch
  işleme gibi senaryolarda farklılaşır).
- Şemalarda bu ikisini ayıran ayrı bir `occurredAt` alanı YOK — tek
  `timestamp` alanı producer'a göre iki farklı anlamı taşıyor. **Bu dokümanın
  tavsiyesi:** yeni bir şema alanı eklemeden önce (geriye uyumlu olsa da,
  13 şemanın hepsine dokunan bir değişiklik), her producer'ın hangi anlamda
  kullandığını yorum olarak şemanın/converter'ın başına not etmek — gerçek
  bir `occurredAt`/`producedAt` ayrımı ayrı bir ADR gerektirir (C2'nin kapsamı
  dışında, sadece burada kayıt altına alındı).

**Güncelleme (2026-12-22, GAP#26 çözümü) — `producedAt` alanı eklendi, bu
bölümün yukarıdaki analizi hâlâ geçerli, sadece artık bir çözümü var:**
`timestamp`'e DOKUNULMADI (yukarıdaki tutarsızlık hâlâ aynen duruyor, hiçbir
tüketici kırılmadı). Bunun yerine 13 şemanın hepsine, `timestamp`'in hemen
altına, nullable/default-null yeni bir `producedAt` alanı eklendi
(`["null", {"type": "long", "logicalType": "timestamp-millis"}]`) ve bu alan
**istisnasız her üretim noktasında** (~50 `.setTimestamp(...)` çağrısının
hepsinde, `AnomalyAlertService`'teki tek yorum-satırı/ölü kod hariç)
`Instant.now()` ile set edildi — tanım gereği tüm producer'larda TUTARLI
anlam taşır (event'in Kafka'ya yayınlandığı an). **Gelecekteki gecikme/SLA/
veri-tazeliği ölçümü işi `timestamp` yerine `producedAt`'a bakmalı** —
`timestamp`'in anlamı producer'a göre hâlâ değişken, `producedAt` değil.
Eski (bu alan eklenmeden önce üretilmiş) event'lerde `producedAt` null kalır.
Detay: `selfpark-backend-v0-main` deposundaki ilgili PR, `Event.java`'daki
`default Instant getProducedAt()` ve `ARCHITECTURE_GAP_ANALYSIS.md` madde 26.

**Kafka header kullanımı:** `correlation-id` header'ı sadece OKUNUYOR
(`CentralEventConsumer.consumeEvent`), hiçbir producer yazmıyor — correlationId
bugün sadece Avro alanı üzerinden taşınıyor (`CentralEventCoordinator`'ın
ThreadLocal'ı). Spring Kafka'nın standart `kafka_dlt-*` header'ları (DLT/hata
yönetimi) dışında custom bir header yazımı yok. W3C `traceparent`/OpenTelemetry
entegrasyonu YOK — tek cross-event korelasyon mekanizması Avro `correlationId` alanı.

## 5. Bean adları

Bilinen tek çakışma (çözüldü): `KafkaConsumerMetrics`'in varsayılan bean adı
Spring Boot Actuator'ın `KafkaMetricsAutoConfiguration`'ıyla çakışıyordu —
`appKafkaConsumerMetrics` olarak yeniden adlandırıldı (Aşama 8a). Yeni bir
`@Bean`/`@Component` eklenirken, Spring Boot'un otomatik yapılandırdığı
bean adlarıyla (özellikle `*Metrics`, `*Config` son ekleri) çakışma riski
kontrol edilmeli.
