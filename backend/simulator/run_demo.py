from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.app.ai import AnomalyDetector
from backend.app.db import Database
from backend.app.mqtt import BackendIngestor
from backend.app.topics import COMMAND
from backend.simulator.bus import InMemoryBroker
from backend.simulator.device import SimulatedMeter, iso


def command(broker, device_id, action, relay_on=None, expires_seconds=60):
    now=datetime.now(timezone.utc); data={"command_id":f"cmd-{action}-{now.timestamp()}","action":action,"expires_at":iso(now+timedelta(seconds=expires_seconds))}
    if relay_on is not None: data["relay_on"]=relay_on
    broker.publish(f"energy/{device_id}/{COMMAND}", json.dumps(data))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap=argparse.ArgumentParser(); ap.add_argument('--db',default=''); args=ap.parse_args()
    with tempfile.TemporaryDirectory() as td:
        db=Database(args.db or str(Path(td)/'demo.db')); broker=InMemoryBroker(); ing=BackendIngestor(db, AnomalyDetector('ai/legacy_models/isolation_forest.joblib'), ack_publisher=broker.publish); broker.subscribe('energy/+/measurement',ing.handle); broker.subscribe('energy/+/state',ing.handle); broker.subscribe('energy/+/alert',ing.handle); broker.subscribe('energy/+/command_ack',ing.handle)
        meter=SimulatedMeter(broker,sustain_seconds=10); t=datetime(2026,1,1,tzinfo=timezone.utc)
        for i in range(5): meter.sample(t+timedelta(seconds=5*i),current_a=1.1,power_w=245,pf=.97)
        for i in range(2): meter.sample(t+timedelta(seconds=25+5*i),current_a=3,power_w=700,pf=.7)
        for i in range(4): meter.sample(t+timedelta(seconds=35+5*i),current_a=14,power_w=3200,pf=.9)
        command(broker,meter.device_id,'ON',True); meter.disconnect()
        for i in range(60): meter.sample(t+timedelta(seconds=60+5*i),current_a=1,power_w=220,pf=.98)
        meter.reconnect(); meter.reconnect()
        print(json.dumps({"measurements":len(db.rows('SELECT * FROM measurements')),"alerts":db.rows('SELECT alert_type,historical,message FROM alerts'),"acks":db.rows('SELECT action,accepted,reason,relay_on FROM command_acks'),"relay_on":meter.relay_on,"backfill":len(db.rows('SELECT * FROM measurements WHERE is_backfill=1'))},ensure_ascii=False,indent=2))


if __name__=='__main__': main()

