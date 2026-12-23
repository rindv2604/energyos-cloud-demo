from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.app.db import Database
from backend.app.mqtt import BackendIngestor
from backend.simulator.bus import InMemoryBroker


@pytest.fixture
def system(tmp_path: Path):
    db=Database(str(tmp_path/'energy.db')); broker=InMemoryBroker(); ing=BackendIngestor(db, ack_publisher=broker.publish)
    for kind in ('measurement','state','alert','command_ack'):
        broker.subscribe(f'energy/+/{kind}',ing.handle)
    return db, broker


@pytest.fixture
def start_time():
    return datetime(2026,1,1,tzinfo=timezone.utc)

