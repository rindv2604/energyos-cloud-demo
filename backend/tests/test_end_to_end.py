import json
from datetime import timedelta, datetime, timezone

from backend.app.mqtt import BackendIngestor
from backend.app.db import Database
from backend.simulator.device import SimulatedMeter, iso


def test_measurement_mqtt_to_sqlite_and_remote_independent(system, start_time):
    db, broker=system; meter=SimulatedMeter(broker)
    meter.sample(start_time, current_a=1, power_w=220)
    row=db.one('SELECT * FROM measurements')
    assert row['device_id']=='esp32-meter-02' and row['power_w']==220
    # Remote is not part of the broker ingestion path; meter data remains available.
    assert len(broker.published)>=1


def test_60_samples_offline_backfill_in_measurement_time_order_without_duplicates(system, start_time):
    db, broker=system; meter=SimulatedMeter(broker)
    meter.disconnect()
    for i in range(60): meter.sample(start_time+timedelta(seconds=5*i),current_a=1,power_w=230)
    assert db.rows('SELECT * FROM measurements')==[]
    meter.reconnect(); meter.reconnect()
    rows=db.rows('SELECT * FROM measurements WHERE is_backfill=1 ORDER BY sequence_no')
    assert len(rows)==60
    assert rows[0]['measured_at']==iso(start_time)
    assert rows[-1]['measured_at']==iso(start_time+timedelta(seconds=295))
    assert db.one('SELECT COUNT(*) AS n FROM measurements')['n']==60
    assert len(meter.acked_samples)==60


def test_expired_and_duplicate_commands_are_safe(system):
    db, broker=system; meter=SimulatedMeter(broker)
    now=datetime.now(timezone.utc)
    expired={'command_id':'old','action':'SET_RELAY','relay_on':False,'expires_at':iso(now-timedelta(seconds=1))}
    broker.publish('energy/esp32-meter-02/command',json.dumps(expired))
    assert meter.relay_on is True
    assert db.one('SELECT accepted FROM command_acks WHERE command_id="old"')['accepted']==0
    valid={'command_id':'same','action':'SET_RELAY','relay_on':False,'expires_at':iso(now+timedelta(seconds=30))}
    broker.publish('energy/esp32-meter-02/command',json.dumps(valid)); broker.publish('energy/esp32-meter-02/command',json.dumps(valid))
    assert meter.relay_on is False
    assert db.one('SELECT COUNT(*) AS n FROM command_acks')['n']==2


def test_auto_trip_blocks_normal_on_command(system,start_time):
    db, broker=system; meter=SimulatedMeter(broker,sustain_seconds=10)
    for i in range(4): meter.sample(start_time+timedelta(seconds=5*i), current_a=14, power_w=3200)
    assert meter.auto_trip_latched is True and meter.relay_on is False
    now=datetime.now(timezone.utc); on={'command_id':'on-after-trip','action':'ON','expires_at':iso(now+timedelta(seconds=30))}
    broker.publish('energy/esp32-meter-02/command',json.dumps(on))
    assert meter.relay_on is False
    ack=db.one('SELECT reason FROM command_acks WHERE command_id="on-after-trip"')
    assert ack['reason']=='blocked_by_auto_trip_reset_required'


class AlwaysAnomaly:
    def predict(self, sample):
        return -0.42, True


class CaptureDetector:
    def __init__(self):
        self.sample = None

    def predict(self, sample):
        self.sample = dict(sample)
        return None, False


def test_backend_never_scores_measurements(tmp_path, start_time):
    db = Database(str(tmp_path / 'delta.db'))
    detector = CaptureDetector()
    ing = BackendIngestor(db, detector)
    first = {
        'sample_id': 'delta-1', 'device_id': 'esp32-meter-sim-02', 'boot_session': 'b',
        'sequence_no': 1, 'measured_at': iso(start_time), 'received_at': iso(start_time),
        'voltage_v': 230, 'current_a': 1, 'power_w': 245, 'energy_kwh': 0, 'pf': .97,
        'relay_on': True,
    }
    second = dict(first, sample_id='delta-2', sequence_no=2,
                  measured_at=iso(start_time + timedelta(seconds=5)),
                  received_at=iso(start_time + timedelta(seconds=5)), power_w=720)
    ing.measurement(first)
    ing.measurement(second)
    assert detector.sample is None
    assert db.one('SELECT count(*) n FROM measurements WHERE ai_score IS NULL')['n'] == 2


def test_live_and_historical_samples_do_not_generate_ai_alerts(tmp_path,start_time):
    from backend.app.db import Database
    from backend.app.mqtt import BackendIngestor
    from backend.simulator.bus import InMemoryBroker
    db=Database(str(tmp_path/'ai.db')); broker=InMemoryBroker(); ing=BackendIngestor(db,AlwaysAnomaly(),ack_publisher=broker.publish)
    broker.subscribe('energy/+/measurement',ing.handle)
    broker.subscribe('energy/+/alert',ing.handle)
    meter=SimulatedMeter(broker); meter.sample(start_time,current_a=1,power_w=220)
    assert meter.relay_on is True
    meter.disconnect(); meter.sample(start_time+timedelta(seconds=5),current_a=1,power_w=220); meter.reconnect()
    assert not db.rows('SELECT * FROM alerts')
    assert not any(t.endswith('/alert') for t,_ in broker.published)
