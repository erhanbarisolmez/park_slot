"""selfpark-backend'e kamera doluluk verisi yayınlayan MQTT publisher.

ADR-001'den itibaren İKİ ayrı kanal var:

1. Delta (normal akışın TAMAMI, publish_slot_changed - OutboxWorker'ın her
   flush'ta çağırdığı tek yol):
       Topic:   selfpark/camera/{camera_code}/slotChanged
       Payload: {"slotId": "<camera_code>-<slot_id>", "previousStatus": str|null,
                 "currentStatus": "EMPTY"|"OCCUPIED"|"UNKNOWN", "version": int,
                 "epoch": int|null, "timestamp": epoch-millis}

2. Snapshot (her (yeniden) MQTT bağlantısında, en güncel state ile -
   enable_startup_snapshot ile kaydedilen provider'dan okunur, publish_raw
   üzerinden gönderilir; ADR-008/periyodik (timer tabanlı) reconciliation
   hâlâ Aşama 4'e bırakıldı, bu sadece bağlantı olayına bağlı):
       Topic:   selfpark/camera/{camera_code}/detection
       Payload: {"slots": {"<camera_code>-<slot_id>": "EMPTY"|"OCCUPIED"|"UNKNOWN", ...},
                 "epoch": int|null}

Aşama 7 (PR b): her iki payload'a da "epoch" eklendi (process başına kalıcı,
restart'tan bağımsız - bkz. services/outbox.py Outbox.load_or_generate_epoch).
Geriye uyumluluk için opsiyonel (varsayılan None -> JSON'da null) - eski
OutboxWorker/test çağrıları epoch vermeden de çalışır.

GAP #20/ADR-012 (ön-koşul): her iki payload'a opsiyonel confidence bilgisi
eklenebilir ("confidence" tekil slot için, "confidences" tam snapshot için) -
ama "epoch"ten farklı olarak, verilmediğinde/boş olduğunda anahtar HİÇ
eklenmez (null olarak da değil) - mevcut testlerin/tüketicilerin tam payload
eşitliği beklentisini bozmamak için. Değer verilince eklenir, backend
tarafında bu ADR'nin füzyon tüketicisi dışında hiçbir şey bu alanı okumaz.

Koordinat/layout bilgisi bu akışın parçası değildir; o, tools/register_slot_layout.py
ile bir kez ayrı kaydedilir (bkz. o dosyanın docstring'i).

Slot key'leri camera_code ile prefixlenir ("CAM-001-1", "CAM-002-1", ...):
backend tarafında park_slot_occupancy tek bir parkı (park_info_id) temsil
eder ve birden fazla kamera aynı parka bağlanabilir (bkz. selfpark-backend
ParkOccupancyManager) - ham slot id'leri (1, 2, 3, ...) kameralar arasında
çakışabildiğinden, prefix olmadan farklı kameraların aynı slot id'si aynı
map anahtarını paylaşıp birbirinin durumunu/layout'unu ezer.

Publish her zaman best-effort'tur: MQTT'ye bağlanamamak veya publish hatası
pipeline'ı asla durdurmaz, sadece loglanır.
"""

import json
import logging
import threading
import time
from typing import Callable, Optional

from park_slot.annotation.schema import ParkingStatus, SlotState
from park_slot.settings import MqttConfig

logger = logging.getLogger(__name__)


class MqttPublisher:
    def __init__(
        self,
        settings: MqttConfig,
        camera_id: str,
        state_store,
        client=None,
    ):
        self._settings = settings
        self._camera_id = camera_id
        self._state_store = state_store
        # RLock (reentrant) - OI-O / GAP #15-C7: publish_slot_changed artık publish()
        # çağrısını da bu kilit altında yapıyor; QoS 0'da paho on_publish'i publish()
        # DÖNMEDEN ÖNCE, AYNI thread'de senkron tetikler - normal Lock bu durumda
        # kendi kendini kilitlerdi (_on_publish de aynı kilidi istiyor). Bu tasarım
        # zaten QoS>=1'i öngördüğü için (gerçek PUBACK anlamı yok QoS 0'da) bu dal
        # pratikte kullanılmıyor, ama RLock yine de güvenli/ucuz bir garanti.
        self._lock = threading.RLock()
        self._last_payload: Optional[dict] = None
        self._client = None
        self._snapshot_provider: Optional[Callable[[], dict]] = None
        self._snapshot_epoch: Optional[int] = None
        # OI-O / GAP #15-C7: mid -> (kayıt_zamanı, on_ack) eşlemesi. publish_slot_changed'in
        # döndürdüğü MQTTMessageInfo.mid, broker PUBACK'i on_publish'te GERÇEKTEN
        # geldiğinde ilgili outbox satırını (OutboxWorker'ın geçirdiği callback
        # üzerinden) "gönderildi" işaretlemek için kullanılır - yerel client.publish()
        # çağrısının başarıyla kuyruğa alınması (eski davranış) YETERLİ DEĞİL,
        # broker'ın mesajı fiilen aldığını onaylaması gerekir.
        #
        # Kayıt zamanı tutuluyor çünkü: broker bir mid için PUBACK'i hiç göndermezse
        # (anormal/sürekli bozuk bağlantı - mesajın kendisi outbox'ta zaten her
        # tick'te YENİ bir mid ile yeniden denenir) bu harita sınırsız büyürdü -
        # _prune_stale_pending_acks her yeni kayıtta eskileri süpürür.
        self._pending_acks: dict[int, tuple[float, Callable[[], None]]] = {}

        if not settings.enabled:
            logger.info("MQTT publisher devre dışı (mqtt.enabled=false).")
            return

        self._client = client if client is not None else self._connect()
        if self._client is not None:
            # _connect() içinde değil burada: test'lerin enjekte ettiği client
            # (constructor'a client=... geçirilen) _connect()'i hiç çağırmıyor,
            # on_connect için zaten izlenen desenle aynı (bkz. enable_startup_snapshot).
            self._client.on_publish = self._on_publish

    def _connect(self):
        try:
            import paho.mqtt.client as mqtt

            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"park_slot_{self._camera_id}_pub",
            )
            # OI-E: mosquitto artık anonim bağlantı kabul etmiyor (allow_anonymous
            # false) - username boşsa (örn. lokal/eski broker) credential gönderilmez.
            if self._settings.username:
                client.username_pw_set(self._settings.username, self._settings.password)
            client.connect_async(self._settings.broker_host, self._settings.broker_port)
            # loop_start() kalıcı bir arka plan network thread'i açar - bu,
            # CPU_LIMIT'e pinlenmemiş bir thread eklemek demektir.
            client.loop_start()
            logger.info(
                "MQTT publisher broker'a bağlanıyor: %s:%d (camera_code=%s)",
                self._settings.broker_host, self._settings.broker_port, self._settings.camera_code,
            )
            return client
        except Exception as e:
            logger.error("MQTT broker'a bağlanılamadı: %s", e)
            return None

    def enable_startup_snapshot(
        self, provider: Callable[[], tuple[dict, dict]], epoch: Optional[int] = None
    ) -> None:
        """Bağlantı kurulduğunda (ilk bağlantı veya herhangi bir sonraki
        yeniden bağlanma) en güncel tam state'i best-effort snapshot olarak
        gönder.

        Neden on_connect'e bağlı: _connect() connect_async kullandığı için
        constructor bittiğinde client henüz bağlı olmayabilir - çağıran
        tarafın (bkz. __main__.py) hemen publish_raw çağırması, is_connected()
        false olduğu için snapshot'ı sessizce (retry'sız) kaybedebiliyordu.
        on_connect'e bağlamak hem bu ilk-bağlantı yarışını giderir hem de
        broker restart/ağ kesintisi sonrası otomatik resync sağlar - periyodik
        bir timer DEĞİL, sadece bağlantı olayına tepki.

        epoch: Aşama 7 (PR b) - process başına kalıcı epoch (Outbox.epoch),
        bağlantı/reconnect snapshot'larına da taşınır. Bu olmadan (önceki bug),
        saati bozuk bir pod'un reconnect anındaki snapshot'ı epoch=null
        giderdi - tam da backend'in epoch-bazlı ileri-kaymış-saat korumasına
        en çok ihtiyaç duyulan anda o koruma devre dışı kalırdı.

        provider: GAP #20/ADR-012 (ön-koşul) ile sözleşmesi (statuses, confidences)
        ikilisi döndürecek şekilde değişti (eskiden sadece statuses dict'i) -
        Outbox.read_full_state ile aynı imza.
        """
        if self._client is None:
            return
        self._snapshot_provider = provider
        self._snapshot_epoch = epoch
        self._client.on_connect = self._on_connect
        if self._client.is_connected():
            # connect_async bu çağrıdan önce tamamlanmış olabilir - bu
            # durumda on_connect bir daha tetiklenmeyecek, burada elle
            # bir kez gönderilir.
            self._send_snapshot()

    def _on_connect(self, client, userdata, connect_flags, reason_code, properties=None) -> None:
        if reason_code == 0:
            self._send_snapshot()

    def _on_publish(self, client, userdata, mid, reason_code=None, properties=None) -> None:
        """OI-O / GAP #15-C7: broker'ın bu mid için PUBACK'i (QoS 1) gönderdiği
        an - paho'nun network thread'inde çalışır. publish_slot_changed'in
        kaydettiği on_ack callback'i burada, GERÇEK teslim onayı geldiğinde
        tetiklenir (publish() çağrısının yerel kuyruğa alınma anında DEĞİL)."""
        with self._lock:
            entry = self._pending_acks.pop(mid, None)
        if entry is not None:
            _registered_at, on_ack = entry
            on_ack()

    _PENDING_ACK_MAX_AGE_SECONDS = 300

    def _prune_stale_pending_acks(self, now: float) -> None:
        """OI-O / GAP #15-C7: broker bir mid için PUBACK'i hiç göndermezse
        (ör. bağlantı sessizce bozulmuş) o kayıt _pending_acks'te sonsuza kadar
        kalırdı - mesajın kendisi outbox tarafında zaten her tick'te YENİ bir
        mid ile yeniden deneniyor, bu eski kayıt artık hiçbir işe yaramıyor.
        Çağıran bu metodu kilit ALTINDA çağırmalı (bkz. publish_slot_changed)."""
        stale_mids = [
            mid for mid, (registered_at, _) in self._pending_acks.items()
            if now - registered_at > self._PENDING_ACK_MAX_AGE_SECONDS
        ]
        for mid in stale_mids:
            del self._pending_acks[mid]

    def _send_snapshot(self) -> None:
        if self._snapshot_provider is None:
            return
        full_state, full_confidences = self._snapshot_provider()
        if not full_state:
            return
        sent = self.publish_raw(full_state, confidences=full_confidences, epoch=self._snapshot_epoch)
        logger.info(
            "Bağlantı snapshot'ı gönderildi: %d slot (ok=%s)", len(full_state), sent,
        )

    def is_connected(self) -> bool:
        """C5: /health ve /metrics'in bilgi amaçlı raporlayabilmesi için - mqtt.enabled=false
        ya da client henüz kurulmadıysa False döner, aksi halde paho'nun kendi bağlantı
        durumunu yansıtır.

        UYARI (OI-gözlemlenen "connected-but-silent" bug'ı, 2026-12-21): bu bayrak
        paho'nun İÇ durumudur, soketin fiilen çalıştığının KANITI değildir - yarı-açık
        bir TCP bağlantısında (broker/ağ sessizce düşmüş ama ne RST ne de paho'nun
        keepalive/PINGRESP zaman aşımı tetiklenmiş) bu metod süresiz olarak True
        dönmeye devam edebilir, publish_slot_changed/publish_raw de buna güvenip
        'kuyruğa alındı' (True) döner ama broker'dan PUBACK hiç gelmez. Bu yüzden
        OutboxWorker, tek başına bu bayrağa değil, uçtan uca kanıta (outbox'ın
        gerçekten boşalıp boşalmadığına, bkz. force_reconnect + Outbox.
        oldest_pending_age_seconds) dayanan bir watchdog da çalıştırır."""
        return self._client is not None and self._client.is_connected()

    def force_reconnect(self) -> None:
        """OI (2026-12-21) - MQTT publish watchdog: is_connected() yukarıdaki
        uyarıda açıklanan "connected-but-silent" durumu kendi başına fark
        edemediği için, OutboxWorker outbox'ın uzun süredir boşalmadığını
        (uçtan uca kanıt - PUBACK'ler gelmiyor) tespit ettiğinde bu metodu
        çağırır. paho'nun `reconnect()`'i mevcut (muhtemelen ölü) soketi kapatıp
        aynı parametrelerle senkron olarak yeniden bağlanmayı dener - bu, ne
        olduğundan bağımsız olarak (gerçekten kopuk ya da sadece sessizce
        tıkanmış) soketi sıfırdan, doğrulanmış bir duruma getirir. Ağ hâlâ
        erişilemezse reconnect() exception fırlatabilir - bu normal, bir
        sonraki watchdog tetiklemesi (veya paho'nun kendi arka plan reconnect
        döngüsü) tekrar dener, burada yutulup loglanır (pipeline'ı durdurmaz,
        modülün en üstteki "best-effort" ilkesiyle tutarlı)."""
        if self._client is None:
            return
        try:
            self._client.reconnect()
            logger.warning(
                "MQTT bağlantısı publish watchdog tarafından zorla yeniden kuruldu "
                "(camera_code=%s) - outbox uzun süredir boşalmıyordu.",
                self._settings.camera_code,
            )
        except Exception as e:
            logger.error("MQTT zorla yeniden bağlanma başarısız: %s", e)

    def on_slot_change(self, _state: SlotState) -> None:
        """StateStore.on_change callback'i. Parametre olarak gelen tek slot
        kullanılmaz - tetiklendiğinde kameranın TAM snapshot'ı yayınlanır.

        NOT: Aşama 1 (SQLite outbox) ile prod wiring'de bu callback artık
        state_store.on_change'e kaydedilmiyor - canlı publish yolu, outbox
        poller'ın tek yetkili publish yoluna devredildi (bkz. __main__.py).
        Metod burada kalıyor, hâlâ test kapsamında."""
        if self._client is None:
            return
        try:
            self.publish(self._state_store.get_status())
        except Exception as e:
            logger.error("MQTT publish hazırlığı başarısız: %s", e)

    def publish(self, parking_status: ParkingStatus) -> bool:
        slot_statuses = {slot.id: slot.status.value.upper() for slot in parking_status.slots}
        confidences = {slot.id: slot.confidence for slot in parking_status.slots}
        return self.publish_raw(slot_statuses, confidences=confidences)

    def publish_raw(
        self,
        slot_statuses: dict,
        confidences: Optional[dict] = None,
        epoch: Optional[int] = None,
        bypass_dedup: bool = False,
    ) -> bool:
        """slot_id -> status string haritasını yayınlar. OutboxWorker'ın tek
        giriş noktası - dönüş değeri (True=başarılı, False=başarısız/atlandı)
        outbox'ın bir kaydı 'gönderildi' işaretleyip işaretlemeyeceğini belirler.

        paho-mqtt, QoS>=1'de bağlantı koptuğunda publish()'te exception
        fırlatmaz (mesajı kendi iç kuyruğuna alır, başarısız bir rc döner) -
        bu yüzden hem is_connected() hem dönen rc kontrol ediliyor; yalnızca
        exception'a bakmak outbox'ı gerçekte gitmemiş bir mesajı 'gönderildi'
        sanmaya iter ve tüm özelliğin amacını boşa çıkarır.

        epoch: Aşama 7 (PR b), process başına kalıcı epoch - opsiyonel
        (varsayılan None), eski çağrı yerleri/testler etkilenmez.

        bypass_dedup: ADR-008'in periyodik reconciliation bacağı (b) - "edge
        periyodik olarak bir snapshot gönderir, backend KOŞULSUZ yazar" -
        _last_payload dedup'ı ile çelişir: sahne değişmediğinde dedup hiçbir
        şey göndermeden sessizce 'başarılı' döner, periyodik bacağın asıl
        amacını (backend satırı bir şekilde kaybolur/bozulursa bile en geç
        bir snapshot aralığında kendini düzeltmesi) boşa çıkarır (canlı
        gözlemde doğrulandı: CAM-002/CAM-003, sahne durağan olduğu için
        164+ dakikadır hiç gerçek publish yapmamış). `_send_snapshot`
        (bağlantı-olayı tetikli, varsayılan bypass_dedup=False) için dedup
        KORUNUYOR - orada gerçek bir amacı var (reconnect storm'da flood
        önleme, ADR-008'in kapsamı dışında ayrı bir operasyonel kaygı).
        OutboxWorker.snapshot_once (periyodik, 5dk sabit timer, storm riski
        yok) bypass_dedup=True geçirerek ADR-008'in gerektirdiği koşulsuz
        gönderimi sağlar.
        """
        if self._client is None or not self._client.is_connected():
            return False

        payload_slots = {
            f"{self._settings.camera_code}-{sid}": status
            for sid, status in slot_statuses.items()
        }

        with self._lock:
            # Dedup KASITLI olarak sadece status'e (payload_slots) bakıyor -
            # confidence frame-to-frame doğal olarak dalgalanır, dedup anahtarına
            # dahil edilseydi durağan bir sahnede bile her çağrı "değişti"
            # sayılıp dedup'ın flood-önleme amacını boşa çıkarırdı.
            if not bypass_dedup and payload_slots == self._last_payload:
                return True

        topic = f"selfpark/camera/{self._settings.camera_code}/detection"
        body_dict = {"slots": payload_slots, "epoch": epoch}
        if confidences:
            body_dict["confidences"] = {
                f"{self._settings.camera_code}-{sid}": confidence
                for sid, confidence in confidences.items()
            }
        body = json.dumps(body_dict)
        try:
            info = self._client.publish(topic, body, qos=self._settings.qos)
            if info is not None and getattr(info, "rc", 0) != 0:
                logger.error("MQTT publish başarısız (topic=%s, rc=%s)", topic, info.rc)
                return False
        except Exception as e:
            logger.error("MQTT publish başarısız (topic=%s): %s", topic, e)
            return False

        with self._lock:
            self._last_payload = payload_slots
        return True

    def publish_slot_changed(
        self,
        slot_id: int,
        prev_status: Optional[str],
        status: str,
        version: int,
        confidence: Optional[float] = None,
        epoch: Optional[int] = None,
        on_ack: Optional[Callable[[], None]] = None,
    ) -> bool:
        """ADR-001 delta kanalı - OutboxWorker'ın tek giriş noktası (normal
        akışın tamamı buradan geçer). publish_raw (tam snapshot) ile aynı
        best-effort/ack kontrolü (is_connected + rc); dedup YOK - her outbox
        satırı zaten tekil bir değişikliği temsil ediyor, tekrar aynı payload
        gelmez.

        epoch: Aşama 7 (PR b), process başına kalıcı epoch - opsiyonel
        (varsayılan None), eski çağrı yerleri/testler etkilenmez.

        confidence: GAP #20/ADR-012 (ön-koşul) - opsiyonel, verilmezse
        payload'a hiç eklenmez (bkz. modül docstring'i).

        on_ack: OI-O / GAP #15-C7 - verilirse, broker bu mesaj için PUBACK
        gönderdiğinde (_on_publish, GERÇEK teslim onayı) çağrılır - dönüş
        değeri True olsa da (yerel kuyruğa başarıyla alındı anlamına gelir)
        on_ack o anda ÇAĞRILMAZ. mid bilinmiyorsa (sahte/eksik client, testler)
        hemen çağrılır - eski senkron davranışla geriye uyumluluk için."""
        if self._client is None or not self._client.is_connected():
            return False

        topic = f"selfpark/camera/{self._settings.camera_code}/slotChanged"
        body_dict = {
            "slotId": f"{self._settings.camera_code}-{slot_id}",
            "previousStatus": prev_status,
            "currentStatus": status,
            "version": version,
            "epoch": epoch,
            "timestamp": int(time.time() * 1000),
        }
        if confidence is not None:
            body_dict["confidence"] = confidence
        body = json.dumps(body_dict)
        ack_now = False
        try:
            # publish() ve _pending_acks kaydı AYNI kilit altında - _on_publish de
            # aynı kilidi tuttuğu için (bkz. _on_publish), broker'ın PUBACK'i publish()
            # döner dönmez (ör. loopback broker'da) gelse bile, kayıt tamamlanmadan
            # _on_publish bu mid'i işleyemez. Kilit publish()'ten SONRAYA alınsaydı,
            # publish() ile kayıt arasındaki o kısa aralıkta gelen bir PUBACK mid'i
            # haritada bulamaz, on_ack sessizce kaybolurdu (satır kaybolmaz - bir
            # sonraki tick'te yeniden denenir - ama gereksiz bir duplicate gönderime
            # yol açardı).
            with self._lock:
                info = self._client.publish(topic, body, qos=self._settings.qos)
                if info is not None and getattr(info, "rc", 0) != 0:
                    logger.error("MQTT slot-changed publish başarısız (topic=%s, rc=%s)", topic, info.rc)
                    return False
                if on_ack is not None:
                    mid = getattr(info, "mid", None)
                    if mid is None:
                        ack_now = True
                    else:
                        now = time.time()
                        self._prune_stale_pending_acks(now)
                        self._pending_acks[mid] = (now, on_ack)
        except Exception as e:
            logger.error("MQTT slot-changed publish başarısız (topic=%s): %s", topic, e)
            return False

        if ack_now:
            on_ack()
        return True
