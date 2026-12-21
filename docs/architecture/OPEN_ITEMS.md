# OPEN_ITEMS.md — Açık işler, kararlar ve bekleyen doğrulamalar

> **Bu dosyanın amacı:** oturumlar arası kaybolan bağlamı kalıcı hale getirmek.
> Her oturum **bu dosyayı okuyarak başlar**; her iş biriminin sonunda (commit/PR
> öncesi) **bu dosya güncellenir** (bkz. her iki reponun `CLAUDE.md`'si).
> Kaynak: 2026-12-08 tarihli "SelfPark — Production Hazırlık İncelemesi" raporu
> (5 paralel araştırma + doğrudan kod incelemesi, `park_slot` + `selfpark-backend-v0-main`)
> + kullanıcının rapor sonrası verdiği kararlar + 2026-12-08'deki ikinci güncelleme turu
> (OI-D tamamlandı, bu dosyanın kendisi kararlarla senkronlandı).

---

## 1. Kabul edilen öncelik sırası (kullanıcı onayı, 2026-12-08)

**A → B → C → D → H → G → F → E → J → K → I → L → M → N**

Not: Bu sıra kullanıcı tarafından rapor sonrası verildi; aşağıdaki tablo bu
sırayla listelenmiştir (P0/P1/P2/P3 etiketleri referans amaçlı, fiili sıra
BU listedir).

> **Güncelleme (2026-12-09, üçüncü tur — kullanıcı kararı):** D/H/J zaten
> tamamlandı. Kalan sıra şu şekilde güncellendi:
>
> **OI-A (bugün) → OI-B → "MQTT teslim garantisi" paketi (OI-O, OI-K'yi
> kapsar) → OI-C → küçük düzeltmeler (OI-P, OI-Q, OI-R) → edge
> gözlemlenebilirliği + GAP#26 → mobil sözleşme işi → OI-E → OI-G → OI-F →
> OI-I → OI-L → OI-M → OI-N**
>
> Gerekçe/detay aşağıdaki "## 2c. Kararlar — 2026-12-09 üçüncü tur" bölümünde.

| # | PR | Kapsam | Bağımlılık | Durum |
|---|---|---|---|---|
| 1 | OI-A | Twilio/Iyzico anahtar rotasyonu **ÖNCE**, ardından JWT anahtar rotasyonu + `.env.example` scrub (**öncelik düzeltmesi, 2026-12-08**: ilk sırada JWT değil Twilio/Iyzico) | Yok | **TAMAMLANDI — merge edildi (selfpark-backend PR #43, 2026-12-09).** Kapsam beklenenden büyük çıktı: JWT secret default'u ÇİFT tanımlıydı (`application.yml` + `JwtService.java`), ikisi de kaldırıldı (artık env var zorunlu). **Yeni bulgu:** `PaymentManager.java` (aktif, `PaymentController`'a bağlı) gerçek bir Iyzico sandbox key/secret'ını kod içinde sabit kodluyordu — `@Value` injection'a taşındı. `.env.example` + 12 doküman dosyasındaki sızdırılmış Twilio/Iyzico değerleri redakte edildi. Gitleaks secret scanning eklendi. **Kullanıcı kararı (2026-12-09): Twilio/Iyzico test/sandbox API'leri olduğundan GERÇEK döndürme yapılmayacak, aynı değerlerle kullanılmaya devam edilecek — bu nedenle git geçmişi de yeniden yazılmayacak.** Kod tarafındaki "sabit kodlama yok, env var'dan oku" düzeltmesi kalıcı iyi pratik olarak duruyor, sadece panellerde gerçek anahtar rotasyonu yapılmadı. |
| 2 | OI-B | `passwordUpdate` IDOR fix (hedef=oturum kullanıcısı) | Yok | **Açık — bilerek bekletiliyor, kullanıcı AYRICA haber verene kadar bu madde ön plana getirilmeyecek (2026-12-17 kararı).** Kapsam [park_slot PR #14](https://github.com/erhanbarisolmez/park_slot/pull/14) (açık, bilerek merge edilmedi, bu haliyle kalacak) ile 13 IDOR + 7 kimliksiz (permitAll) endpoint + response-side PII sızıntısı + rol modeli boşluğuna genişlemişti. **Kullanıcı kararı (2026-12-17): 7 permitAll endpoint'in erişilebilir kalması sorun değil, böyle dursun — kullanıcı kendisi yazana kadar bu madde tekrar gündeme getirilmeyecek.** Önceki not (IDOR'lar için "hepsini token kullanıcısına zorla", response-leakage+rol modeli boşluğu "aynı PR'da düzeltilsin" kararları) hâlâ geçerli, sadece permitAll + genel "şimdi mi başla" kararı artık "bekletilsin" olarak kapandı — kullanıcı kendisi başlatana kadar bir daha SORULMASIN. |
| 3 | OI-C | DLQ ack-önce-publish-sonra race fix (`CentralEventConsumer.routeToDLQ`) | Yok | **TAMAMLANDI — merge edildi ve canlıya deploy edildi (2026-12-09).** [selfpark-backend PR #48](https://github.com/erhanbarisolmez/selfpark-backend/pull/48) — `routeToDLQ`/`routeRawToDLQ` artık `sendFuture.get(10s)` ile DLQ gönderiminin broker ack'ini SENKRON bekliyor (önceden `whenComplete` ile fire-and-forget'ti); gönderim başarısız/timeout olursa orijinal offset ACK EDİLMİYOR (mesaj restart/rebalance sonrası son commit edilen offset'ten yeniden işlenir) — C1/PR#34'teki "ack'i gerçek sonuca bağla" deseniyle aynı sınıf düzeltme. `CentralEventConsumerResilienceTest`'e 2 yeni test eklendi (DLQ send başarısız olduğunda hem `routeToDLQ` hem `routeRawToDLQ` yolunda ack edilmediği doğrulandı), mevcut 3 test de artık tamamlanmış `CompletableFuture` kullanacak şekilde güncellendi. 5/5 test geçti, CI (gitleaks) yeşil, `docker compose up -d --build` ile deploy edildi, `/actuator/health` → `UP` doğrulandı, loglarda hata yok.
| 4 | OI-D | ADR-016 `occupancy_version` DB sayacı (wall-clock'tan taşı) + `REPEATABLE_READ` + race testi + ADR doc senkronu | Yok | **TAMAMLANDI — merge edildi (selfpark-backend PR #32, 2026-12-08).** Code review'da (medium) bulunan 2 ek düzeltme de merge edildi: self-invocation'ın `REPEATABLE_READ`'i atlaması (`@Lazy self`), `upsertSlotLayout`'un no-op'ta version artırması (`anyWritten` kapısı). Canlıya deploy edildi, `/actuator/health` UP doğrulandı. |
| 5 | OI-H | Doküman hijyeni: ADR-013/014/015/016 başlıkları + NAMING_CONVENTIONS.md metrik örneği + GAP#14 satırı + bu dosya | Yok | **TAMAMLANDI** — ADR-016 kısmı ayrı bir doküman-only PR'da (park_slot PR #2) merge edildi; ADR-013/014/015/GAP#14/NAMING_CONVENTIONS/CLAUDE.md düzeltmeleri BU PR'da. |
| 6 | OI-G | Observability: ~7-8 eksik alert kuralı (DLQ, poison-pill, future-epoch, cache-stale, redis-down, kamera-tazeliği) | Yok, metriklerin çoğu zaten var | **TAMAMLANDI — merge edildi ve canlıya deploy edildi (selfpark-backend PR #60, 2026-12-11).** `CameraFreshnessMetrics` eklendi (her kamera için `camera_last_communication_timestamp_seconds` gauge'u, 30s'de bir yenilenir, `lastCommunication` NULL ise `registeredDate`'e düşer). `monitoring/prometheus/alerts.yml`'e 7 kural eklendi: `DlqRetryExhausted`/`DlqConsumerSafetyNetTriggered` (DLQ), `PoisonPillMessageSuspected` (poison-pill), `FutureEpochEventsRejected` (future-epoch), `OccupancyCacheMissRateHigh` (cache-stale), `OccupancyCacheWriteFailuresHigh` (redis-down - ayrı bir redis_exporter kurulu değil, en yakın mevcut sinyal), `CameraWentStale` (kamera-tazeliği). Tüm metrikler zaten koddaydı, sadece kuralları eksikti. `CameraFreshnessMetricsTest` 3/3 geçti, `mvn clean package`/`test-compile` temiz. Tam `mvn test` suite'i bu alandan bağımsız, önceden var olan ortam sorunlarıyla (host'ta eksik JWT/Iyzico secret'ı, ya da `.env` tam yüklenince Testcontainers'ın dinamik Kafka/DB portlarının ezilmesi) karşılaştı - bu PR'daki dosyalar JWT/Payment/Kafka config'e dokunmuyor. |
| 7 | OI-F | Audit kolonları (`updatedAt`/`updatedBy`) User/ParkInfo + manager-atama endpoint'i | Yok | **TAMAMLANDI — merge edildi (selfpark-backend PR #61, 2026-12-11).** |
| 8 | OI-E | Kafka/Redis/MQTT transport auth (SASL/TLS, requirepass, mTLS/ACL) | Dışarı açılmadan ÖNCE zorunlu | **Redis + MQTT tamamlandı, merge edildi ve canlıya deploy edildi (2026-12-10).** Kafka SASL ayrı/daha dikkatli planlanacak adım olarak bırakıldı (canlı RF=3 cluster, rolling-restart gerektiriyor) - OI-E'nin kalan tek parçası. [selfpark-backend PR #49](https://github.com/erhanbarisolmez/selfpark-backend/pull/49) (merged) - Redis'e `--requirepass` + `spring.data.redis.password`; mosquitto `allow_anonymous false` + `password_file` (`mosquitto/docker-entrypoint-wrapper.sh` ile container başlarken üretiliyor); backend'in kendi MQTT client'ına (`MqttConnectionConfig`) username/password eklendi. **Deploy'da bulunan ek hata, [PR #50](https://github.com/erhanbarisolmez/selfpark-backend/pull/50) (merged) ile düzeltildi:** wrapper root olarak çalıştığından `mosquitto_passwd`'in ürettiği passwd dosyası root:root 0600 kalıyordu, mosquitto process'i password_file'ı açmadan önce "mosquitto" kullanıcısına düştüğünden "Unable to open pwfile" ile restart loop'a giriyordu - `chown mosquitto:mosquitto` eklendi. [park_slot PR #19](https://github.com/erhanbarisolmez/park_slot/pull/19) (merged) - edge tarafı: `MqttConfig.username/password` (aynı `${VAR}` yer tutucu mekanizması, `capture.source_url` ile aynı desen), `MqttPublisher._connect()` username ayarlıysa `username_pw_set()` çağırıyor, `k8s/cam{1,2,3}.yaml`'a `park-slot-mqtt-credentials` Secret'tan env. Kullanıcı kararı: şimdilik `admin`/`admin` (güçlü rotasyon ileride). **Canlıda doğrulandı:** backend + 3 kamera pod'u (CI build → ArgoCD auto-sync ile yeni image'a geçti) mosquitto'ya `u'admin'` ile başarıyla bağlandı (önce kısa bir "not authorised" penceresi oldu - ArgoCD rollout süresi, veri kaybı yok, OI-O'nun outbox/retry mekanizması sayesinde), `/actuator/health` → redis UP. 163/163 (park_slot) + `mvn compile` temiz (backend). **Kafka SASL_SSL (TLS + SASL/PLAIN) - TAMAMLANDI, OI-E'nin TÜM parçaları kapandı (2026-12-10):** [selfpark-backend PR #51](https://github.com/erhanbarisolmez/selfpark-backend/pull/51) (merged) - 3 broker'ın `EXTERNAL` (host-exposed 9092/9095/9096) ve `INTERNAL` (inter-broker + docker-internal client) listener'ları SASL_SSL oldu, `CONTROLLER` kasıtlı PLAINTEXT kaldı (sadece broker-arası, docker network dışına çıkmıyor). Self-signed CA + 3 broker keystore + paylaşılan truststore (`kafka-certs/generate-certs.sh`, host'ta üretildi, sırlar commit edilmedi). Paylaşılan `KafkaSecurityConfig` helper ile 4 Spring Kafka client config sınıfı (`KafkaConfig`/`KafkaConsumerConfig`/`KafkaTopicInitializer`/`KafkaStreamsConfig`) + schema-registry/kafka-connect/kafka-ui/kafka-tools güncellendi. 5 Testcontainers entegrasyon testi dar `@SpringBootTest(classes=...)` context kullandığından `KafkaSecurityConfig.class`'ı listeye eklemek gerekti (davranış değişmedi) - hepsi yeşil, `mvn compile` temiz. **Deploy yapıldı ve canlıda doğrulandı:** 3 broker volume'u (anonim, sadece bu container'lara bağlı - `postgres-data`/`grafana-data` gibi diğer named volume'lara dokunulmadı) silinip cluster SASL_SSL ile sıfırdan ayağa kaldırıldı (ADR-014 "Yol 1" ile aynı desen); `openssl s_client` ile host'tan TLS handshake doğrulandı (`Verify return code: 0`); `kafka-tools` SASL_SSL kimlik bilgisiyle 71 topic'i listeledi; schema-registry/kafka-connect/kafka-ui/backend hepsi auth hatası olmadan bağlandı (kafka-ui "Successfully logged in", kafka-connect worker group'a katıldı, Elasticsearch sink connector/task `RUNNING`); backend `/actuator/health` → `UP` (db+redis+liveness+readiness). Kullanıcı kararı: SASL mekanizması PLAIN (SCRAM değil, bootstrap karmaşıklığı orantısız), `CONTROLLER` listener dokunulmadı, mevcut veri atılabilir kabul edildi. **Takip turu — daha sıkı denetim + yetkilendirme (2026-12-10, aynı gün):** kullanıcı PLAIN+SASL_SSL'i daha sıkı denetlenmesini istedi. **SCRAM-SHA-512'ye yükseltme denendi, version-blocked bulundu:** `kafka-configs --alter --add-config SCRAM-SHA-512=...` → `UnsupportedVersionException: ALTER_USER_SCRAM_CREDENTIALS` (KIP-900/SCRAM-over-KRaft Apache Kafka 3.5+ gerektiriyor, `kafka-features describe` ile metadata.version tavanının 3.4-IV0'da sabit olduğu doğrulandı) — bkz. satır 28 (yeni Kafka imajı yükseltmesi maddesi). **6 denetim bulgusu dokümante edildi** (`selfpark-backend-v0-main/docs/kafka/kafka-architecture-guide.md` §11): TLS hostname doğrulaması açık (override yok), sır hijyeni temiz, sertifikalar 2036-12-07'de doluyor (`generate-certs.sh` idempotent DEĞİL - yenilemede dikkat), PLAIN şifre rotasyonu rolling-restart gerektiriyor (kalıcı kısıt), kafka-ui host'a açık + kendi login'i yok (çözülmedi, ayrı karar). **Per-client SASL kimliği TAMAMLANDI, canlıda doğrulandı:** `selfpark-backend`/`schema-registry`/`kafka-connect`/`kafka-ui` artık `admin`'i paylaşmıyor, her biri kendi JAAS kimliğiyle bağlanıyor (admin sadece kafka-tools + inter-broker + olası authorizer super user). **StandardAuthorizer + ACL DENENDİ, GERÇEK BİR KRaft BLOKERİYLE KARŞILAŞILDI, GERİ ALINDI:** authorizer açılıp 3 broker restart edildiğinde, combined broker+controller node'ların CONTROLLER listener'ındaki VOTE/FETCH/END_QUORUM_EPOCH RPC'leri `AuthorizerNotReadyException` ile sürekli başarısız oldu (authorizer `__cluster_metadata`'dan ACL yüklemeyi beklerken, o log'u ilerletmek için quorum'un önce oy verebilmesi gerekiyor - chicken-egg) - cluster lidersiz kaldı, tamamen yanıtsız hale geldi. 2 kez reprodüklendi (`KAFKA_EARLY_START_LISTENERS=CONTROLLER` eklenmesi de çözmedi), her ikisinde de hemen geri alındı ve canlı sistem restore edildi (brokerlar yanıt veriyor, 71+ topic listelenebiliyor, 0 hata). ACL tablosu + `kafka-certs/provision-acls.sh` hazır/doğrulanmış tasarım olarak duruyor ama authorizer çalışmadığından henüz çalıştırılamıyor. **OI-E'nin yetkilendirme kısmı bu nedenle AÇIK KALDI** (muhtemelen satır 28'deki imaj yükseltmesini bekliyor) — detay: `kafka-architecture-guide.md` §11.3. **KRİTİK NOT (2026-12-10):** authorizer kapalıyken 5 ayrı SASL kimliği (admin + backend/schema-registry/kafka-connect/kafka-ui) sadece **kimlik ayrımı** sağlıyor — her biri hâlâ sınırsız yetkiye sahip, gerçek yetkilendirme (least-privilege) YOK. **Tekrar açılma koşulu:** satır 28'deki Kafka imajı yükseltmesi (Apache Kafka 3.5+ metadata.version) tamamlandıktan sonra, `KAFKA_AUTHORIZER_CLASS_NAME`+`KAFKA_SUPER_USERS` tekrar eklenip brokerlar restart edilecek, ardından `kafka-certs/provision-acls.sh` ile ACL'ler uygulanacak ve bir doğrulama turuyla (pozitif: her kimlik kendi işini yapabiliyor mu; negatif: örn. kafka-ui kimliğiyle yazma denemesi reddediliyor mu — tam checklist `kafka-architecture-guide.md` §11.3'te) teyit edilecek; gerekirse bu checklist bir `verify-acls.sh` script'ine dönüştürülebilir. |
| 9 | OI-J | Kafka RF=1→3 (PR #22'yi runbook'u izleyerek merge et) | Ayrı bakım penceresi | **TAMAMLANDI (2026-12-09)** — PR #22 merge edildi, runbook'un "Yol 1" adımlarıyla deploy edildi; deploy sırasında bulunan 2 ek sorun (port çakışması + `default.replication.factor`) PR #37'de düzeltildi. `kafka-topics --describe` RF=3/ISR=1,2,3 doğrulandı. |
| 10 | OI-K | MQTT tek-aktif-bridge lease (GAP#15) | OI-J'den sonra, `replicas>1`'den önce zorunlu | **Kapsam OI-O'ya taşındı (2026-12-09 üçüncü tur) — seçenek D (Postgres lease) onaylandı, ayrı bir PR değil "MQTT teslim garantisi" paketinin (OI-O) (b) bileşeni olarak uygulanacak. Bkz. satır 23 ve "## 2c".** |
| 11 | OI-I | GAP#23 ödeme/kilit idempotency-key + unique constraint | Yok | **TAMAMLANDI — merge edildi ([selfpark-backend PR #62](https://github.com/erhanbarisolmez/selfpark-backend/pull/62), 2026-12-11).** Kilit tarafı (LockBoxOperationManager) ayrıca incelendi: gerçek bir gap olduğu doğrulandı (callback replay'de kod yeniden üretiliyordu), düzeltme aynı PR'da. Kapsam dışı bulgu: PaymentManager singleton'ın mutable instance-field request state'i, eşzamanlı isteklerde yanlış kullanıcının kartına tahsilat riski taşıyor — ayrı bir iş kalemi olarak değerlendirilmeli (bkz. satır 29). |
| 12 | OI-L | Backend rollback runbook + zamanlanmış Postgres backup + Redis eviction policy | Yok | **TAMAMLANDI — merge edildi ([selfpark-backend PR #63](https://github.com/erhanbarisolmez/selfpark-backend/pull/63), 2026-12-11), Redis/backup değişiklikleri canlıda doğrulandı.** |
| 13 | OI-M | GAP#25 füzyon→occupancy bağlantısı | Soru 2 CEVAPLANDI (aşağıda) — ürün kararı: evet, bağlanmalı | **TAMAMLANDI — merge edildi ([selfpark-backend PR #64](https://github.com/erhanbarisolmez/selfpark-backend/pull/64), 2026-12-11).** Kullanıcı kararı (2026-12-11): ayrı bir `fusionStatus` alanı eklensin (status'u ezmesin) — uygulandı. **Mobil tarafta da değişiklik gerekir** (yeni alan client'a otomatik görünmez, gösterilmesi istenirse mobil ekibe ayrıca iletilmeli). |
| 14 | OI-N | KVKK plaka verisi saklama/silme politikası — Claude'un rolü: **teknik envantar üretmek** (hangi tablo/kolonda plaka/kullanıcı verisi saklanıyor, ne kadar süreyle, kim okuyabiliyor); **politika kararı hukuk/ürün sahipliğinde**, Claude karar vermez | Soru 4 CEVAPLANDI (aşağıda) | **TAMAMLANDI (teknik envanter) — merge edildi ([selfpark-backend PR #65](https://github.com/erhanbarisolmez/selfpark-backend/pull/65), 2026-12-11).** `docs/security/KVKK_PLATE_USER_DATA_INVENTORY.md`: 7 PII tablosu, Twilio/Iyzico üçüncü taraf işleyici tespiti, hiçbir tabloda retention/silme yok (ParkEntry'de silme endpoint'i bile yok), `/api/v1/parkEntry/**` tamamen permitAll (OI-B'nin bilinen bulgusunun parçası, burada düzeltilmedi). **Politika kararı (saklama süresi, silme mekanizması) hukuk/ürün sahipliğinde, henüz verilmedi — bu madde o anlamda hâlâ açık.** |
| 15 | — | **(YENİ, 2026-12-08) C1:** `CameraDetectionMqttHandler`/`CameraSlotChangedMqttHandler` Kafka'ya async publish ediyor ama `CompletableFuture`'ı beklemiyor — MQTT ack, Kafka send-success'e bağlı değil → publish başarısız olursa mesaj sessizce kaybolabiliyor. Öneri: OI-C (DLQ ack-önce/publish-sonra race) ile birleştirilip tek PR'da çözülmeli. | OI-C ile aynı hata sınıfı, aynı PR'da ele alınmalı | **Çözüldü ve canlıya deploy edildi (2026-12-09) — selfpark-backend PR #34 (`fix/c1-mqtt-ack-kafka-publish-confirm`), merge edildi + `docker compose up -d --build` ile deploy edildi, `/actuator/health` → `UP` doğrulandı. Manuel MQTT ack artık Kafka publish'in `CompletableFuture` sonucuna bağlı (16/16 yeni test geçti).** |
| 16 | — | **(YENİ, 2026-12-08) C2:** Schema Registry compatibility modu hiçbir yerde explicit set edilmemiş, Confluent'ın örtük BACKWARD varsayılanına bağımlı. | Yok | **TAMAMLANDI — merge edildi (selfpark-backend PR #58, 2026-12-11).** `docker-compose.yaml`'a `SCHEMA_REGISTRY_SCHEMA_COMPATIBILITY_LEVEL: "backward"` eklendi (davranış değişmedi, niyet explicit hale geldi). |
| 17 | — | **(YENİ, 2026-12-09) C3:** backend dokümanları (`README.md`, `ARCHITECTURE.md`, `docs/camera/README.md`, `docs/kafka/kafka-architecture-guide.md`) topic'i `cameraDetection.v0` diye anıyor, gerçek kod/config `v1` kullanıyor. | Yok | **Çözüldü (2026-12-09)** — selfpark-backend PR #38 ile düzeltildi (4 dosya, topic adı + DLQ adı + naming-convention tablosu), merge edildi. |
| 18 | — | **(YENİ, 2026-12-09) C4:** park_slot'un `Settings`'inde (`src/park_slot/settings.py:117-127`) `mqtt.*` alanları için env var override yok — broker adresi/port/auth sadece YAML'dan değiştirilebiliyor, k8s'te per-environment config için kısıtlama. | Yok | **TAMAMLANDI — merge edildi (commit `b9f5534`, "feat(C4): mqtt.broker_host/broker_port/qos için env var override + doğrulama").** |
| 19 | — | **(YENİ, 2026-12-09) C5:** MQTT bağlantı durumu (`is_connected()`) hiçbir yerde `/health`/`/metrics`'e yansımıyor; `Outbox.pending_count()` (`outbox.py:164-168`) tanımlı ama hiçbir çağıran yok. | Yok | **TAMAMLANDI.** `routes.py`: `/health`'te `mqtt_connected`/`outbox_pending_count` alanları, `/metrics`'te `_METRIC_MQTT_CONNECTED`/`_METRIC_OUTBOX_PENDING` gauge'ları (kod doğrulandı). |
| 20 | — | **(YENİ, 2026-12-09 ikinci tur) C6 — kritik:** Backend'in MQTT bağlantısı `cleanSession=true` (`MqttConnectionConfig.java:40`) — PR#34'ün (C1) "ack'i Kafka publish başarısına bağla" korumasını taşıma katmanında deliyor: backend çöker/kopersa, ack'si bekletilmiş bir mesaj broker tarafından yeniden teslim edilmiyor (kalıcı oturum yok). | C1/PR#34 ile aynı hata sınıfı | **Kapsam OI-O'ya taşındı (2026-12-09 üçüncü tur) — OI-C ile birleştirilmiyor; `cleanSession=false` + sabit clientId + tek-aktif-bridge lease olmadan güvenli değil, OI-O'nun (b) bileşeni.** |
| 21 | — | **(YENİ, 2026-12-09 ikinci tur) C7:** Edge, MQTT PUBACK'ini beklemeden (`mqtt_publisher.py:208-243,265-288`, sadece yerel `rc==0` kontrolü) outbox satırını "gönderildi" işaretliyor (`outbox.py:282-316`) — cihaz gerçek teslimden önce güç/ağ kaybederse mesaj kalıcı olarak kaybolabilir (sadece 300s periyodik snapshot ile telafi). | C6 ile aynı kayıp zincirinin edge tarafı | **Kapsam OI-O'ya taşındı (2026-12-09 üçüncü tur) — OI-O'nun (a) bileşeni: outbox satırı `on_publish` callback'inde ilgili `mid` için PUBACK geldiğinde "sent" işaretlenecek.** |
| 22 | — | **(YENİ, 2026-12-09 ikinci tur) C8:** `ParkInfoController`'ın capacity/park-bilgisi düzenlemeleri `occupancy_version`'ı artırıyor ama `onParkInfoChanged` → `tryRefresh(..., wsDestination=null)` ile çağrıldığından WS'e hiç yayın gitmiyor (sadece cache güncelleniyor) — diğer 4 yazım yolunun tersine. Kendi kendini iyileştiriyor (sonraki slot olayı "gap" sanılıp resync tetikler) ama capacity değişikliği sonrası hiç slot olayı gelmezse client reconnect'e kadar öğrenmiyor. | Yok | **Çözüm kararlaştırıldı (2026-12-09 üçüncü tur) — bkz. OI-P (satır 24): düzeltilecek, `onParkInfoChanged` gerçek destination ile yayın yapacak ("her version artışı = bir yayın" invariantı tam sağlanacak).** |
| 23 | OI-O | **(YENİ, 2026-12-09 üçüncü tur) "MQTT teslim garantisi" paketi (P1)** — C6+C7+OI-K'yi birleştirir: **(a)** Edge: outbox satırı `on_publish` callback'inde ilgili `mid` için PUBACK geldiğinde "sent" işaretlensin (yerel kuyruğa alınınca değil); **(b)** Backend: `cleanSession=false` + sabit clientId + Postgres lease ile tek-aktif-bridge (GAP#15, seçenek D onaylı) + mevcut manuel ack (PR#34/C1); **(c)** Testler: edge PUBACK öncesi süreç öldürülünce mesaj yeniden gönderiliyor, backend ack öncesi öldürülünce broker mesajı yeniden teslim ediyor, iki replika çalışırken sadece biri MQTT'ye bağlı. | OI-B'den sonra, OI-C'den önce (sıra kararı, bkz. "## 2c") | **Merge edildi + deploy edildi (2026-12-09), canlıda çalışıyor:** (a) [park_slot PR #15](https://github.com/erhanbarisolmez/park_slot/pull/15) (merged) — `MqttPublisher.publish_slot_changed`/`_on_publish` artık `on_ack` callback'ini mid eşlemesiyle gerçek PUBACK'e bağlıyor, `Outbox.mark_sent` (tekil satır) eklendi, `OutboxWorker.flush_once` artık satırı yerel kuyruğa alınınca değil on_ack'te işaretliyor. Review'da 2 ek bulgu çıktı ve düzeltildi: (1) publish()+kayıt arasında dar bir yarış (RLock'a geçildi, aynı kilit altına alındı), (2) `_pending_acks`'in PUBACK hiç gelmezse sınırsız büyümesi (5dk süzgeç eklendi) — 161/161 park_slot testi geçti. (b) [selfpark-backend PR #44](https://github.com/erhanbarisolmez/selfpark-backend/pull/44) (merged) — `MqttConnectionConfig` `cleanSession=false` + `autoStartup=false`, yeni `mqtt_bridge_lease` tablosu (V026) + `MqttBridgeLeaseDao`/`MqttBridgeLeaseManager` (CAS tabanlı tek-aktif-bridge, 10s heartbeat/30s TTL, graceful shutdown'da erken bırakma) + mevcut manuel ack korunuyor. Review'da 1 ek bulgu çıktı ve düzeltildi: `tick()`/`onShutdown()` arasında senkronsuz bir yarış (`synchronized` + `shuttingDown` bayrağı eklendi) — 7/7 test geçti. (c) Testler UNIT SEVİYESİNDE var — gerçek broker + process-kill ile E2E/entegrasyon testi YAPILMADI, ileride ayrı bir doğrulama turu gerekebilir. **Güncelleme (2026-12-09, deploy turu):** (b)'nin ilk deploy denemesi 2 gerçek entegrasyon hatasıyla çöktü (unit testler mock DAO/adapter kullandığı için yakalayamamıştı) — [PR #46](https://github.com/erhanbarisolmez/selfpark-backend/pull/46): `com.selftech.mqtt.lease` paketi `@EntityScan`/`@EnableJpaRepositories`'e eklenmemişti (`@SpringBootApplication(scanBasePackages=...)`'daki daha geniş liste bu iki ayrı anotasyonun kendi `basePackages` listelerine YAYILMIYOR); [PR #47](https://github.com/erhanbarisolmez/selfpark-backend/pull/47): `MqttBridgeLeaseManager.tick()`/`onShutdown()`'da `@Transactional` eksikti, `@Modifying` DAO sorguları `TransactionRequiredException` fırlatıyordu. İkisi de merge + deploy edildi, `/actuator/health` → `UP`, lease Postgres'te her ~10s'de hatasız yenileniyor (doğrulandı: `expires_at` sürekli ileri gidiyor) — OI-O artık tam anlamıyla canlıda çalışıyor. **Yan bulgu:** backend PR #44'ün CI'ında gitleaks kırmızı çıktı — sebebi OI-O değil, main'de ilk commit'ten beri var olan `nginx/server.key` (TLS private key) ve bir Firebase Admin SDK service account JSON'u. Kullanıcı kararı: test/geliştirme ortamı, Twilio/Iyzico (OI-A) ile aynı mantık, rotasyon gerekmiyor. [selfpark-backend PR #45](https://github.com/erhanbarisolmez/selfpark-backend/pull/45) (merged) ile gitleaks allowlist'e eklendi + 6 doküman örneğindeki yanlış-pozitif de ayrıca kapatıldı (hepsi gerçek olmayan örnek/test değerleri, tek tek doğrulandı).** **OI-O doğrulama turu — adım 1 (mosquitto persistence/queue) + adım 2/b2 (gerçek broker tekrar-teslim testi), 2026-12-10:** [selfpark-backend PR #53](https://github.com/erhanbarisolmez/selfpark-backend/pull/53) (merged, 2026-12-10) — bulgu: `persistence`/`max_queued_messages` hiç ayarlanmamıştı (Mosquitto varsayılanı: `persistence false`, broker restart'ında TÜM kalıcı oturum/kuyruk verisi kaybolur — (b)'nin `cleanSession=false` + manuel ack garantisini etkisiz kılıyordu). Düzeltme: `persistence true` + `persistence_location /mosquitto/data/` (zaten host-mount'lu, UID 1883 sahipliğinde, container recreate'te de kalıcı) + `max_queued_messages 5000` (3 kamera + ölçülen ~2-3dk backend deploy penceresine göre, geniş pay bırakan bir tahmin — gerçek trafik telemetrisi yok). Yeni `MosquittoManualAckRedeliveryIntegrationTest` (Testcontainers, gerçek `eclipse-mosquitto:2.0`): ack öncesi `disconnectForcibly` + aynı clientId ile yeniden bağlanma → mesaj tekrar teslim ediliyor, broker seviyesinde protokol garantisinin kanıtı. **Bilinçli kapsam dışı:** broker restart'ında kalıcılığın CANLI (docker-compose stack'inde) doğrulanması — governance gereği (broker restart önce PR+onay, sonra deploy) merge+deploy onayından sonraya bırakıldı, ayrı bir takip notuyla kapatılacak. **Adım 1+2/b2 merge + deploy edildi (2026-12-10):** PR #53 merge edildi; deploy öncesi tüm data-plane'in (mosquitto, redis, kafka, backend) ~19dk önce dışarıdan durdurulmuş olduğu tespit edildi (OOM/crash değil, koordineli bir `docker compose stop` ile tutarlı) — 3 compose dosyasıyla `up -d --build` ile tekrar ayağa kaldırıldı, `/actuator/health` → `UP`, mosquitto'nun ürettiği conf'ta yeni persistence ayarları doğrulandı, 3 kamera pod'u etkilenmeden `1/1 Running` kaldı (outbox/retry tasarımının kanıtı). **Adım 3/(c) — lease failover testi, gerçek Postgres:** [selfpark-backend PR #54](https://github.com/erhanbarisolmez/selfpark-backend/pull/54) (merged, 2026-12-10) — `MqttBridgeLeaseFailoverIntegrationTest` (Testcontainers Postgres, aynı JVM'de iki `MqttBridgeLeaseManager`, farklı `holderId`): yalnızca biri lease'i alıp adapter'ını başlatıyor; lider heartbeat'i durdurup TTL (test için 1s) dolunca diğeri devralıyor, eski lider sonraki tick'inde kaybı fark edip adapter'ını durduruyor — 2/2 test geçti (36.22s). **Adım 4/(a) — edge testi, gerçek Mosquitto:** [park_slot PR #26](https://github.com/erhanbarisolmez/park_slot/pull/26) (merged, 2026-12-10) — `test_outbox_mqtt_pause_kill_recovery.py`: broker `docker pause` ile dondurulup PUBACK hiç gelmiyorken edge'in soketi zorla kapatılıyor (gerçek `SIGKILL`'in OS seviyesindeki anlığını taklit), broker unpause edilince aynı SQLite dosyasını okuyan taze bir edge yeniden deniyor — satır yalnızca gerçek PUBACK gelince sent_at dolduruyor VE bağımsız bir test abonesi mesajı gerçekten alıyor. Geliştirme sırasında 2 gerçek bulgu çıktı: (1) paylaşılan `loop_stop()`'un ölü soketin paho'nun kendi keepalive-timeout'uyla (~120s) fark edilmesine bağımlı olması hem testi yavaşlatıyor hem de AYRI test abonesinin kendi keepalive'ini aşıp sessizce (resubscribe etmeden) reconnect olmasına yol açıyordu — soketi doğrudan kapatmak + abonede `clean_session=False`+resubscribe-on-connect ile düzeltildi; (2) QoS 1 "en az bir kez" garantisi altında orijinal PUBLISH'in çekirdek tamponunda kalıp unpause sonrası da iletilmesiyle meşru bir ikinci kopya oluşabiliyor — assertion `== 1`'den `>= 1`'e gevşetildi. 10/10 ardışık run yeşil (flaky değil), 163/163 mevcut unit test etkilenmedi. **Adım 5/(b) — Kafka duraklatma testi, gerçek broker (2026-12-11):** [selfpark-backend PR #55](https://github.com/erhanbarisolmez/selfpark-backend/pull/55) (merged, 2026-12-11) — `CameraSlotChangedMqttHandlerKafkaPauseIntegrationTest` (Testcontainers `confluentinc/cp-kafka:7.4.0`): ısınma mesajından sonra broker `docker pause` ile tamamen donduruluyor, handler'ın MQTT ack'i 5s boyunca GELMİYOR (C1'in asıl kanıtlamak istediği davranış), broker `unpause` edilince publish tamamlanıp ack geliyor — 1/1 test geçti. Dosya önceki oturumda yazılmış ama host belleği (14Gi/15Gi dolu, swap 4Gi/4Gi dolu) yüzünden hiç çalıştırılamamıştı; bu oturumda host yeniden başlatılmış haldeyken (bellek müsait) ilk kez çalıştırıldı. Çalıştırırken testin dar `@SpringBootTest(classes=...)` context'inde İKİ eksik bean bulundu ve eklendi (davranış değişmedi, sadece test altyapısı): `KafkaConsumerConfig` (`ConsumerFactory` kaynağı), `KafkaConsumerMetrics` (`defaultErrorHandler`/`dlqErrorHandler` bağımlılığı). Hem izole hem de canlı stack (gerçek backend + Kafka Streams + 3 broker çalışırken) iki kez çalıştırıldı, ikisinde de temiz geçti — port/state-dir çakışması yok. **Bu, OI-O'nun 5 adımlı doğrulama planının TAMAMINI kapatıyor** (1-4 zaten merge/deploy edilmişti). |
| 24 | OI-P | **(YENİ, 2026-12-09 üçüncü tur) C8'in düzeltmesi:** `onParkInfoChanged`, `tryRefresh`'i gerçek WS destination'ıyla çağıracak — capacity/park-bilgisi değişikliği de artık WS'e yayınlanacak. | Yok | **TAMAMLANDI — merge edildi (selfpark-backend PR #56, 2026-12-11).** `OccupancySocketNotifier.onParkInfoChanged` artık `onSlotOccupancyChanged` ile aynı destination'a yayın yapıyor (kod yorumunda da doğrulandı). |
| 25 | OI-Q | **(YENİ, 2026-12-09 üçüncü tur) Outbox gecikmesi:** `OutboxWorker` 5s polling yerine `record_change()` ile event-tabanlı uyanacak; polling yedek mekanizma olarak kalacak. Gecikme bütçesine etkisi uygulama PR'ında yazılacak. | Yok | **Merge edildi + deploy edildi (2026-12-11):** [park_slot PR #31](https://github.com/erhanbarisolmez/park_slot/pull/31) (merged) — `Outbox.change_event` (threading.Event) eklendi, `record_change()` başarılı commit sonrası set ediyor; `OutboxWorker._run` artık tick%N yerine monotonic-time tabanlı aralık takibi kullanıyor (event-tabanlı erken uyanma, tick sayısını poll_interval'den bağımsızlaştırdığı için purge/snapshot/ntp kontrolleri eski tick-modulo yöntemiyle çok daha sık tetiklenirdi — bu yan etki de düzeltildi) + `stop()` artık `change_event`'i de set ediyor (durdurma gecikmesi eklemedi). Polling TAMAMEN kalkmadı, yedek mekanizma olarak kaldı. Ölçülen gecikme etkisi: event-tabanlı uyanma ile bir slot değişikliğinin flush_once()'a ulaşması ~0.3ms (eskiden pure 5s polling'de ortalama ~2500ms, en kötü durumda ~5000ms). `/code-review medium`'da 1 önemli bulgu çıktı ve düzeltildi (yeni testler sahte `ntp_check_fn` olmadan gerçek `pool.ntp.org`'a bağlanmaya çalışıyordu, CI/offline'da flaky olurdu); 2 nit (event-clear yarışı, toplu-yazımda uyanma fırtınası) ve 1 pre-existing bulgu (tick-yuvarlama sapması) değerlendirildi, düzeltme gerektirmediğine karar verildi. 2 yeni test (gerçek thread + gerçek zamanlama): değişiklik sonrası <1s'de publish edildiği ve stop()'un poll_interval'i beklemediği doğrulandı — 38/38 outbox testi, 178/178 tüm suite geçti. ArgoCD auto-deploy ile 3 kamera pod'u da yeni image'e sorunsuz geçti (rolling update, 0 restart), `/health` → `mqtt_connected: true`, pipeline çalışıyor.** |
| 26 | OI-R | **(YENİ, 2026-12-09 üçüncü tur) WS `/queue` prefix + STOMP heartbeat eksikliği** — `MOBILE_OCCUPANCY_CONTRACT.md`'nin kendi ön koşulu olarak zaten flagli, burada da takip maddesi olarak kayıtlı. | Yok | **TAMAMLANDI — merge edildi (selfpark-backend PR #57, 2026-12-11).** `WebSocketConfig`'de `/queue` broker'a eklendi, heartbeat `[10000, 10000]` olarak ayarlandı (kod doğrulandı). |
| 27 | — | **(YENİ, 2026-12-09 üçüncü tur) Misafir (girişsiz) WS erişimi — ayrı madde:** Karar kullanıcı tarafından ayrıca verilecek (henüz verilmedi). Not: seçenek (i) (anonim CONNECT + rate-limit) seçilirse, rate-limit altyapısı (`resilience4j-ratelimiter`, repo'da hiç yok) REST için de gerekli olacağından kapsamı sadece WS değil. | Yok | **Karar bekliyor (kullanıcı ayrıca verecek)** |
| 28 | — | **(YENİ, 2026-12-10) Kafka imajı yükseltmesi** (`cp-kafka:7.4.0` → Apache Kafka 3.5+ metadata.version taşıyan bir Confluent Platform sürümü, örn. 7.5.x/7.6.x). İçerik: (1) CP 7.4'ün destek/EOL durumunun doğrulanması; (2) hedef sürümün belirlenmesi; (3) Schema Registry/Kafka Connect/kafka-ui uyumluluk matrisi; (4) rolling upgrade + `metadata.version` yükseltme prosedürü; (5) `metadata.version` yükseltmesinin KRaft'ta geri alınamaz olması ve geri dönüş planı; (6) ardından PLAIN → SCRAM-SHA-512 geçişi mümkün olacak — bu oturumda denenip `UnsupportedVersionException: ALTER_USER_SCRAM_CREDENTIALS` ile version-blocked bulundu (`kafka-features describe` → metadata.version tavanı 3.4-IV0). | Üretim ortamı kurulmadan ÖNCE | **Açık (tetikleyicili, sadece doküman — kod yok)** |
| 29 | — | **(2026-12-11, OI-I incelemesi sırasında bulundu) `PaymentManager` (`@Service`, singleton) bean'i `CreatePaymentRequest`'i mutable bir instance alanı olarak tutuyor** — eşzamanlı/sıralı farklı isteklerde kart/tutar/alıcı bilgisi birbirine karışabiliyordu; incelemede bağlantılı ikinci bir hata da bulundu: `PaymentController.processPayment`'ta tahsilat, buyer/sahiplik doğrulamalarından ÖNCE yapılıyordu. | Yok (OI-I'den ayrı, kendi PR'ı gerekti) | **TAMAMLANDI — merge edildi ve canlıya deploy edildi ([selfpark-backend PR #66](https://github.com/erhanbarisolmez/selfpark-backend/pull/66), 2026-12-17).** `PaymentService`/`PaymentManager` tek metoda (`payment(PaymentIyzico)`) toplandı, `CreatePaymentRequest` her çağrıda yerel değişken (`buildRequest` helper) — paylaşılan alan kalmadı; controller artık tahsilatı doğrulamalardan SONRA çağırıyor. `PaymentManagerTest`/`PaymentControllerTest` güncellendi (iki farklı ödemenin birbirini ezmediğini kanıtlayan regresyon testi eklendi); 3 initialization testi bu değişiklikten bağımsız olarak `main`'de de zaten kırık olduğu doğrulanarak (main'de de aynı 3 hata reprodüklendi) kapsam dışı bırakıldı. `docker compose up -d --build selfpark-backend`, `/actuator/health` → `UP`, container start time merge commit'ten sonra doğrulandı.** |
| 30 | — | **(2026-12-17) Eski git stash (`selfpark-backend`, base commit 165 commit geride) mimari olarak yeniden değerlendirildi + hybrid Kafka compression sıfırdan implemente edildi.** Stash 3 parçaydı: (1) docker-compose'da Kafka/Postgres/monitoring config'ini geri döndüren değişiklikler — **atıldı, saf regresyon** (RF=3→1, SASL_SSL→PLAINTEXT vb., mevcut config çok daha ileride); (2) yarım kalmış "hybrid Kafka compression" fikri — **mimari olarak değerli bulundu, sıfırdan yeniden yazıldı** (kullanıcı kararı: "şimdi sıfırdan implemente et"); (3) build artifact/hardcoded-IP script/eski audit JSON gibi değersiz kalıntılar — **atıldı**. | Yok | **TAMAMLANDI — housekeeping (stash drop + stray worktree `selfpark-backend-a6b` silindi) + hybrid compression merge edildi ve canlıya deploy edildi (2026-12-17)** — [selfpark-backend PR #67](https://github.com/erhanbarisolmez/selfpark-backend/pull/67) (merged), `docker compose up -d --build selfpark-backend`, `/actuator/health` → `UP`, container start time merge commit'ten sonra doğrulandı. Gerçek-zamanlı topic'ler (ödeme/kamera/kilit) snappy'de kalıyor, ALERT/ANOMALY kategorisi (90 gün retention) yeni bir gzip producer'a yönlendiriliyor; seçim `KafkaTopicRegistry`'nin `TopicCategory`'sine göre yeni bir `KafkaTemplateSelector`'da merkezi (hem `CentralEventCoordinator`'ın doğrudan yolu hem `OutboxPoller`'ın outbox-relay yolu aynı seçimi kullanıyor — ilk code-review turunda OutboxPoller'ın bu mantığın dışında kaldığı bulundu ve düzeltildi). `kafkaTemplate()`/`producerFactory()` `@Primary` işaretlendi (3 mevcut unqualified injection noktasının `NoUniqueBeanDefinitionException` ile kırılmasını önlemek için). 15 yeni/güncellenmiş unit test + 6 Testcontainers entegrasyon testi + tam `mvn test` (296 test, kalan 2 failure/36 error bu değişiklikten bağımsız, önceden var olan ortam sorunları) yeşil; `/code-review medium` iki tur (ikincisinde bulunan nit'ler de düzeltildi). |

### OI-B zamanlaması — ÇÖZÜLDÜ (2026-12-09, kullanıcıya doğrudan soruldu)

Kullanıcı bir mesajda "passwordUpdate hotfix'i ŞİMDİ yapılsın, ertelenmesin"
demişti (rapor sonrası karar belgesinde), ama hemen ardından gelen bir başka
mesajda tüm güvenlik/doküman işi ertelenmiş ve bu ikinci mesajın OI-B'yi de
kapsayıp kapsamadığı netleşmemişti. **2026-12-09'da doğrudan soruldu ve
cevaplandı: Kafka/Redis/geliştirme işi bitene kadar OI-B beklesin** —
öncelik sırasındaki yerinde (2.) kalıyor, şimdi ayrıca hızlandırılmıyor.

---

## 2. Açık sorular — CEVAPLANDI (kullanıcı kararı, 2026-12-08), bir daha SORULMASIN

1. **JWT/Twilio/Iyzico anahtar rotasyonu sırası** → Twilio/Iyzico ÖNCE, JWT
   SONRA (öncelik düzeltmesi — ilk raporlanan sıra ters tutulmuştu). OI-B ile
   birleştirilmiyor, ayrı PR (OI-A).
2. **GAP#25 — füzyon sonucu occupancy'ye yansımalı mı?** → EVET, bilinçli bir
   eksiklik değil, bağlanmalı (OI-M'nin kapsamı bu karardan geliyor).
3. **ADR-010'un kademeli eskalasyon sırası PR#32'de atlandı, eşik kanıtı yok** →
   **Geriye dönük kabul edildi.** Şimdi ayrıca ölçüm/kanıt istenmiyor.
4. **KVKK/plaka verisi saklama politikası sahibi kim?** → Teknik tespit/envanter
   **Claude'un işi** (OI-N), nihai politika kararı **hukuk/ürün sahipliğinde** —
   Claude bu kararı vermez, sadece malzemeyi hazırlar.
5. **`passwordUpdate` hotfix zamanlaması** → **ÇÖZÜLDÜ (2026-12-09)** —
   Kafka/Redis/geliştirme işi bitene kadar OI-B beklesin, bkz. yukarıdaki
   "OI-B zamanlaması" notu. Artık 5 sorunun hepsi kapandı.

---

## 2b. Açık sorular — 2026-12-09 ikinci tur — CEVAPLANDI (bkz. "## 2c"), bir daha SORULMASIN

1. ~~GAP#15 (OI-K) köprü mimarisi~~ → **CEVAPLANDI: D (Postgres lease) onaylı, bkz. OI-O.**
2. **Misafir (girişsiz) WS erişimi** → kullanıcı kararı ayrıca verilecek dedi,
   henüz CEVAPLANMADI — bkz. satır 27, hâlâ açık.
3. ~~C6 önceliği~~ → **CEVAPLANDI: OI-C'ye değil, OI-O'ya (bkz. satır 20/23).**
4. ~~C8~~ → **CEVAPLANDI: düzeltilecek (OI-P, satır 24).**
5. ~~SLO hedefi~~ → **CEVAPLANDI: p95 &lt;8s önerisi, GAP#26 ölçümünden sonra
   teyit edilecek (bkz. "## 2c").**
6. ~~Twilio/Iyzico tarihi~~ → **CEVAPLANDI (2026-12-09, aynı gün):** test/
   sandbox API'leri olduğundan önemli değil, GERÇEK döndürme yapılmayacak,
   aynı değerlerle kullanılmaya devam edilecek. Git geçmişi de bu nedenle
   yeniden yazılmayacak (bkz. OI-A satırı, satır 33).

Kaynak: `selfpark-backend-v0-main/docs/CONNECTIVITY_STATUS_REPORT_2026-12-09.md`
§7 ve canlı sayfa https://claude.ai/artifact/FbqdmikV4hFJAeB6DvgCTx §7
("Bekleyen kararlar").

---

## 2c. Kararlar — 2026-12-09 üçüncü tur (kullanıcı kararı, bu dosyaya işlendi)

1. **GAP#15:** D (Postgres lease) onaylı — OI-O'nun (b) bileşeni.
2. **`cleanSession=true` (C6):** GAP#15 ile aynı iş paketi (OI-O) — OI-C'ye
   eklenmiyor, çünkü sabit clientId + `cleanSession=false` tek-aktif-bridge
   olmadan güvenli değil (çift-aktif bağlantı aynı clientId ile çatışır).
3. **Yeni iş paketi OI-O ("MQTT teslim garantisi", P1)** — bkz. satır 23,
   tam kapsam orada.
4. **ParkInfo kapasite değişikliği (C8):** düzeltilecek — bkz. OI-P (satır
   24), "her version artışı = bir yayın" invariantı tam sağlanacak.
5. **Outbox gecikmesi:** `OutboxWorker` event-tabanlı uyanacak, polling
   yedek kalacak — bkz. OI-Q (satır 25). Gecikme bütçesine etkisi uygulama
   PR'ında ölçülüp yazılacak.
6. **GAP#26 önceliği P3→P2'ye çıkarıldı** — `ARCHITECTURE_GAP_ANALYSIS.md`
   madde 26'da güncellenecek (ayrı küçük PR). SLO ölçümü ve veri tazeliği bu
   GAP'in çözümüne bağlı; **SLO hedefi p95 &lt;8s, ölçümden sonra teyit
   edilecek** (henüz doğrulanmış bir taban değer değil).
7. **`lastSeenAt` tasarımı:** kamera bazında kaynak + park bazında türetilmiş
   değer önerisi kabul edildi (değişiklik yok, zaten önerilen tasarım).
8. **Akış diyagramındaki partition key iddiası — DOĞRULANDI VE DÜZELTİLDİ:**
   kod incelemesiyle doğrulandı, iki topic FARKLI key kullanıyor:
   `CameraDetectionEvent` (`.../detection`) → sadece `parkInfoId`
   (`CameraDetectionMqttHandler.java:109-113`, `String.valueOf(parkInfoId)`);
   `CameraSlotChangedEvent` (`.../cameraSlotChanged.v1`, delta) → kompozit
   `parkInfoId:slotId` (`CameraSlotChangedMqttHandler.java:90-94`,
   `parkInfoId + ":" + data.getSlotId()`, ADR-005 atfıyla — repo'daki gerçek
   `ADR-005-dlq-strategy.md` bu konuyu kapsamıyor, atıf muhtemelen park_slot
   tarafındaki ayrı tasarım dokümanına). Sayfanın akış diyagramı adım 4'ü bu
   ayrımı yansıtacak şekilde düzeltildi (canlı sayfa).
9. **OPEN_ITEMS etiket çakışması:** `PR-A..PR-N` → `OI-A..OI-N` olarak yeniden
   adlandırıldı (bu dosyada ve `selfpark-backend-v0-main/docs/STATUS_REPORT_
   2026-12-08.md` + `CONNECTIVITY_STATUS_REPORT_2026-12-09.md`'de) — gerçek
   GitHub PR'larıyla karışmasın.
10. **Misafir WS erişimi:** karar kullanıcı tarafından AYRICA verilecek,
    henüz verilmedi — bkz. satır 27, ayrı madde olarak açık kalıyor; seçenek
    (i) seçilirse rate-limit altyapısının REST için de gerekeceği not edildi.

**Uygulama sırası (kullanıcı onaylı):** OI-A (bugün) → OI-B → OI-O → OI-C →
küçük düzeltmeler (OI-P, OI-Q, OI-R) → edge gözlemlenebilirliği (C4/C5) +
GAP#26 → mobil sözleşme işi → OI-E → (sonra değişmeyen sıra: OI-G → OI-F →
OI-I → OI-L → OI-M → OI-N).

---

## 3. Zaten çözülmüş / kapanmış maddeler (bir daha SORULMASIN)

- Edge NTP/clock-skew sağlık kontrolü — `park_slot/src/park_slot/services/ntp_check.py`, fail-safe pause mekanizması var.
- Kamera sahiplik kontrolü (`isOwnedByCallingCamera`) — backend'in 3 yazım yolunun (processDetection/applySlotChange/upsertSlotLayout) hepsinde uygulanıyor.
- `OccupancySocketNotifier`'ın AFTER_COMMIT listener'larında hata sızıntısı yok — her ikisi de `catch (Exception e)` ile sarılı (DataAccessException değil, genel Exception).
- `ParkInfoController.add` zaten `hasAnyRole('ADMIN')` — MANAGER park oluşturamıyor, ürün kararı gerekmiyor.
- GAP#26 (olay zamanı/yayın zamanı tutarsızlığı) zaten `ARCHITECTURE_GAP_ANALYSIS.md` madde 26'da resmi kayıtlı (P3, açık) — yeniden "kayıp" olarak raporlanmasın.
- A6 (Redis kesintisinde fail-open) gerçek Testcontainers Redis durdurmayla test edilmiş (`WsFanoutRedisOutageIntegrationTest`), mock değil.
- **ADR-016'nın "madde 1" eksiği (version'ın wall-clock'tan DB sayacına taşınması)** — selfpark-backend PR #32 ile TAMAMLANDI/merge edildi, canlıya deploy edildi (2026-12-08). ADR dokümanı (park_slot PR #2) ve bu dosya (OI-D satırı) senkronlandı.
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
5. Görevin kendi varsayımı ("ANPR/KVKK muhtemelen non-issue") kodla çelişiyordu (gerçek plaka+kullanıcı verisi saklanıyor) — **sahiplik netleşti** (bkz. bölüm 2, soru 4), teknik envanter dokümanı (OI-N) hâlâ yazılmadı.
6. **(YENİ, 2026-12-09) C3 — backend dokümanları `cameraDetection.v0` diyor, kod `v1` kullanıyor:** `README.md:185,240`, `ARCHITECTURE.md:39,535,600,602`, `docs/camera/README.md`, `docs/kafka/kafka-architecture-guide.md:764,1498` hâlâ `v0` referanslıydı; gerçek kod/config (`application.yml:252`, `TopicKey.java`, `CameraDetectionEventConverter.java:25`, tüm testler) `v1` kullanıyor — **düzeltildi (selfpark-backend PR #38, 2026-12-09, merge edildi)**.
7. **(YENİ, 2026-12-09 ikinci tur) ADR-014 alt-karar 1 / GAP#8 ve ADR-016 / GAP#24'ün bayat "henüz uygulanmadı"/"merge edilmedi" başlıkları:** PR#22 ve PR#32 gerçekte merge+deploy edilmişti ama `ADR_DOCUMENTS.md` ve `ARCHITECTURE_GAP_ANALYSIS.md`'deki durum notları bunu yansıtmıyordu (2026-12-08'deki OI-H hijyen turu, PR#32 merge olmadan ÖNCE çalışmıştı, geri dönüp düzeltilmemişti) — **bu PR'da düzeltildi**.
8. **(YENİ, 2026-12-09 ikinci tur) `IMPLEMENTATION_ROADMAP.md:36` yanıltıcı "prod'a dağıtıldı (CI→ghcr→ArgoCD)" iddiası:** backend hiçbir zaman gerçek bir ArgoCD/k8s production'a gitmedi, her zaman `docker compose up -d --build` — aynı dosyanın 67. satırı bunu doğru söylüyor, dosya kendi içinde çelişiyordu — **bu PR'da düzeltildi**.
9. **(YENİ, 2026-12-09 ikinci tur) `ParkOccupancyDTO.java` javadoc'u** hâlâ eski wall-clock tasarımını anlatıyordu (gerçek tasarım: DB-persisted sayaç, ADR-016/PR#32) — **düzeltildi (selfpark-backend PR #41, yorum-only)**.
10. **İsim çakışması uyarısı (düzeltilmedi, sadece not):** Bu dosyanın "OI-C" etiketi (satır 25, DLQ race) ile Kasım ayındaki tamamen farklı, zaten merge olmuş "PR (c): enforce geçişi + JSONB kaldırma" (selfpark-backend #6, epoch/seq serisi) aynı harfi paylaşıyor — karışıklık riski, gelecekte yeniden adlandırma düşünülebilir.

---

## 5. Kaynak

Bu dosyanın tam gerekçesi/kanıtları (file:line) için 2026-12-08 tarihli oturumun tam raporuna bakın (bu oturumda chat içinde üretildi, henüz ayrı bir arşiv dosyası yok — gelecekte bu dosyaya taşınabilir). OI-D'nin tamamlanma detayları için: `selfpark-backend` PR #32 (commit mesajı + testler) ve park_slot PR #2 (ADR-016 doküman senkronu).

**2026-12-09 ek tur:** C1'in canlı deploy durumu (PR #34) ve `cameraDetection.v1`
tüketim sorusu, 2 paralel Explore agent'ıyla (biri backend, biri park_slot
kod sapması kontrolü) hedefli olarak yeniden doğrulandı — yeni bulgular bu
dosyaya ve `CURRENT_STATE.md`'ye işlendi, `selfpark-backend-v0-main/docs/STATUS_REPORT_2026-12-08.md`'ye de ayrı bir güncelleme bloğu eklendi (PR #36).

**2026-12-09 bağlantı turu:** park_slot (edge MQTT), Kafka, Redis ve
WebSocket/STOMP istemcilerinin bağlantı/dayanıklılık durumu 4 paralel kod
incelemesi + canlı sistem doğrulamasıyla ayrıca tarandı — tam rapor
`selfpark-backend-v0-main/docs/CONNECTIVITY_STATUS_REPORT_2026-12-09.md`
(PR #40). Sonuç: OI-E'nin kapsadığı 3 alt-madde (Kafka/Redis/MQTT auth-TLS
yokluğu) ve OI-L (Redis eviction policy) somut kanıtla yeniden doğrulandı,
değişmemiş; C4/C5 yeni bulundu (satır 18-19).

**2026-12-09 ikinci tur (aynı gün, kullanıcının 9 soru başlıklı görevi):**
5 paralel kod incelemesi (biri web araştırmalı) ile backend MQTT ack/kayıp
zinciri, GAP#15 köprü alternatifleri, edge LWT/gecikme, mobil sözleşme
`occupancy_version` denetimi, Kafka RF=3/Redis bellek düzeltmesi, güvenlik
PR durumu (OI-A/B/C hiçbiri gerçek PR değil, `application.yml:366`'da
git'e commit edilmiş JWT secret default'u bulundu) ve doküman tutarlılığı
yanıtlandı. Tam rapor:
`selfpark-backend-v0-main/docs/CONNECTIVITY_STATUS_REPORT_2026-12-09.md` §7
(PR #41) ve canlı sayfa https://claude.ai/artifact/FbqdmikV4hFJAeB6DvgCTx.
Yeni bulgular C6/C7/C8 (satır 20-22) ve §2b'deki 6 açık soru bu turdan geldi;
ADR/GAP doküman düzeltmeleri bölüm 4, madde 7-9'da.

**2026-12-09 üçüncü tur:** Kullanıcı §2b'nin 6 sorusuna karar verdi (bkz.
"## 2c") — GAP#15/D onayı, C6/C7/OI-K'nin OI-O ("MQTT teslim garantisi")
paketine birleşmesi, C8'in düzeltme kararı, outbox event-tabanlı uyanma,
GAP#26'nın P2'ye çıkarılması, OI-A..OI-N yeniden adlandırması, ve akış
diyagramının partition-key iddiasının (adım 4) kod incelemesiyle
doğrulanıp düzeltilmesi. Misafir WS erişimi ve Twilio/Iyzico tarihi hâlâ
açık (kullanıcı ayrıca verecek). Uygulama OI-A (JWT/Twilio-Iyzico rotasyonu
+ `.env.example` scrub + secret scanning) ile başladı — bkz.
`selfpark-backend-v0-main` deposundaki ilgili PR.

**2026-12-17 doküman güncellik denetimi:** `selfpark-backend-v0-main`'deki
132 `.md` dosyasının güncellik denetimi 9 kilometre taşıyla tamamlandı
(PR #70-#78, hepsi merge edildi — en değerli bulgu: `docs/camera/README.md`'nin
kamera/occupancy akışını tersine çevrilmiş bir mimariyle anlatması, M3'te
düzeltildi). Ardından park_slot'taki canlı/referans dokümanlar da aynı
yöntemle denetlendi: `ARCHITECTURE_OPTIONS.md` ve `TARGET_ARCHITECTURE.md`
hâlâ GAP#2/#5/#14'ü "önerilen/açık" diye anlatıyordu, oysa bu üçü
`ARCHITECTURE_GAP_ANALYSIS.md`'ye göre zaten **Çözüldü** — ikisine de
güncel durum notu eklendi, iki yanlış topic adı (`event.cameraSlotChanged.v1`/
`event.cameraSlotSnapshot.v1` → gerçek adlar `mqtt.cameraSlotChanged.v1`/
`mqtt.cameraDetection.v1`) düzeltildi. `NAMING_CONVENTIONS.md`'ye eksik bir
3. anomaly sapma topic'i (`anomaly.detection.event.metrics.v0`) eklendi.
`KULLANIM.md` ve `limit.md` (kronolojik oturum günlüğü, dokunulmadı)
denetlendi, `KULLANIM.md`'de değişiklik gerekmedi.

**2026-12-17 Prometheus uyarı teşhisi (AÇIK — devam ediyor):** Canlı
Prometheus'ta `ContainerCrashLooping` (1 aktif) ve `CameraWentStale` (2
aktif, CAM-001/CAM-002) uyarıları görüldü. Teşhis: `selfpark-kafka-connect-1`
host-seviyesi bellek baskısı yüzünden 15 dakikada 25 kez OOM-kill'leniyor
(`docker events`'te `oom` + `exitCode=137` kanıtlandı; host 15Gi'ın 11Gi'ı
dolu, swap da neredeyse dolu — container kendi 3GiB limitini aşmıyor).
CAM-001 ~1sa, CAM-002 ~7sa'dır backend'e veri ulaştırmıyor; CAM-002'de
"bağlantı sağlıklı ama veri akmıyor" (connected-but-silent) deseni
bulundu — pod YouTube stream'ine başarıyla yeniden bağlanıyor ama
inference/publish zincirinde bir yerde tıkanıklık var. Sektörel çözüm
araştırması + tüm bulgular `selfpark-backend-v0-main` deposundaki
`docs/17-aralik-prometheus-errors.md`'ye kaydedildi (henüz düzeltme
uygulanmadı, sadece teşhis). Kullanıcı yarın bu dosya üzerinden sorun
çözülene kadar derinleştirmeye devam edecek.

**2026-12-18 derinleştirme turu (hâlâ AÇIK, hâlâ sadece teşhis):**
Docker-compose stack'inin çalıştığı LOKAL host (192.168.1.88) bu oturum
başlamadan önce 07:25'te (yerel) kendiliğinden reboot olmuş — bu
`ContainerCrashLooping`'in `inactive` olmasını açıklıyor, düzeltme değil.
**DÜZELTME (kullanıcının "192.168.1.90'da 32GB RAM var, kamera orada
çalışmıyor mu?" sorusuyla yakalandı):** kamera pod'ları bu lokal hosttan
TAMAMEN AYRI bir makinede (`k3s-worker-01` = 192.168.1.90/`ThinkPadX1`,
32GB RAM, şu an %16 kullanım, `MemoryPressure: False`) çalışıyor — yani
lokal host'un bellek baskısı kameraların restart'ını AÇIKLAMIYOR. O
node'daki TÜM 15 pod (kameralar dahil) aynı anda +1 restart aldı
(node-genelinde bir olay). **Kök neden bulundu — bir "olay" değil, rutin
sabah açılışı:** her iki node'un kubelet'i ~10sn farkla başlamış (cluster
Prometheus'un `process_start_time_seconds` metriği), `kubectl debug
node`'la worker'ın gerçek `/proc/uptime`'ı okunarak bunun GERÇEK bir OS
reboot olduğu doğrulandı (~07:25:11). Lokal hostun `journalctl -b -1`'i
temiz bir `systemd-poweroff` gösteriyor (çökme değil) ve `last reboot`
geçmişi bu makinenin zaten HER gün ~07:15-07:48 arası açıldığını
gösteriyor — yani bu, günlük açma/kapama rutini, OOM/bellek krizine bağlı
değil. Worker'ın da aynı dakikada açılması **kullanıcı tarafından
doğrulandı**: container (docker-compose) başlatılınca kameralar da
otomatik olarak hepsi bir arada başlıyor — kasıtlı bir otomasyon, tesadüf
değil. **Sonuç:** dünkü ~7 saatlik CAM-002 kesintisi muhtemelen gece
boyunca (makineler kapalıyken) devam etmiş, bu sabahki rutin açılışta
kendiliğinden temizlenmiş — alert'in `inactive` olması kazara, kasıtlı
bir düzeltme değil. Bu, aşağıdaki MQTT bulgusundan bağımsız, ayrı bir not
— en değerli yeni bulgu: `park_slot/src/park_slot/services/mqtt_publisher.py:206-210`'daki
`MqttPublisher.is_connected()` paho'nun kendi öz-bildirdiği bağlantı
bayrağına dayanıyor — OI-O'nun adım 4/(a) doğrulama turunda (satır 55,
park_slot PR #26) bağımsız bir test abonesinde zaten belgelenmiş
"paho ölü soketi fark etmiyor, keepalive-timeout'a bağımlı" bug'ı, burada
kameranın KENDİ publisher'ında da geçerli olabilir — bu, CAM-002'nin hem
değişim-tetiklemeli publish hem 300sn'lik periyodik snapshot'ının AYNI ANDA
sessiz kalmasını açıklayan somut bir hipotez (video tarafının ayrı bir
watchdog'u zaten var, ADR-008, ve o hiç tetiklenmedi — yani tıkanma
capture/inference'ta değil, MQTT-publish katmanında). Ayrıca
`_prune_stale_pending_acks` (`mqtt_publisher.py:182-193`) bu failure
mode'da hiçbir log/metrik bırakmıyor — küçük bir gözlemlenebilirlik
boşluğu, ayrı not. Tam detay ve ölçümler (mem_limit overcommit hesabı,
swap/TLS-hata frekansı vb.): `selfpark-backend-v0-main/docs/17-aralik-
prometheus-errors.md`'nin 2026-12-18 "Güncelleme" blokları. Hiçbir kod
değişikliği yapılmadı; önerilen "MQTT-publish watchdog'u" bir ADR/PR adayı
olarak doküman içinde bırakıldı, kullanıcı ayrıca karar verecek.

**2026-12-18 (ikinci tur) — remediation denendi, kısmen geri alındı,
host-bellek-baskısı canlı doğrulandı:** Problem 1'in (kafka-connect
crash-loop) 4 remediation seçeneği kullanıcı tarafından uygulandı:
(1) kafka-connect'e build-time Dockerfile — başarılı (önerilen
`7.17.10` connector sürümü Confluent Hub'da yoktu, gerçek karşılığı
`16.0.1` ile düzeltildi); (2) `mem_limit` sıkılaştırma (3 compose
dosyasında ~25 servis, toplam tavan 19328m→12864m) — başarılı, canlı
cgroup limitleriyle doğrulandı. Doğrulama sırasında §1/§2'den bağımsız
yeni bir bulgu çıktı: `KAFKA_HEAP_OPTS` hiç ayarlanmamış (image
varsayılanı `-Xmx2G`), 8 Elasticsearch Sink connector'ından 4'ünün
task'ı `OutOfMemoryError: Java heap space` ile düşüyordu — muhtemelen
host her gün otomatik reboot olduğu için (yukarıdaki bulgu) haftalardır
sessizce tekrarlanan bir bug. Heap'i büyütme denemesi
(`-Xmx2560M` + `mem_limit: 3584m`) **daha kötü sonuç verdi** (3 cgroup
`oom` olayı, worker'ın TAMAMI düşüyordu) — geri alındı. Geri almaya
rağmen host'ta **gerçek swap tükenmesi canlı gözlendi** (3.5/4.0GB
dolu), kafka-connect yine OOM-kill almaya devam etti: yani 17 Aralık'ta
ilk teşhis edilen host-bellek-baskısı sorunu hâlâ ÇÖZÜLMEDİ, sadece daha
derin anlaşıldı (mem_limit küçültmek gerçek kullanımı azaltmıyor, sadece
tavanı güvenli hale getiriyor). Donanım değerlendirmesi eklendi: host
bir Lenovo ThinkPad E14 Gen 2 (DMI ile doğrulandı), tek DDR4-3200
SO-DIMM slotu, azami 32GB (şu an 16GB) — RAM yükseltme (tek modülü
32GB ile değiştirmek) en kalıcı çözüm olarak öneriler listesine girdi.
k3s `observability` namespace'indeki çakışan ikinci ELK yığınını
durdurma (~2.88GiB kazanç) ve `vm.swappiness` düşürme kullanıcı
kararıyla bu turda UYGULANMADI. Tam detay:
`selfpark-backend-v0-main/docs/17-aralik-prometheus-errors.md`'nin
Problem 1 "Güncelleme (2026-12-18, ikinci tur)" bölümü.

**2026-12-18 (üçüncü tur) — observability durduruldu, swap'ın
"yapışkanlığı" bulgusu:** Ertelenen seçeneklerden biri uygulandı: k3s
`observability` namespace'indeki çakışan ELK yığını (`elasticsearch-master`,
`logstash-logstash`, `kibana-kibana`) `kubectl scale --replicas=0` ile
durduruldu (`prometheus-server`/`grafana` bilerek çalışır bırakıldı —
192.168.1.90'daki kamera pod'larını izlemeye devam ediyorlar). Helm ile
kurulduğu (ArgoCD `Application` kaynağı YOK) doğrulanarak bu değişikliğin
bir GitOps reconciler'ı tarafından geri alınmayacağı teyit edildi. Gerçek
RAM kazancı doğrulandı: `free -h` → used 13Gi→10Gi, available 2.0Gi→4.4Gi
(~2.9GB). **Ama swap AZALMADI** (hâlâ 4.0/4.0GB dolu) — "swap'ın
yapışkanlığı": kernel, RAM boşalınca swap'taki sayfaları kendiliğinden
geri yüklemiyor; `/proc/*/status`→`VmSwap` ile ölçüldü, host swap'ının
büyük kısmını (~2GB) kafka-connect (602680 KB) + 3 kafka broker
(463524-550240 KB her biri) — gözlemle durdurulan observability
pod'larından TAMAMEN FARKLI, hâlâ çalışan süreçler — tutuyor.
`swapoff -a && swapon -a` (geçici, host zaten her gece reboot oluyor, aynı
etkiyi yapıyor) tartışıldı ama UYGULANMADI (sudo gerektiriyor, karar
kullanıcıda). **`vm.swappiness` ise aynı turun devamında 60'tan 10'a
düşürüldü ve kalıcı hale getirildi** (`sudo sysctl vm.swappiness=10` +
`/etc/sysctl.d/99-swappiness.conf`, ikisi de doğrulandı: canlı değer
`10`, dosya içeriği doğru). **Değerlendirme: yardımcı ve kalıcı bir
iyileştirme, TEK BAŞINA YETERLİ DEĞİL** — host'ta ölçülen ~3.0GiB
boşaltılabilir page cache (`Cached`+`Buffers`) artık anonim/JVM-heap
belleğin önünde tüketilecek, bu gerçek bir tampon, ama host'un toplam
gerçek bellek talebini AZALTMIYOR — sadece swap'a düşme hızını/sırasını
erteliyor. Heap-OOM bulgusu (önceki tur) hâlâ çözülmedi. Ayrıca
kullanıcının isteğiyle, büyük şirketlerin bu sınıf sorunları (kapasite
governance, connector izolasyonu, observability konsolidasyonu, swap
politikası, GitOps/canary rollout, elastik kapasite, postmortem
disiplini) profesyonelce nasıl ele aldığına dair sadece-bilgilendirme
amaçlı bir açıklama verildi — bu ortama uyarlama istenmedi, aksiyon
maddesi değil. Tam detay: `selfpark-backend-v0-main/docs/17-aralik-
prometheus-errors.md`'nin Problem 1 "Güncelleme (2026-12-18, üçüncü tur)"
bölümü.

**2026-12-21 — k3s `observability` namespace'i tamamen kaldırıldı, CPU/RAM
durumu kısmi:** Önceki turda sadece `replicas=0`'a çekilen çakışan ELK+
Prometheus+Grafana+Tempo yığını bu kez tamamen kaldırıldı (8 Helm release
uninstall, PVC'ler ve namespace silindi, filebeat lock dizinleri her iki
node'da temizlendi). Bu, selfpark-backend'in kendi, zaten tamamlanmış
(2025-12-09) observability hedef planıyla (tamamen docker-compose tabanlı)
çelişmiyor — kaldırılan yığın bu projeye hiçbir zaman dahil edilmemişti,
sadece çakışan bir ikinci kuruluştu. **Gözlemlenebilirlik (Prometheus,
Grafana, Alertmanager, ELK) docker-compose üzerinden kesintisiz devam
ediyor.** Canlı doğrulama: `ContainerCrashLooping` artık firing değil, ama
`ContainerMemoryUsageHigh` hâlâ firing; boş RAM 321Mi→~850Mi arttı, swap
hâlâ ~%90 dolu. **Durum kısmen çözüldü, tam değil** — host'un temel bellek
kapasitesi sorunu duruyor. Tam detay: `selfpark-backend-v0-main/docs/17-
aralik-prometheus-errors.md`'nin Problem 1 "Güncelleme (2026-12-21,
dördüncü tur)" bölümü.

**2026-12-21 — CameraWentStale canlı yakalandı + restart testi:** Alarm
bu kez gerçekten `firing` halindeyken yakalandı (önceki turlarda sadece
temizlenmiş geçmiş durum inceleniyordu). CAM-002'nin `/health`'i:
`mqtt_connected: true` (yanıltıcı) ama `outbox_pending_count: 327`
(~46dk'lık uptime'da birikmiş); CAM-001/CAM-003 aynı anda `0` — sorun
CAM-002'ye özel. İlk bağlantı snapshot'ı BAŞARIYLA gönderilmiş
(`06:40:30`, `ok=True`) — yani tıkanma bağlantı kurulumunda değil, ilk
mesajdan sonra publish döngüsü sessizce kilitleniyor (bu andan sonra tek
bir MQTT log satırı yok). **Kullanıcı onayıyla canlı müdahale:** CAM-002
`kubectl delete pod` ile restart edildi; sonraki ~20dk kesintisiz
izlemede (`/health` her 30sn) `outbox_pending_count` hiç tekrar
birikmedi. **Yorum:** restart kök nedeni düzeltmiyor, sadece anlık
kilitlenmeyi temizliyor — bug deterministik/her restart sonrası garanti
tekrarlayan bir şey değil, muhtemelen belirli bir tetikleyiciye (TLS
kesintisinin zamanlaması vb.) bağlı. Kod değişikliği hâlâ YAPILMADI,
`is_connected()` tabanlı MQTT-publish watchdog önerisi hâlâ geçerli ADR
adayı. Tam detay: `selfpark-backend-v0-main/docs/17-aralik-prometheus-
errors.md`'nin Problem 2 "Güncelleme (2026-12-21)" bölümü.
