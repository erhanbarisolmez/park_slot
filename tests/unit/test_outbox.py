"""Outbox/OutboxWorker birim testleri - gerçek broker/dosya sistemi dışı,
geçici sqlite dosyası (tmp_path) kullanılır (repodaki mevcut tmp_path fixture
deseniyle aynı stil, bkz. test_collector.py)."""

import sqlite3

from park_slot.annotation.schema import SlotState, SlotStatus
from park_slot.services.outbox import Outbox, OutboxWorker


def make_clock(step: float = 1.0):
    """StateStore testlerindeki aynı desen - gerçek time.sleep() yapmadan
    zamanı ilerleten sahte saat."""
    state = {"t": 0.0}

    def clock() -> float:
        state["t"] += step
        return state["t"]

    return clock


class FakePublisher:
    """MqttPublisher'ın yerine geçen, publish_raw/publish_slot_changed
    çağrılarını kaydeden sahte publisher - FakeMqttClient.raise_on_publish'le
    aynı üslup. fail_on_slot_id verilirse, sadece o slot_id'deki çağrı
    başarısız olur (kısmi başarı senaryolarını test etmek için).

    epochs_received: Aşama 7 (PR b) - OutboxWorker'ın her çağrıda geçirdiği
    epoch değerleri, calls/slot_changed_calls'un şeklini (mevcut testler)
    bozmadan ayrıca kaydedilir.

    bypass_dedup_received: ADR-008 düzeltmesi - snapshot_once'ın gerçekten
    bypass_dedup=True geçirdiğini doğrulamak için."""

    def __init__(self, succeed: bool = True, fail_on_slot_id: int | None = None, ack_immediately: bool = True):
        self.succeed = succeed
        self.fail_on_slot_id = fail_on_slot_id
        # OI-O / GAP #15-C7: False verilirse, gerçek client'ta PUBACK hiç
        # gelmemiş (örn. backend/process PUBACK'ten ÖNCE çökmüş) senaryosunu
        # simüle eder - publish_slot_changed yine de True döner (lokal
        # kuyruğa alındı) ama on_ack ÇAĞRILMAZ, satır sent_at IS NULL kalır.
        self.ack_immediately = ack_immediately
        self.calls: list[dict] = []
        self.slot_changed_calls: list[tuple] = []
        self.epochs_received: list = []
        self.bypass_dedup_received: list = []
        # GAP #20/ADR-012 (ön-koşul): confidence'ın publisher'a kadar ulaştığını
        # ayrı takip eder - mevcut calls/slot_changed_calls şekillerini (ve
        # onlara bağlı eski assertion'ları) bozmamak için.
        self.confidences_received: list = []
        self.slot_confidence_received: list = []
        # OI (2026-12-21) - MQTT publish watchdog testleri için.
        self.force_reconnect_calls = 0

    def force_reconnect(self) -> None:
        self.force_reconnect_calls += 1

    def publish_raw(self, slot_statuses: dict, confidences=None, epoch=None, bypass_dedup: bool = False) -> bool:
        self.calls.append(dict(slot_statuses))
        self.confidences_received.append(dict(confidences) if confidences else None)
        self.epochs_received.append(epoch)
        self.bypass_dedup_received.append(bypass_dedup)
        return self.succeed

    def publish_slot_changed(
        self, slot_id: int, prev_status, status: str, version: int, confidence=None, epoch=None, on_ack=None
    ) -> bool:
        self.slot_changed_calls.append((slot_id, prev_status, status, version))
        self.slot_confidence_received.append(confidence)
        self.epochs_received.append(epoch)
        if self.fail_on_slot_id is not None and slot_id == self.fail_on_slot_id:
            return False
        if self.succeed and self.ack_immediately and on_ack is not None:
            # OI-O / GAP #15-C7: gerçek client'ta on_ack broker PUBACK'inde (async)
            # tetiklenir - bu sahte publisher'da senkron/anında tetikleyerek eski
            # test davranışını (kuyruğa alınan=gönderildi) korur.
            on_ack()
        return self.succeed


def test_record_change_writes_slot_state_and_outbox(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))

    outbox.record_change(1, "OCCUPIED", 0.95)

    assert outbox.pending_count() == 1
    snapshot, max_id = outbox.read_pending()
    assert snapshot == {1: "OCCUPIED"}
    assert max_id == 1


def test_oldest_pending_age_seconds_is_none_when_nothing_pending(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))

    assert outbox.oldest_pending_age_seconds() is None


def test_oldest_pending_age_seconds_reflects_elapsed_time(tmp_path):
    clock = make_clock(step=10.0)
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"), clock=clock)

    outbox.record_change(1, "OCCUPIED", 0.95)

    age = outbox.oldest_pending_age_seconds()
    assert age is not None
    assert age > 0


def test_oldest_pending_age_seconds_ignores_already_sent_rows(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))

    outbox.record_change(1, "OCCUPIED", 0.95)
    _, max_id = outbox.read_pending()
    outbox.mark_sent_up_to(max_id)

    assert outbox.oldest_pending_age_seconds() is None


def test_record_change_tracks_prev_status_and_version(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))

    outbox.record_change(1, "EMPTY", 0.9)
    outbox.record_change(1, "OCCUPIED", 0.95)

    row = outbox._conn.execute(
        "SELECT status, prev_status, version FROM outbox ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row == ("OCCUPIED", "EMPTY", 2)


def test_multiple_slots_snapshot(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))

    outbox.record_change(1, "EMPTY", 0.9)
    outbox.record_change(2, "OCCUPIED", 0.9)

    snapshot, _ = outbox.read_pending()
    assert snapshot == {1: "EMPTY", 2: "OCCUPIED"}


class _FlakyConnWrapper:
    """sqlite3.Connection.execute C-level, salt-okunur bir attribute olduğu
    için doğrudan monkeypatch edilemiyor - gerçek connection'ı saran, belirli
    bir SQL'de hata fırlatan ince bir vekil. __enter__/__exit__ gerçek
    connection'a devredilir, böylece `with self._conn:` idiomunun exception'da
    rollback yapan davranışı korunur."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, *args, **kwargs):
        if sql.startswith("INSERT INTO outbox"):
            raise RuntimeError("disk hatası simülasyonu")
        return self._conn.execute(sql, *args, **kwargs)

    def __enter__(self):
        return self._conn.__enter__()

    def __exit__(self, *exc_info):
        return self._conn.__exit__(*exc_info)


def test_record_change_rolls_back_on_failure(tmp_path):
    """outbox tablosuna INSERT sırasında hata olursa, aynı transaction'daki
    slot_state değişikliği de geri alınmalı (roadmap'in atomiklik kriteri)."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "EMPTY", 0.9)  # başlangıç durumu

    real_conn = outbox._conn
    outbox._conn = _FlakyConnWrapper(real_conn)
    try:
        try:
            outbox.record_change(1, "OCCUPIED", 0.95)
            assert False, "exception bekleniyordu"
        except RuntimeError:
            pass
    finally:
        outbox._conn = real_conn

    # slot_state hâlâ eski durumda olmalı (rollback), yeni outbox satırı hiç eklenmemeli.
    row = outbox._conn.execute("SELECT status FROM slot_state WHERE slot_id=1").fetchone()
    assert row == ("EMPTY",)
    assert outbox.pending_count() == 1  # sadece ilk record_change'in satırı


def test_restart_simulation_preserves_unsent_rows(tmp_path):
    db_path = str(tmp_path / "outbox.db")
    first = Outbox(db_path=db_path)
    first.record_change(1, "OCCUPIED", 0.9)
    first.close()

    second = Outbox(db_path=db_path)
    assert second.pending_count() == 1
    snapshot, max_id = second.read_pending()
    assert snapshot == {1: "OCCUPIED"}
    assert max_id == 1


def test_mark_sent_up_to_does_not_drop_new_row_inserted_during_flush(tmp_path):
    """read_pending() ile max_id alındıktan SONRA, mark_sent_up_to'dan ÖNCE
    yeni bir değişiklik gelirse, o yeni satır 'gönderildi' sayılmamalı."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "EMPTY", 0.9)

    _, max_id = outbox.read_pending()

    # Publish ağ çağrısı sürerken araya giren yeni değişiklik:
    outbox.record_change(2, "OCCUPIED", 0.9)

    outbox.mark_sent_up_to(max_id)

    assert outbox.pending_count() == 1
    snapshot, _ = outbox.read_pending()
    assert snapshot[2] == "OCCUPIED"


def test_purge_sent_older_than_removes_only_old_sent_rows(tmp_path):
    clock = make_clock(step=1.0)
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"), clock=clock)

    outbox.record_change(1, "EMPTY", 0.9)
    _, max_id = outbox.read_pending()
    outbox.mark_sent_up_to(max_id)

    # retention_days=0 ile "şu an"dan eski her gönderilmiş satır silinsin.
    outbox.purge_sent_older_than(days=0)

    count = outbox._conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    assert count == 0


def test_on_slot_change_callback_records_and_swallows_errors(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    state = SlotState(id=5, label="S5", status=SlotStatus.OCCUPIED, confidence=0.88)

    outbox.on_slot_change(state)

    snapshot, _ = outbox.read_pending()
    assert snapshot == {5: "OCCUPIED"}


def test_flush_once_sends_each_pending_row_as_delta_and_marks_all_sent(tmp_path):
    """ADR-001: flush_once artık publish_raw (tam snapshot) değil,
    publish_slot_changed'i her bekleyen satır için ayrı ayrı çağırır."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    outbox.record_change(2, "EMPTY", 0.9)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    result = worker.flush_once()

    assert result is True
    assert publisher.calls == []  # publish_raw hiç çağrılmadı
    assert publisher.slot_changed_calls == [
        (1, None, "OCCUPIED", 1),
        (2, None, "EMPTY", 1),
    ]
    assert outbox.pending_count() == 0


def test_flush_once_retries_on_failure(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=False)
    worker = OutboxWorker(outbox, publisher)

    result = worker.flush_once()
    assert result is False
    assert outbox.pending_count() == 1

    publisher.succeed = True
    result = worker.flush_once()
    assert result is True
    assert outbox.pending_count() == 0


def test_flush_once_stops_at_first_failure_preserving_order(tmp_path):
    """İlk başarısız satırda durulmalı - sıra garantisi için, daha sonraki
    satırlar denenmemeli; başarıyla gönderilenler yine de 'gönderildi'
    işaretlenmeli."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    outbox.record_change(2, "EMPTY", 0.9)
    outbox.record_change(3, "UNKNOWN", 0.9)
    publisher = FakePublisher(succeed=True, fail_on_slot_id=2)
    worker = OutboxWorker(outbox, publisher)

    result = worker.flush_once()

    assert result is False
    # slot 1 gönderildi ve işaretlendi, slot 2'de durdu, slot 3 hiç denenmedi.
    assert [c[0] for c in publisher.slot_changed_calls] == [1, 2]
    assert outbox.pending_count() == 2  # slot 2 ve slot 3 hâlâ bekliyor


def test_flush_once_does_not_mark_sent_when_puback_never_arrives(tmp_path):
    """OI-O / GAP #15-C7: edge process PUBACK gelmeden önce çökerse (burada
    publisher kuyruğa alır ama on_ack hiç tetiklenmez), satır sent_at IS NULL
    kalmalı - bir sonraki flush_once (restart sonrası ilk tick) aynı satırı
    YENİDEN göndermeyi denemeli, sessizce kaybolmamalı."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True, ack_immediately=False)
    worker = OutboxWorker(outbox, publisher)

    result = worker.flush_once()
    assert result is True
    assert outbox.pending_count() == 1  # PUBACK gelmedi, hâlâ bekliyor

    result = worker.flush_once()
    assert result is True
    assert outbox.pending_count() == 1
    assert publisher.slot_changed_calls == [(1, None, "OCCUPIED", 1), (1, None, "OCCUPIED", 1)]


def test_flush_once_marks_sent_only_after_on_ack_fires(tmp_path):
    """on_ack callback'i manuel tetiklenince (gerçek PUBACK'i simüle eder)
    satır gerçekten 'gönderildi' işaretlenir."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    captured_on_ack = []

    class CapturingPublisher:
        def publish_slot_changed(self, slot_id, prev_status, status, version, confidence=None, epoch=None,
                                  on_ack=None):
            captured_on_ack.append(on_ack)
            return True

    worker = OutboxWorker(outbox, CapturingPublisher())

    result = worker.flush_once()
    assert result is True
    assert outbox.pending_count() == 1

    captured_on_ack[0]()
    assert outbox.pending_count() == 0


def test_flush_once_is_noop_when_nothing_pending(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    assert worker.flush_once() is True
    assert publisher.calls == []
    assert publisher.slot_changed_calls == []


def test_snapshot_once_sends_full_slot_state_via_publish_raw(tmp_path):
    """ADR-008 periyodik reconciliation: outbox'ta bekleyen satır olmasa
    bile (delta kuyruğu boş), snapshot_once tam slot_state'i publish_raw
    üzerinden gönderir."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "EMPTY", 0.9)
    outbox.record_change(2, "OCCUPIED", 0.9)
    _, max_id = outbox.read_pending()
    outbox.mark_sent_up_to(max_id)  # delta kuyruğu boşaltıldı

    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    assert worker.snapshot_once() is True
    assert publisher.calls == [{1: "EMPTY", 2: "OCCUPIED"}]


def test_snapshot_once_is_noop_when_no_slot_state_yet(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    assert worker.snapshot_once() is True
    assert publisher.calls == []


def test_snapshot_once_propagates_publish_failure(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "EMPTY", 0.9)
    publisher = FakePublisher(succeed=False)
    worker = OutboxWorker(outbox, publisher)

    assert worker.snapshot_once() is False


def test_read_full_state_returns_all_slot_state_rows(tmp_path):
    """read_full_state - outbox'ta bekleyen olup olmadığından bağımsız, TAM
    slot_state görüntüsü (restart/ilk bağlantı snapshot'ı için, ADR-001)."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "EMPTY", 0.9)
    outbox.record_change(2, "OCCUPIED", 0.9)
    _, max_id = outbox.read_pending()
    outbox.mark_sent_up_to(max_id)  # hepsi gönderildi işaretlendi

    # pending_count 0 olsa da slot_state hâlâ dolu olmalı.
    assert outbox.pending_count() == 0
    assert outbox.read_full_state() == ({1: "EMPTY", 2: "OCCUPIED"}, {1: 0.9, 2: 0.9})


def test_load_or_generate_epoch_never_goes_backwards_across_restarts(tmp_path):
    """Aşama 7 (PR b, GAP #12): ardışık 'restart' simülasyonlarında (yeni
    Outbox instance, aynı db dosyası) epoch asla eşit/geriye gitmemeli -
    sistem saati geri alınmış bir restart'ta bile."""
    db_path = str(tmp_path / "outbox.db")
    clock = make_clock(step=1000.0)  # büyük adım, "zaman ilerliyor" senaryosu

    first = Outbox(db_path=db_path, clock=clock)
    first_epoch = first.epoch
    first.close()

    # Saat geri alınmış bir restart simülasyonu: clock() hep AYNI (düşük)
    # değeri döndürüyor - yeni epoch yine de en az last_epoch+1 olmalı.
    stuck_clock = make_clock(step=0.0)
    second = Outbox(db_path=db_path, clock=stuck_clock)

    assert second.epoch > first_epoch


def test_load_or_generate_epoch_persists_across_restarts(tmp_path):
    db_path = str(tmp_path / "outbox.db")
    first = Outbox(db_path=db_path)
    first_epoch = first.epoch
    first.close()

    second = Outbox(db_path=db_path)

    # Normal (ileri giden) saatte bile - en azından bir fazlası garantisi.
    assert second.epoch >= first_epoch + 1


def test_record_change_seq_survives_purge(tmp_path):
    """Aşama 7 (PR b, GAP #12): slot_state.seq, purge_sent_older_than'den
    (sadece outbox'a dokunur) bağımsız kalmalı - eski davranışta (outbox
    geçmişinden MAX(version)+1) purge sonrası sessizce 1'e sıfırlanırdı."""
    # make_clock(step=1.0): mevcut test_purge_sent_older_than_removes_only_old_sent_rows
    # ile aynı desen - created_at < cutoff'un gerçek saat hassasiyetine
    # (aynı saniyeye denk gelme riski) bağlı kalmadan deterministik olmasını sağlar.
    clock = make_clock(step=1.0)
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"), clock=clock)
    outbox.record_change(1, "EMPTY", 0.9)
    outbox.record_change(1, "OCCUPIED", 0.95)
    _, max_id = outbox.read_pending()
    outbox.mark_sent_up_to(max_id)

    outbox.purge_sent_older_than(days=0)
    assert outbox._conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0

    outbox.record_change(1, "EMPTY", 0.9)

    row = outbox._conn.execute(
        "SELECT status, prev_status, version FROM outbox ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row == ("EMPTY", "OCCUPIED", 3)  # 1'e sıfırlanmadı, 2'den devam etti


def test_migration_backfills_seq_from_legacy_outbox_version(tmp_path):
    """code-review bulgusu: bu PR'dan ÖNCE oluşturulmuş (seq kolonu olmayan)
    bir slot_state dosyası açıldığında, ALTER TABLE ... DEFAULT 0 seq'i
    sıfırlamamalı - eski outbox geçmişindeki MAX(version)'dan backfill
    edilmeli, aksi halde migration sınırında GAP #12'nin bir başka şekli
    (version/seq geriye gitmesi) oluşurdu."""
    db_path = str(tmp_path / "legacy.db")

    # PR (b)'den ÖNCEki şemayı elle simüle et: slot_state'te seq kolonu yok,
    # outbox'ta slot 1 zaten version=5'e kadar ilerlemiş.
    legacy_conn = sqlite3.connect(db_path)
    legacy_conn.executescript(
        """
        CREATE TABLE slot_state (
            slot_id    INTEGER PRIMARY KEY,
            status     TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE outbox (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            slot_id       INTEGER NOT NULL,
            status        TEXT NOT NULL,
            prev_status   TEXT,
            version       INTEGER NOT NULL,
            created_at    INTEGER NOT NULL,
            sent_at       INTEGER,
            attempt_count INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    legacy_conn.execute(
        "INSERT INTO slot_state (slot_id, status, confidence, updated_at) VALUES (1, 'OCCUPIED', 0.9, 100)"
    )
    for v in range(1, 6):  # version 1..5 geçmişi
        legacy_conn.execute(
            "INSERT INTO outbox (slot_id, status, prev_status, version, created_at, sent_at, attempt_count) "
            "VALUES (1, 'OCCUPIED', NULL, ?, 100, 100, 0)",
            (v,),
        )
    legacy_conn.commit()
    legacy_conn.close()

    # Yeni kod bu dosyayı açınca migration (ALTER TABLE + backfill) çalışmalı.
    outbox = Outbox(db_path=db_path)

    row = outbox._conn.execute("SELECT seq FROM slot_state WHERE slot_id = 1").fetchone()
    assert row == (5,)  # 0'a sıfırlanmadı, eski geçmişten backfill edildi

    # Migration sonrası ilk record_change, 5'ten devam etmeli (6), 1'den değil.
    outbox.record_change(1, "EMPTY", 0.95)
    new_row = outbox._conn.execute(
        "SELECT version FROM outbox WHERE slot_id = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert new_row == (6,)


def test_flush_once_passes_outbox_epoch_to_publisher(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    worker.flush_once()

    assert publisher.epochs_received == [outbox.epoch]


def test_snapshot_once_passes_outbox_epoch_to_publisher(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    worker.snapshot_once()

    assert publisher.epochs_received == [outbox.epoch]


def test_snapshot_once_always_passes_bypass_dedup_true(tmp_path):
    """ADR-008 düzeltmesi: periyodik snapshot (sabit 5dk timer, storm riski
    yok) publish_raw'ın dedup'ını atlamalı - aksi halde durağan bir sahnede
    reconciliation amacı boşa çıkar (canlı gözlemde bulundu: CAM-002/CAM-003
    164+ dakika hiç gerçek publish yapmamıştı)."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    worker.snapshot_once()
    worker.snapshot_once()  # aynı durum, art arda ikinci çağrı

    assert publisher.bypass_dedup_received == [True, True]


def test_flush_once_is_noop_when_publishing_paused(tmp_path):
    """Aşama 7 (PR b): NTP drift tespit edilince (_publishing_paused=True)
    flush_once MQTT publish denemez (True döner, outbox hiç dokunulmaz) -
    ama outbox'a yazım (record_change) hiç etkilenmez."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)
    worker._publishing_paused = True

    assert worker.flush_once() is True
    assert publisher.slot_changed_calls == []
    assert outbox.pending_count() == 1  # hiç gönderilmedi, hâlâ bekliyor


def test_snapshot_once_is_noop_when_publishing_paused(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)
    worker._publishing_paused = True

    assert worker.snapshot_once() is True
    assert publisher.calls == []


def test_outbox_worker_runs_ntp_check_and_pauses_publishing_on_drift(tmp_path):
    """Aşama 7 (PR b): _run, tick=0'da (başlangıçta) ntp_check_fn'i çağırır;
    drift tespit edilirse _publishing_paused True'ya döner."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(
        outbox, publisher, poll_interval=0.01, ntp_check_fn=lambda server, threshold: False
    )

    worker.start()
    try:
        import time as _time
        for _ in range(50):
            if worker._publishing_paused:
                break
            _time.sleep(0.01)
        assert worker._publishing_paused is True
    finally:
        worker.stop(timeout=1.0)


def test_outbox_worker_ntp_check_exception_pauses_publishing(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    publisher = FakePublisher(succeed=True)

    def raising_check(server, threshold):
        raise RuntimeError("NTP sunucusuna erişilemedi")

    worker = OutboxWorker(outbox, publisher, poll_interval=0.01, ntp_check_fn=raising_check)

    worker.start()
    try:
        import time as _time
        for _ in range(50):
            if worker._publishing_paused:
                break
            _time.sleep(0.01)
        assert worker._publishing_paused is True
    finally:
        worker.stop(timeout=1.0)


def test_mqtt_watchdog_force_reconnects_when_oldest_pending_exceeds_threshold(tmp_path):
    """OI (2026-12-21) - CAM-002'nin 'connected-but-silent' bug'ı: publisher
    satırları kuyruğa almayı kabul ediyor (ack_immediately=False -> gerçek
    client'ta PUBACK hiç gelmemiş senaryosu) ama hiçbiri gönderilmiş
    sayılmıyor - en eski kayıt eşiği aştığında watchdog force_reconnect
    çağırmalı, is_connected()'a hiç bakmadan."""
    clock = make_clock(step=200.0)
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"), clock=clock)
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True, ack_immediately=False)
    worker = OutboxWorker(outbox, publisher, mqtt_stall_watchdog_seconds=120.0)

    worker._check_mqtt_stall_watchdog(now=1000.0)

    assert publisher.force_reconnect_calls == 1


def test_mqtt_watchdog_does_not_trigger_below_threshold(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True, ack_immediately=False)
    worker = OutboxWorker(outbox, publisher, mqtt_stall_watchdog_seconds=120.0)

    worker._check_mqtt_stall_watchdog(now=0.0)

    assert publisher.force_reconnect_calls == 0


def test_mqtt_watchdog_does_not_trigger_when_nothing_pending(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    publisher = FakePublisher(succeed=True, ack_immediately=False)
    worker = OutboxWorker(outbox, publisher, mqtt_stall_watchdog_seconds=120.0)

    worker._check_mqtt_stall_watchdog(now=0.0)

    assert publisher.force_reconnect_calls == 0


def test_mqtt_watchdog_does_not_trigger_when_outbox_draining_normally(tmp_path):
    """Sağlıklı bağlantıda (ack_immediately=True) satırlar hemen 'gönderildi'
    işaretlenir, oldest_pending_age_seconds None döner - watchdog hiç
    tetiklenmemeli."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True, ack_immediately=True)
    worker = OutboxWorker(outbox, publisher)
    worker.flush_once()
    assert outbox.pending_count() == 0

    worker._check_mqtt_stall_watchdog(now=10_000.0)

    assert publisher.force_reconnect_calls == 0


def test_mqtt_watchdog_throttles_repeated_triggers(tmp_path):
    """Bağlantı gerçekten toparlanana kadar her tick'te tekrar tekrar
    reconnect() çağrılmamalı - en az eşik kadar beklenmeli."""
    clock = make_clock(step=200.0)
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"), clock=clock)
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True, ack_immediately=False)
    worker = OutboxWorker(outbox, publisher, mqtt_stall_watchdog_seconds=120.0)

    worker._check_mqtt_stall_watchdog(now=1000.0)
    worker._check_mqtt_stall_watchdog(now=1010.0)
    assert publisher.force_reconnect_calls == 1

    worker._check_mqtt_stall_watchdog(now=1000.0 + 120.0 + 1)
    assert publisher.force_reconnect_calls == 2


def test_outbox_worker_run_loop_triggers_mqtt_watchdog(tmp_path):
    """Gerçek _run() döngüsü (thread), watchdog kontrolünü de çalıştırıyor mu -
    diğer _run testleriyle aynı stil (gerçek thread + küçük poll_interval)."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.9)
    publisher = FakePublisher(succeed=True, ack_immediately=False)
    worker = OutboxWorker(
        outbox, publisher, poll_interval=0.01, mqtt_stall_watchdog_seconds=0.01
    )

    worker.start()
    try:
        import time as _time
        for _ in range(50):
            if publisher.force_reconnect_calls > 0:
                break
            _time.sleep(0.01)
        assert publisher.force_reconnect_calls > 0
    finally:
        worker.stop(timeout=1.0)


def test_read_pending_changes_returns_rows_in_id_order(tmp_path):
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "EMPTY", 0.9)
    outbox.record_change(2, "OCCUPIED", 0.9)
    outbox.record_change(1, "OCCUPIED", 0.95)  # slot 1 version 2

    rows = outbox.read_pending_changes()

    assert [
        (slot_id, status, version) for _id, slot_id, status, _prev, version, _confidence in rows
    ] == [
        (1, "EMPTY", 1),
        (2, "OCCUPIED", 1),
        (1, "OCCUPIED", 2),
    ]


def test_migration_adds_confidence_column_to_legacy_outbox_table(tmp_path):
    """GAP #20/ADR-012 (ön-koşul): outbox tablosu önceden confidence
    taşımıyordu - eski bir DB dosyası açıldığında idempotent ALTER TABLE ile
    kolon eklenmeli, mevcut satırlar/record_change hiç bozulmamalı."""
    db_path = str(tmp_path / "legacy_no_confidence.db")

    legacy_conn = sqlite3.connect(db_path)
    legacy_conn.executescript(
        """
        CREATE TABLE slot_state (
            slot_id    INTEGER PRIMARY KEY,
            status     TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0,
            seq        INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE outbox (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            slot_id       INTEGER NOT NULL,
            status        TEXT NOT NULL,
            prev_status   TEXT,
            version       INTEGER NOT NULL,
            created_at    INTEGER NOT NULL,
            sent_at       INTEGER,
            attempt_count INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    legacy_conn.commit()
    legacy_conn.close()

    outbox = Outbox(db_path=db_path)

    columns = {row[1] for row in outbox._conn.execute("PRAGMA table_info(outbox)")}
    assert "confidence" in columns

    outbox.record_change(1, "OCCUPIED", 0.77)
    rows = outbox.read_pending_changes()
    assert rows[0][5] == 0.77  # (id, slot_id, status, prev_status, version, confidence)


def test_flush_once_passes_confidence_to_publisher(tmp_path):
    """GAP #20/ADR-012 (ön-koşul): record_change'e verilen confidence,
    flush_once üzerinden publish_slot_changed'e kadar ulaşmalı."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "OCCUPIED", 0.92)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    worker.flush_once()

    assert publisher.slot_confidence_received == [0.92]


def test_snapshot_once_passes_confidences_to_publisher(tmp_path):
    """GAP #20/ADR-012 (ön-koşul): read_full_state'in confidence map'i,
    snapshot_once üzerinden publish_raw'a kadar ulaşmalı."""
    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    outbox.record_change(1, "EMPTY", 0.81)
    outbox.record_change(2, "OCCUPIED", 0.95)
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher)

    worker.snapshot_once()

    assert publisher.confidences_received == [{1: 0.81, 2: 0.95}]


def test_record_change_wakes_worker_immediately_without_waiting_poll_interval(tmp_path):
    """OI-Q: record_change() artık outbox.change_event'i set ediyor; worker
    uzun bir poll_interval (5s) içinde beklerken bile değişiklik GERÇEK
    zamanda (poll_interval'i beklemeden) flush edilmeli. poll_interval'i
    kasıtlı büyük tutup (gerçek thread, gerçek zaman) kısa bir sürede
    (<1s) publish edildiğini doğrulamak, event-tabanlı uyanmanın (polling'e
    değil) gerçekten çalıştığını kanıtlar."""
    import time as _time

    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    publisher = FakePublisher(succeed=True)
    # code-review bulgusu: ntp_check_fn verilmezse _run() tick 0'da gerçek
    # ntplib/pool.ntp.org çağrısı yapar - CI/offline ortamda sessizce
    # saniyelerce bloke olup testi flaky yapar (diğer start() testleri de
    # bu yüzden sahte bir fonksiyon geçiriyor, bkz. satır ~578/601).
    worker = OutboxWorker(outbox, publisher, poll_interval=5.0, ntp_check_fn=lambda *_: True)

    worker.start()
    try:
        outbox.record_change(1, "OCCUPIED", 0.9)
        start = _time.monotonic()
        for _ in range(100):
            if publisher.slot_changed_calls:
                break
            _time.sleep(0.01)
        elapsed = _time.monotonic() - start
        assert publisher.slot_changed_calls == [(1, None, "OCCUPIED", 1)]
        assert elapsed < 1.0
    finally:
        worker.stop(timeout=1.0)


def test_worker_stop_does_not_wait_for_poll_interval(tmp_path):
    """OI-Q: stop() hem _stop_event'i hem outbox.change_event'i set ediyor -
    büyük bir poll_interval (5s) ayarlanmış olsa da stop() çağrısı kısa
    sürede (<1s) dönmeli, worker thread'i poll_interval kadar bloke etmemeli."""
    import time as _time

    outbox = Outbox(db_path=str(tmp_path / "outbox.db"))
    publisher = FakePublisher(succeed=True)
    worker = OutboxWorker(outbox, publisher, poll_interval=5.0, ntp_check_fn=lambda *_: True)

    worker.start()
    _time.sleep(0.05)
    start = _time.monotonic()
    worker.stop(timeout=1.0)
    elapsed = _time.monotonic() - start

    assert elapsed < 1.0
