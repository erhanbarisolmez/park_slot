"""OI-O doğrulama (a, 2026-12-10): gerçek bir Mosquitto broker'ına karşı,
edge process'inin PUBACK'ten ÖNCE öldüğü senaryoyu kanıtlar.

Senaryo: broker `docker pause` ile dondurulur -> edge bir satır yazıp
yayınlamaya çalışır (yerel kuyruğa alınır ama PUBACK asla gelmez, outbox
satırı sent_at=NULL kalır) -> edge "öldürülür" (Outbox/MqttPublisher/
OutboxWorker nesneleri hiçbir graceful shutdown olmadan atılır - gerçek
process kill'in testteki karşılığı) -> broker `docker unpause` ile devam
eder -> edge YENİDEN başlar (aynı SQLite dosyasını okuyan taze nesneler) ->
bekleyen satır yeniden denenir, bu kez gerçek PUBACK gelir, sent_at dolar
VE bağımsız bir test abonesi mesajı gerçekten alır.

Gerçek docker container pause/unpause gerektirir - testcontainers-python
bağımlılığı eklemek yerine `docker` CLI'ı subprocess ile çağırıyor (tek
seferlik bir entegrasyon testi için yeterli, projeye yeni bir bağımlılık
eklemeden).
"""

import json
import socket
import subprocess
import threading
import time
import uuid

import paho.mqtt.client as mqtt
import pytest

from park_slot.services.outbox import Outbox, OutboxWorker
from park_slot.services.mqtt_publisher import MqttPublisher
from park_slot.settings import MqttConfig

CONTAINER_NAME = f"pslot-oio-test-mosquitto-{uuid.uuid4().hex[:8]}"
BROKER_PORT = 18830
CAMERA_CODE = "CAM-TEST-OIO"


def _free_port_or_skip(port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        try:
            s.connect(("127.0.0.1", port))
        except OSError:
            return  # bağlanamadı - port boş, devam
        pytest.skip(f"port {port} zaten kullanımda, test atlanıyor")


def _wait_connected(client: mqtt.Client, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if client.is_connected():
            return
        time.sleep(0.1)
    raise AssertionError("MQTT client zamanında bağlanamadı")


@pytest.fixture
def mosquitto_container():
    _free_port_or_skip(BROKER_PORT)
    subprocess.run(["docker", "rm", "-f", CONTAINER_NAME], capture_output=True)
    subprocess.run(
        [
            "docker", "run", "-d", "--name", CONTAINER_NAME,
            "-p", f"{BROKER_PORT}:1883",
            "eclipse-mosquitto:2.0",
            "sh", "-c",
            "printf 'listener 1883\\nallow_anonymous true\\n' > /tmp/m.conf "
            "&& exec mosquitto -c /tmp/m.conf",
        ],
        check=True, capture_output=True,
    )
    try:
        # Broker ayağa kalkana kadar kısa bir bağlantı denemesiyle bekle.
        deadline = time.time() + 15
        while time.time() < deadline:
            probe = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            try:
                probe.connect("127.0.0.1", BROKER_PORT, keepalive=5)
                probe.disconnect()
                break
            except OSError:
                time.sleep(0.3)
            finally:
                probe.loop_stop()
        else:
            raise AssertionError("mosquitto container zamanında hazır olmadı")
        yield CONTAINER_NAME
    finally:
        subprocess.run(["docker", "rm", "-f", CONTAINER_NAME], capture_output=True)


def test_edge_process_killed_before_puback_recovers_and_delivers_on_restart(
    mosquitto_container, tmp_path
):
    db_path = str(tmp_path / "outbox.db")
    settings = MqttConfig(
        enabled=True, broker_host="127.0.0.1", broker_port=BROKER_PORT,
        camera_code=CAMERA_CODE, qos=1,
    )

    # Bağımsız bir test abonesi - edge yeniden başladığında gerçekten teslim
    # edilen mesajı yakalamak için, ADR-008'in "backend ne alıyor" tarafını
    # taklit eder. clean_session=False + sabit client_id + on_connect'te
    # resubscribe: broker donmuşken BU abone de kendi keepalive'ini aşıp
    # paho'nun kendi otomatik reconnect'ini (reconnect_on_failure=True
    # varsayılanı) tetiklerse, clean_session=True olsaydı broker aboneliği
    # sessizce düşürürdü (ara sıra - 8 run'da 1 - gözlenen flake, 0 mesaj
    # alınması buydu) - kalıcı oturum + idempotent resubscribe bunu bir
    # reconnect olsa da garantiye alıyor.
    received: list[dict] = []
    subscribed = threading.Event()
    subscriber = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id="oio-test-subscriber", clean_session=False,
    )
    subscriber.on_message = lambda c, u, msg: received.append(json.loads(msg.payload))
    subscriber.on_connect = lambda c, u, flags, rc, props=None: c.subscribe(
        f"selfpark/camera/{CAMERA_CODE}/slotChanged", qos=1
    )
    subscriber.on_subscribe = lambda c, u, mid, rcs, props=None: subscribed.set()
    subscriber.connect("127.0.0.1", BROKER_PORT, keepalive=30)
    subscriber.loop_start()
    assert subscribed.wait(timeout=5.0), "Test abonesi zamanında subscribe edemedi"

    try:
        outbox = Outbox(db_path)
        outbox.record_change(slot_id=1, status="OCCUPIED", confidence=0.9)
        assert outbox.pending_count() == 1

        publisher = MqttPublisher(settings, camera_id="camtest", state_store=None)
        _wait_connected(publisher._client)

        # 1) Broker'ı dondur - PUBACK artık asla gelmeyecek.
        subprocess.run(["docker", "pause", mosquitto_container], check=True, capture_output=True)

        worker = OutboxWorker(outbox, publisher, poll_interval=0.1)
        worker.flush_once()

        # Yerel kuyruğa alınmış olabilir ama broker dondurulduğu için PUBACK
        # gelmedi - satır hâlâ bekliyor (bu testin asıl kanıtlamak istediği şey).
        assert outbox.pending_count() == 1, (
            "Broker donduruldu, PUBACK gelemez - satır sent_at=NULL kalmalı"
        )

        # 2) "Edge öldürülür": gerçek bir SIGKILL anında TÜM fd'leri (soket
        # dahil) kapatır - paho'nun arka plan thread'i kendi keepalive
        # mantığıyla "ölü bağlantıyı" fark edip loop_stop()'u döndürmesini
        # beklemek (broker donmuşken bu paho'nun kendi keepalive-timeout
        # mekanizması yüzünden ~120s sürdüğü ölçüldü - gerçekçi değil VE
        # broker'ı bu kadar uzun donuk tutmak, AYRI test abonesinin de kendi
        # keepalive'ini aşıp sessizce - resubscribe etmeden - yeniden
        # bağlanmasına yol açıp testi kendi başına bozdu) soketi doğrudan
        # kapatmak - gerçek bir kill'in OS seviyesindeki anlığını taklit
        # ediyor - ile atlanır; loop_stop() sonra sadece thread'i (artık
        # hatalı/kapalı soket yüzünden hemen çıkacak olan) join'lemek için.
        sock = publisher._client.socket()
        if sock is not None:
            sock.close()
        publisher._client.loop_stop()
        del worker
        del publisher
        outbox.close()
        del outbox

        # 3) Broker devam eder.
        subprocess.run(["docker", "unpause", mosquitto_container], check=True, capture_output=True)

        # 4) Edge YENİDEN başlar - aynı SQLite dosyasını okuyan taze nesneler.
        outbox2 = Outbox(db_path)
        assert outbox2.pending_count() == 1, "Restart sonrası bekleyen satır hâlâ orada olmalı"

        publisher2 = MqttPublisher(settings, camera_id="camtest", state_store=None)
        _wait_connected(publisher2._client)

        worker2 = OutboxWorker(outbox2, publisher2, poll_interval=0.1)
        deadline = time.time() + 10
        while outbox2.pending_count() > 0 and time.time() < deadline:
            worker2.flush_once()
            time.sleep(0.2)

        assert outbox2.pending_count() == 0, "Broker devam edince satır sonunda gönderilmiş işaretlenmeli"

        deadline = time.time() + 5
        while not received and time.time() < deadline:
            time.sleep(0.1)

        # QoS 1 "en az bir kez" garantisi - 1'den FAZLA kopya da geçerli bir
        # sonuçtur: orijinal PUBLISH paketi öldürme anında zaten çekirdeğin
        # gönderim tamponuna girmiş olabilir (kernel, soketi kapatsak bile bu
        # veriyi broker unpause olduğunda yine de iletir - gerçek bir SIGKILL'de
        # de aynı şey olurdu, bir process'in fd'leri kapanırken kernel'in zaten
        # aldığı veriyi düşürmesi garanti değildir). Asıl kanıtlanmak istenen -
        # mesajın asla TAMAMEN KAYBOLMAMASI - budur, tam olarak bir kez teslim
        # değil.
        assert len(received) >= 1, "Test abonesi yeniden gönderilen mesajı EN AZ bir kez almalı"
        for msg in received:
            assert msg["slotId"] == f"{CAMERA_CODE}-1"
            assert msg["currentStatus"] == "OCCUPIED"
    finally:
        subscriber.loop_stop()
        subscriber.disconnect()
