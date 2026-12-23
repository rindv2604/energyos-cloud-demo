from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "backend" / "data" / "energy.db"
DEFAULT_OUTPUT = ROOT / "ai" / "datasets" / "real_pzem" / "project_db_measurements.csv"
DEFAULT_METADATA = ROOT / "ai" / "datasets" / "real_pzem" / "project_db_measurements.metadata.json"


def export(db_path: Path = DEFAULT_DB, output_path: Path = DEFAULT_OUTPUT, metadata_path: Path = DEFAULT_METADATA, force: bool = False) -> dict:
    if output_path.exists() and not force:
        return {"status": "exists", "output": str(output_path), "note": "Không ghi đè export PZEM hiện có; dùng --force nếu cần cập nhật."}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
      SELECT sample_id,device_id,boot_session,sequence_no,measured_at,received_at,
             voltage_v,current_a,power_w,energy_kwh,pf,relay_on,is_backfill,ai_score
      FROM measurements ORDER BY COALESCE(measured_at, received_at), id
    """).fetchall()
    conn.close()
    fields = list(rows[0].keys()) + ["power_delta_w"] if rows else ["sample_id", "device_id", "boot_session", "sequence_no", "measured_at", "received_at", "voltage_v", "current_a", "power_w", "energy_kwh", "pf", "relay_on", "is_backfill", "ai_score", "power_delta_w"]
    previous = None
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            item = dict(row)
            power = float(item["power_w"])
            item["power_delta_w"] = 0.0 if previous is None else power - previous
            previous = power
            writer.writerow(item)
    metadata = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_database": str(db_path),
        "output": str(output_path),
        "rows": len(rows),
        "hardware_verified": False,
        "source_classification": "project SQLite export; currently mixed simulator/Wokwi/runtime data, not verified physical PZEM data",
        "training_eligible": False,
        "note": "Chỉ kích hoạt model PZEM sau khi thu dữ liệu phần cứng có nguồn gốc và phiên đo được xác nhận.",
    }
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return metadata


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Export measurements SQLite cho dataset PZEM audit")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--metadata", default=str(DEFAULT_METADATA))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    print(json.dumps(export(Path(args.db), Path(args.out), Path(args.metadata), args.force), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
