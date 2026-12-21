"""MqttPublisher birim testleri - gerçek broker gerekmez, sahte client enjekte edilir."""

from unittest.mock import patch

from park_slot.annotation.schema import ParkingStatus, SlotState, SlotStatus
from park_slot.services.mqtt_publisher import MqttPublisher
from park_slot.settings import MqttConfig


class _FakeMessageInfo:
    def __init__(self, mid: int, rc: int = 0):
        self.mid = mid
        self.rc = rc


class FakeMqttClient:
    """Gerçek paho-mqtt Client'ın yerine geçen, yayınları bellekte tutan sahte client."""

    def __init__(self, raise_on_publish: bool = False, connected: bool = True, raise_on_reconnect: bool = False):
        self.published: list[tuple[str, str, int]] = []
        self._raise_on_publish = raise_on_publish
        self._connected = connected
        self._raise_on_reconnect = raise_on_reconnect
        self.on_connect = None
        self.on_publish = None
        self._next_mid = 1
        self.reconnect_calls = 0

    def is_connected(self) -> bool:
        return self._connected

    def reconnect(self) -> None:
        """OI (2026-12-21) - MqttPublisher.force_reconnect'in çağırdığı,
        gerçek paho Client.reconnect()'in yerine geçen sahte metod."""
        self.reconnect_calls += 1
        if self._raise_on_reconnect:
            raise RuntimeError("ağ erişilemez")

    def publish(self, topic: str, payload: str, qos: int = 1):
        if self._raise_on_publish:
            raise RuntimeError("broker bağlantısı yok")
        self.published.append((topic, payload, qos))
        mid = self._next_mid
        self._next_mid += 1
        return _FakeMessageInfo(mid)

    def simulate_connect(self, reason_code: int = 0) -> None:
        """Gerçek paho client'ın bağlantı kurulunca self.on_connect'i
        çağırmasını simüle eder (bkz. MqttPublisher._on_connect)."""
        self._connected = True
        if self.on_connect is not None:
            self.on_connect(self, None, None, reason_code)

    def simulate_puback(self, mid: int, reason_code: int = 0) -> None:
        """OI-O / GAP #15-C7: broker'ın bu mid için PUBACK gönderdiğini simüle
        eder (bkz. MqttPublisher._on_publish) - gerçek client'ta paho'nun
        network thread'inde, publish()'ten BAĞIMSIZ bir zamanda tetiklenir."""
        if self.on_publish is not None:
            self.on_publish(self, None, mid, reason_code)


def make_status(
    slots: dict[int, SlotStatus], camera_id: str = "cam1", confidences: dict[int, float] | None = None
) -> ParkingStatus:
    confidences = confidences or {}
    return ParkingStatus(
        camera_id=camera_id,
        total_slots=len(slots),
        slots=[
            SlotState(id=sid, label=f"S{sid}", status=status, confidence=confidences.get(sid, 0.0))
            for sid, status in slots.items()
        ],
    )


def make_settings(enabled: bool = True) -> MqttConfig:
    return MqttConfig(enabled=enabled, broker_host="localhost", broker_port=1883, camera_code="CAM-001", qos=1)


def test_is_connected_reflects_client_state():
    client = FakeMqttClient(connected=True)
    with patch.object(MqttPublisher, "_connect", return_value=client):
        publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None)

    assert publisher.is_connected() is True
    client._connected = False
    assert publisher.is_connected() is False


def test_is_connected_false_when_disabled():
    publisher = MqttPublisher(make_settings(enabled=False), camera_id="cam1", state_store=None)

    assert publisher.is_connected() is False


def test_force_reconnect_calls_client_reconnect():
    """OI (2026-12-21) - MQTT publish watchdog'un çağırdığı metod: is_connected()
    'connected-but-silent' durumunda hâlâ True dese bile, force_reconnect
    paho'nun reconnect()'ini çağırmalı."""
    client = FakeMqttClient(connected=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.force_reconnect()

    assert client.reconnect_calls == 1


def test_force_reconnect_swallows_exception():
    """Ağ hâlâ erişilemezse reconnect() exception fırlatabilir - bu pipeline'ı
    durdurmamalı, sadece loglanıp yutulmalı (modülün best-effort ilkesi)."""
    client = FakeMqttClient(connected=True, raise_on_reconnect=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.force_reconnect()  # exception fırlatmamalı

    assert client.reconnect_calls == 1


def test_force_reconnect_noop_when_disabled():
    """mqtt.enabled=false ise client hiç yok - force_reconnect sessizce no-op olmalı."""
    publisher = MqttPublisher(make_settings(enabled=False), camera_id="cam1", state_store=None)

    publisher.force_reconnect()  # exception fırlatmamalı/no-op


def test_publish_includes_unknown_slots():
    """UNKNOWN slotlar da payload'a dahil edilmeli - filtrelenmemeli."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    status = make_status({1: SlotStatus.EMPTY, 2: SlotStatus.OCCUPIED, 3: SlotStatus.UNKNOWN})
    publisher.publish(status)

    assert len(client.published) == 1
    topic, payload, qos = client.published[0]
    assert topic == "selfpark/camera/CAM-001/detection"
    assert qos == 1
    import json
    body = json.loads(payload)
    assert body == {
        "slots": {"CAM-001-1": "EMPTY", "CAM-001-2": "OCCUPIED", "CAM-001-3": "UNKNOWN"},
        "epoch": None,
        "confidences": {"CAM-001-1": 0.0, "CAM-001-2": 0.0, "CAM-001-3": 0.0},
    }


def test_publish_prefixes_slot_ids_with_camera_code():
    """Slot key'leri camera_code ile prefixlenmeli - aynı parka bağlı başka bir
    kamera aynı ham slot id'sini (örn. 1) kullanırsa backend'de map anahtarı
    çakışmasın (bkz. mqtt_publisher.py docstring'i)."""
    client = FakeMqttClient()
    settings = MqttConfig(enabled=True, broker_host="localhost", broker_port=1883, camera_code="CAM-002", qos=1)
    publisher = MqttPublisher(settings, camera_id="cam2", state_store=None, client=client)

    status = make_status({1: SlotStatus.EMPTY}, camera_id="cam2")
    publisher.publish(status)

    import json
    body = json.loads(client.published[0][1])
    assert body == {"slots": {"CAM-002-1": "EMPTY"}, "epoch": None, "confidences": {"CAM-002-1": 0.0}}


def test_dedup_skips_identical_snapshot():
    """Aynı snapshot art arda gelirse ikinci publish atlanmalı."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    status = make_status({1: SlotStatus.EMPTY})
    publisher.publish(status)
    publisher.publish(status)

    assert len(client.published) == 1


def test_changed_snapshot_publishes_again():
    """Snapshot değişirse tekrar publish edilmeli."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish(make_status({1: SlotStatus.EMPTY}))
    publisher.publish(make_status({1: SlotStatus.OCCUPIED}))

    assert len(client.published) == 2


def test_disabled_does_not_publish():
    """mqtt.enabled=false ise client hiç oluşturulmaz, publish no-op'tur."""
    publisher = MqttPublisher(make_settings(enabled=False), camera_id="cam1", state_store=None)

    assert publisher._client is None
    # client None olduğu için publish sessizce hiçbir şey yapmamalı (exception fırlatmamalı).
    publisher.publish(make_status({1: SlotStatus.EMPTY}))


def test_publish_exception_is_swallowed():
    """Client.publish hata fırlatırsa pipeline'ı etkilememeli (exception yutulur)."""
    client = FakeMqttClient(raise_on_publish=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    # Exception fırlatmamalı:
    publisher.publish(make_status({1: SlotStatus.EMPTY}))


def test_failed_publish_is_retried_on_next_call():
    """Publish başarısız olursa dedup state güncellenmemeli - aynı state bir
    sonraki publish() çağrısında tekrar denenmeli (sessiz veri kaybı bug'ının
    düzeltmesi: _last_payload artık yalnızca başarılı publish sonrası yazılıyor)."""
    client = FakeMqttClient(raise_on_publish=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    status = make_status({1: SlotStatus.EMPTY})
    publisher.publish(status)
    assert len(client.published) == 0

    client._raise_on_publish = False
    publisher.publish(status)

    assert len(client.published) == 1


def test_publish_raw_returns_false_when_disconnected():
    """paho-mqtt, bağlantı koptuğunda QoS>=1'de publish()'te exception
    fırlatmaz (sessizce kuyruklar) - bu yüzden is_connected() ÖNCEDEN
    kontrol edilmeli; disconnected durumda hiç publish denenmemeli."""
    client = FakeMqttClient(connected=False)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    result = publisher.publish_raw({1: "EMPTY"})

    assert result is False
    assert len(client.published) == 0


def test_publish_returns_true_on_success():
    """publish()/publish_raw() artık bool döndürüyor - OutboxWorker'ın
    başarı/başarısızlığı bilmesinin tek yolu bu."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    assert publisher.publish(make_status({1: SlotStatus.EMPTY})) is True


def test_publish_returns_false_on_exception():
    client = FakeMqttClient(raise_on_publish=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    assert publisher.publish(make_status({1: SlotStatus.EMPTY})) is False


def test_publish_slot_changed_sends_delta_to_slot_changed_topic():
    """ADR-001: delta mesajı ayrı bir topic'e (.../slotChanged), tam snapshot
    (.../detection) değil."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    result = publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3)

    assert result is True
    assert len(client.published) == 1
    topic, payload, qos = client.published[0]
    assert topic == "selfpark/camera/CAM-001/slotChanged"
    assert qos == 1
    import json
    body = json.loads(payload)
    assert body["slotId"] == "CAM-001-1"
    assert body["previousStatus"] == "EMPTY"
    assert body["currentStatus"] == "OCCUPIED"
    assert body["version"] == 3
    assert body["epoch"] is None
    assert isinstance(body["timestamp"], int)


def test_publish_slot_changed_returns_false_when_disconnected():
    client = FakeMqttClient(connected=False)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    result = publisher.publish_slot_changed(1, None, "EMPTY", 1)

    assert result is False
    assert len(client.published) == 0


def test_publish_slot_changed_returns_false_on_exception():
    client = FakeMqttClient(raise_on_publish=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    result = publisher.publish_slot_changed(1, None, "EMPTY", 1)

    assert result is False


def test_publish_slot_changed_no_dedup_same_payload_sent_twice():
    """Delta kanalında dedup yok - her outbox satırı tekil bir değişikliği
    temsil ediyor, publish_raw'daki _last_payload mantığı burada uygulanmaz."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3)
    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3)

    assert len(client.published) == 2


def test_publish_slot_changed_does_not_call_on_ack_before_puback():
    """OI-O / GAP #15-C7: client.publish() başarıyla kuyruğa alsa bile
    (lokal), broker PUBACK'i gelmeden on_ack ÇAĞRILMAMALI - yerel kuyruğa
    alınma 'gönderildi' anlamına gelmiyor."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)
    acked = []

    result = publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3, on_ack=lambda: acked.append(True))

    assert result is True
    assert acked == []


def test_publish_slot_changed_calls_on_ack_when_matching_puback_arrives():
    """PUBACK gerçekten gelince (doğru mid ile), on_ack tam o anda tetiklenir."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)
    acked = []

    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3, on_ack=lambda: acked.append(True))
    client.simulate_puback(mid=1)

    assert acked == [True]


def test_publish_slot_changed_on_ack_not_triggered_by_unrelated_puback():
    """Başka bir mid için gelen PUBACK, bu satırın on_ack'ini tetiklememeli -
    birden fazla bekleyen mesaj varken karışmadığını doğrular."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)
    acked = []

    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3, on_ack=lambda: acked.append(1))
    publisher.publish_slot_changed(2, "EMPTY", "OCCUPIED", 1, on_ack=lambda: acked.append(2))
    client.simulate_puback(mid=2)

    assert acked == [2]

    client.simulate_puback(mid=1)
    assert acked == [2, 1]


def test_publish_slot_changed_prunes_pending_acks_older_than_max_age():
    """OI-O / GAP #15-C7 review bulgusu: broker bir mid için PUBACK'i hiç
    göndermezse _pending_acks sınırsız büyürdü - her yeni kayıtta eskiler
    (>5dk) süpürülür, bu durumda gecikmiş bir PUBACK gelse de artık hiçbir
    şeyi tetiklemez (mesajın kendisi outbox'ta zaten yeni bir mid'le
    yeniden deneniyor olurdu)."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)
    acked = []

    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3, on_ack=lambda: acked.append(1))
    stale_registered_at, stale_on_ack = publisher._pending_acks[1]
    publisher._pending_acks[1] = (stale_registered_at - 301, stale_on_ack)

    publisher.publish_slot_changed(2, "EMPTY", "OCCUPIED", 1, on_ack=lambda: acked.append(2))

    assert 1 not in publisher._pending_acks
    assert 2 in publisher._pending_acks

    client.simulate_puback(mid=1)
    assert acked == []  # süpürülmüştü, geciken PUBACK artık hiçbir şey tetiklemiyor

    client.simulate_puback(mid=2)
    assert acked == [2]


def test_enable_startup_snapshot_sends_immediately_when_already_connected():
    """Client enable_startup_snapshot çağrıldığında zaten bağlıysa (paho'nun
    connect_async'i bu çağrıdan önce tamamlanmış), on_connect bir daha
    tetiklenmeyeceği için provider hemen bir kez çağrılıp publish edilmeli."""
    client = FakeMqttClient(connected=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.enable_startup_snapshot(lambda: ({1: "EMPTY", 2: "OCCUPIED"}, {}))

    assert len(client.published) == 1
    topic, payload, _ = client.published[0]
    assert topic == "selfpark/camera/CAM-001/detection"
    import json
    assert json.loads(payload) == {"slots": {"CAM-001-1": "EMPTY", "CAM-001-2": "OCCUPIED"}, "epoch": None}


def test_enable_startup_snapshot_includes_given_epoch():
    """Aşama 7 (PR b) code-review bulgusu: bağlantı/reconnect snapshot'ı da
    epoch taşımalı - saati bozuk bir pod'un reconnect anında epoch=null
    gönderip backend'in ileri-kaymış-saat korumasını atlatmasını önler."""
    client = FakeMqttClient(connected=True)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.enable_startup_snapshot(lambda: ({1: "EMPTY"}, {}), epoch=1732600000000)

    import json
    body = json.loads(client.published[0][1])
    assert body == {"slots": {"CAM-001-1": "EMPTY"}, "epoch": 1732600000000}


def test_enable_startup_snapshot_sends_on_later_connect():
    """Client henüz bağlı değilken enable_startup_snapshot çağrılırsa, hemen
    publish denenmemeli; bağlantı kurulduğunda (on_connect tetiklenince)
    provider'dan okunan en güncel state gönderilmeli."""
    client = FakeMqttClient(connected=False)
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.enable_startup_snapshot(lambda: ({1: "EMPTY"}, {}))
    assert len(client.published) == 0

    client.simulate_connect()

    assert len(client.published) == 1
    topic, payload, _ = client.published[0]
    assert topic == "selfpark/camera/CAM-001/detection"
    import json
    assert json.loads(payload) == {"slots": {"CAM-001-1": "EMPTY"}, "epoch": None}


def test_on_slot_change_uses_state_store_snapshot():
    """on_slot_change, gelen tek slotu değil state_store.get_status()'un TAM snapshot'ını yayınlamalı."""

    class FakeStateStore:
        def get_status(self):
            return make_status({1: SlotStatus.EMPTY, 2: SlotStatus.OCCUPIED})

    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=FakeStateStore(), client=client)

    changed_slot = SlotState(id=1, label="S1", status=SlotStatus.EMPTY)
    publisher.on_slot_change(changed_slot)

    assert len(client.published) == 1
    import json
    body = json.loads(client.published[0][1])
    assert body == {
        "slots": {"CAM-001-1": "EMPTY", "CAM-001-2": "OCCUPIED"},
        "epoch": None,
        "confidences": {"CAM-001-1": 0.0, "CAM-001-2": 0.0},
    }


def test_publish_raw_includes_given_epoch():
    """Aşama 7 (PR b): epoch verilirse payload'a dahil edilmeli."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_raw({1: "EMPTY"}, epoch=1732600000000)

    import json
    body = json.loads(client.published[0][1])
    assert body == {"slots": {"CAM-001-1": "EMPTY"}, "epoch": 1732600000000}


def test_publish_raw_bypass_dedup_sends_even_when_payload_unchanged():
    """ADR-008 düzeltmesi: bypass_dedup=True ile aynı payload art arda
    gönderilse de İKİSİ de gerçekten MQTT'ye gider - periyodik reconciliation
    (OutboxWorker.snapshot_once) için gereken 'koşulsuz yaz' garantisi."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_raw({1: "EMPTY"}, bypass_dedup=True)
    publisher.publish_raw({1: "EMPTY"}, bypass_dedup=True)

    assert len(client.published) == 2


def test_publish_raw_default_dedup_still_applies_when_bypass_not_given():
    """bypass_dedup verilmezse (varsayılan False) mevcut dedup davranışı
    değişmemeli - _send_snapshot (reconnect-storm koruması) için önemli."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_raw({1: "EMPTY"})
    publisher.publish_raw({1: "EMPTY"})

    assert len(client.published) == 1


def test_publish_slot_changed_includes_given_epoch():
    """Aşama 7 (PR b): epoch verilirse delta payload'ına dahil edilmeli."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3, epoch=1732600000000)

    import json
    body = json.loads(client.published[0][1])
    assert body["epoch"] == 1732600000000


def test_publish_slot_changed_includes_given_confidence():
    """GAP #20/ADR-012 (ön-koşul): confidence verilirse delta payload'ına dahil edilmeli."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3, confidence=0.87)

    import json
    body = json.loads(client.published[0][1])
    assert body["confidence"] == 0.87


def test_publish_slot_changed_omits_confidence_key_when_not_given():
    """confidence verilmezse payload'a hiç eklenmemeli (null olarak da değil) -
    eski çağrı yerleri/testlerin tam payload eşitliği bozulmasın."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_slot_changed(1, "EMPTY", "OCCUPIED", 3)

    import json
    body = json.loads(client.published[0][1])
    assert "confidence" not in body


def test_publish_raw_includes_given_confidences():
    """GAP #20/ADR-012 (ön-koşul): confidences verilirse snapshot payload'ına
    slots ile PARALEL bir map olarak dahil edilmeli, camera_code prefix'i
    slots ile aynı şekilde uygulanmalı."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_raw({1: "EMPTY", 2: "OCCUPIED"}, confidences={1: 0.6, 2: 0.93})

    import json
    body = json.loads(client.published[0][1])
    assert body["confidences"] == {"CAM-001-1": 0.6, "CAM-001-2": 0.93}


def test_publish_raw_omits_confidences_key_when_not_given():
    """confidences verilmezse (veya boşsa) payload'a hiç eklenmemeli - eski
    çağrı yerleri/testlerin tam payload eşitliği bozulmasın."""
    client = FakeMqttClient()
    publisher = MqttPublisher(make_settings(), camera_id="cam1", state_store=None, client=client)

    publisher.publish_raw({1: "EMPTY"})

    import json
    body = json.loads(client.published[0][1])
    assert "confidences" not in body


def test_connect_sets_username_pw_when_configured():
    """OI-E: mosquitto artık anonim bağlantı kabul etmiyor - username verilmişse
    paho client'a username_pw_set ile aktarılmalı, connect_async'ten ÖNCE."""
    settings = MqttConfig(
        enabled=True, broker_host="localhost", broker_port=1883,
        camera_code="CAM-001", qos=1, username="camuser", password="campass",
    )
    with patch("paho.mqtt.client.Client") as mock_client_cls:
        fake_client = mock_client_cls.return_value
        MqttPublisher(settings, camera_id="cam1", state_store=None)

    fake_client.username_pw_set.assert_called_once_with("camuser", "campass")
    fake_client.connect_async.assert_called_once_with("localhost", 1883)


def test_connect_skips_username_pw_when_not_configured():
    """Geriye dönük uyumluluk: username boşsa (lokal/eski broker) credential
    hiç gönderilmemeli."""
    with patch("paho.mqtt.client.Client") as mock_client_cls:
        fake_client = mock_client_cls.return_value
        MqttPublisher(make_settings(), camera_id="cam1", state_store=None)

    fake_client.username_pw_set.assert_not_called()
