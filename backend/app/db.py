from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class Database:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS measurements (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              sample_id TEXT NOT NULL UNIQUE,
              device_id TEXT NOT NULL,
              boot_session TEXT NOT NULL,
              sequence_no INTEGER NOT NULL,
              measured_at TEXT,
              timestamp_known INTEGER NOT NULL DEFAULT 0,
              received_at TEXT NOT NULL,
              voltage_v REAL NOT NULL,
              current_a REAL NOT NULL,
              power_w REAL NOT NULL,
              energy_kwh REAL NOT NULL,
              pf REAL NOT NULL,
              relay_on INTEGER NOT NULL,
              is_backfill INTEGER NOT NULL DEFAULT 0,
              ai_score REAL,
              UNIQUE(device_id, boot_session, sequence_no)
            );
            CREATE INDEX IF NOT EXISTS idx_measurements_device_time ON measurements(device_id, measured_at, received_at);
            CREATE TABLE IF NOT EXISTS devices (
              device_id TEXT PRIMARY KEY,
              last_received_at TEXT,
              last_measured_at TEXT,
              last_state_json TEXT NOT NULL DEFAULT '{}',
              online INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS alerts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              alert_id TEXT NOT NULL UNIQUE,
              device_id TEXT NOT NULL,
              alert_type TEXT NOT NULL,
              severity TEXT NOT NULL,
              message TEXT NOT NULL,
              created_at TEXT NOT NULL,
              measured_at TEXT,
              historical INTEGER NOT NULL DEFAULT 0,
              details_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_alerts_device_time ON alerts(device_id, created_at);
            CREATE TABLE IF NOT EXISTS alert_reads (
              alert_id TEXT PRIMARY KEY,
              read_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS command_acks (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              command_id TEXT NOT NULL UNIQUE,
              device_id TEXT NOT NULL,
              action TEXT NOT NULL,
              accepted INTEGER NOT NULL,
              reason TEXT NOT NULL,
              executed_at TEXT NOT NULL,
              relay_on INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schedules (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              device_id TEXT NOT NULL,
              action TEXT NOT NULL DEFAULT 'OFF',
              run_at TEXT NOT NULL,
              created_at TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'pending',
              command_id TEXT,
              executed_at TEXT,
              error TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_schedules_due ON schedules(status, run_at);
            CREATE TABLE IF NOT EXISTS recurring_rules (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              device_id TEXT NOT NULL,
              name TEXT NOT NULL,
              action TEXT NOT NULL CHECK(action IN ('ON','OFF')),
              local_time TEXT NOT NULL,
              weekdays TEXT NOT NULL,
              timezone TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
              enabled INTEGER NOT NULL DEFAULT 1,
              next_run_at TEXT NOT NULL,
              last_run_at TEXT,
              last_command_id TEXT,
              last_status TEXT,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_recurring_due ON recurring_rules(enabled,next_run_at);
            """)

            columns = {row[1] for row in c.execute("PRAGMA table_info(measurements)")}
            for name, kind in (("fan_session","TEXT"), ("fan_speed","INTEGER")):
                if name not in columns:
                    c.execute(f"ALTER TABLE measurements ADD COLUMN {name} {kind}")
            c.execute("CREATE INDEX IF NOT EXISTS idx_fan_session ON measurements(fan_session)")

    def insert_measurement(self, m: dict[str, Any], ai_score: float | None = None) -> bool:
        with self.connect() as c:
            cur = c.execute("""
              INSERT OR IGNORE INTO measurements
              (sample_id, device_id, boot_session, sequence_no, measured_at, timestamp_known,
               received_at, voltage_v, current_a, power_w, energy_kwh, pf, relay_on, is_backfill, ai_score)
              VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (m["sample_id"], m["device_id"], m["boot_session"], m["sequence_no"],
                   m.get("measured_at"), int(m.get("timestamp_known", False)), m["received_at"],
                   m["voltage_v"], m["current_a"], m["power_w"], m["energy_kwh"], m["pf"],
                   int(m.get("relay_on", False)), int(m.get("is_backfill", False)), ai_score))
            c.execute("""
              INSERT INTO devices(device_id, last_received_at, last_measured_at, online)
              VALUES (?, ?, ?, 1)
              ON CONFLICT(device_id) DO UPDATE SET
                last_received_at=excluded.last_received_at,
                last_measured_at=CASE WHEN excluded.last_measured_at IS NOT NULL THEN excluded.last_measured_at ELSE devices.last_measured_at END,
                online=1
            """, (m["device_id"], m["received_at"], m.get("measured_at")))
            if cur.rowcount and m.get("fan_session"):
                c.execute("UPDATE measurements SET fan_session=?, fan_speed=? WHERE sample_id=?",
                          (m["fan_session"],m["fan_speed"],m["sample_id"]))
            return cur.rowcount == 1

    def update_device_state(self, device_id: str, state: dict[str, Any], received_at: str) -> None:
        with self.connect() as c:
            c.execute("""
              INSERT INTO devices(device_id,last_received_at,last_state_json,online)
              VALUES(?,?,?,1)
              ON CONFLICT(device_id) DO UPDATE SET last_received_at=excluded.last_received_at,
              last_state_json=excluded.last_state_json, online=1
            """, (device_id, received_at, json.dumps(state, ensure_ascii=False)))

    def add_alert(self, a: dict[str, Any]) -> bool:
        with self.connect() as c:
            cur = c.execute("""
              INSERT OR IGNORE INTO alerts(alert_id,device_id,alert_type,severity,message,created_at,measured_at,historical,details_json)
              VALUES(?,?,?,?,?,?,?,?,?)
            """, (a["alert_id"], a["device_id"], a["alert_type"], a.get("severity", "warning"),
                   a["message"], a["created_at"], a.get("measured_at"), int(a.get("historical", False)),
                   json.dumps(a.get("details", {}), ensure_ascii=False)))
            return cur.rowcount == 1

    def alerts_page(self, limit: int = 20, before_id: int | None = None) -> dict[str, Any]:
        params: list[Any] = []
        where = ""
        if before_id is not None:
            where = "WHERE a.id < ?"
            params.append(before_id)
        params.append(limit)
        rows = self.rows(f"""
          SELECT a.*, CASE WHEN r.alert_id IS NULL THEN 0 ELSE 1 END AS read
          FROM alerts a LEFT JOIN alert_reads r ON r.alert_id=a.alert_id
          {where} ORDER BY a.id DESC LIMIT ?
        """, tuple(params))
        for row in rows:
            row["read"] = bool(row["read"])
        next_before_id = rows[-1]["id"] if rows and len(rows) == limit else None
        has_more = bool(next_before_id and self.one("SELECT id FROM alerts WHERE id < ? ORDER BY id DESC LIMIT 1", (next_before_id,)))
        unread_count = self.one("""
          SELECT COUNT(*) AS n FROM alerts a
          WHERE NOT EXISTS (SELECT 1 FROM alert_reads r WHERE r.alert_id=a.alert_id)
        """)["n"]
        return {"items": rows, "has_more": has_more, "next_before_id": next_before_id, "unread_count": unread_count}

    def mark_alert_read(self, alert_id: str, read_at: str) -> dict[str, Any]:
        with self.connect() as c:
            exists = c.execute("SELECT 1 FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()
            if not exists:
                unread = c.execute("""
                  SELECT COUNT(*) FROM alerts a
                  WHERE NOT EXISTS (SELECT 1 FROM alert_reads r WHERE r.alert_id=a.alert_id)
                """).fetchone()[0]
                return {"found": False, "changed": False, "unread_count": unread}
            cur = c.execute("INSERT OR IGNORE INTO alert_reads(alert_id,read_at) VALUES(?,?)", (alert_id, read_at))
            unread = c.execute("""
              SELECT COUNT(*) FROM alerts a
              WHERE NOT EXISTS (SELECT 1 FROM alert_reads r WHERE r.alert_id=a.alert_id)
            """).fetchone()[0]
            return {"found": True, "changed": cur.rowcount == 1, "unread_count": unread}

    def unread_alert_count(self) -> int:
        row = self.one("""
          SELECT COUNT(*) AS n FROM alerts a
          WHERE NOT EXISTS (SELECT 1 FROM alert_reads r WHERE r.alert_id=a.alert_id)
        """)
        return int(row["n"] if row else 0)

    def mark_all_alerts_read(self, read_at: str) -> dict[str, int]:
        with self.connect() as c:
            cur = c.execute("""
              INSERT OR IGNORE INTO alert_reads(alert_id, read_at)
              SELECT alert_id, ? FROM alerts
            """, (read_at,))
            unread = c.execute("""
              SELECT COUNT(*) FROM alerts a
              WHERE NOT EXISTS (SELECT 1 FROM alert_reads r WHERE r.alert_id=a.alert_id)
            """).fetchone()[0]
            return {"changed": max(0, cur.rowcount), "unread_count": unread}

    def clear_alerts(self) -> dict[str, int]:
        with self.connect() as c:
            alerts = c.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
            reads = c.execute("SELECT COUNT(*) FROM alert_reads").fetchone()[0]
            c.execute("DELETE FROM alert_reads")
            c.execute("DELETE FROM alerts")
            return {"alerts": alerts, "read_markers": reads}

    def add_command_ack(self, a: dict[str, Any]) -> bool:
        with self.connect() as c:
            cur = c.execute("""
              INSERT OR IGNORE INTO command_acks(command_id,device_id,action,accepted,reason,executed_at,relay_on)
              VALUES(?,?,?,?,?,?,?)
            """, (a["command_id"], a["device_id"], a["action"], int(a["accepted"]), a["reason"],
                   a["executed_at"], int(a.get("relay_on", False))))
            c.execute("""
              UPDATE schedules SET status=?, executed_at=?, error=?
              WHERE command_id=? AND status='sent_waiting_ack'
            """, ("completed" if a["accepted"] else "rejected", a["executed_at"],
                   None if a["accepted"] else a["reason"], a["command_id"]))
            c.execute("UPDATE recurring_rules SET last_status=? WHERE last_command_id=?",
                      ("completed" if a["accepted"] else "rejected: " + a["reason"], a["command_id"]))
            return cur.rowcount == 1

    def create_schedule(self, device_id: str, run_at: str, created_at: str, action: str = "OFF") -> dict[str, Any]:
        with self.connect() as c:
            cur = c.execute("""
              INSERT INTO schedules(device_id,action,run_at,created_at,status)
              VALUES(?,?,?,?, 'pending')
            """, (device_id, action, run_at, created_at))
            row = c.execute("SELECT * FROM schedules WHERE id=?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def list_schedules(self, device_id: str = "") -> list[dict[str, Any]]:
        if device_id:
            return self.rows("SELECT * FROM schedules WHERE device_id=? ORDER BY run_at ASC", (device_id,))
        return self.rows("SELECT * FROM schedules ORDER BY run_at ASC")

    def due_schedules(self, now: str) -> list[dict[str, Any]]:
        return self.rows("SELECT * FROM schedules WHERE status='pending' AND run_at<=? ORDER BY run_at ASC", (now,))

    def mark_schedule_sent(self, schedule_id: int, command_id: str) -> bool:
        with self.connect() as c:
            cur = c.execute(
                "UPDATE schedules SET status='sent_waiting_ack', command_id=? WHERE id=? AND status='pending'",
                (command_id, schedule_id),
            )
            return cur.rowcount == 1

    def claim_schedule_for_send(self, schedule_id: int, command_id: str) -> bool:
        """Atomically transition a due pending schedule to sent_waiting_ack before MQTT publish."""
        return self.mark_schedule_sent(schedule_id, command_id)

    def mark_schedule_failed(self, schedule_id: int, command_id: str, error: str) -> bool:
        with self.connect() as c:
            cur = c.execute(
                "UPDATE schedules SET status='failed', error=? WHERE id=? AND command_id=? AND status='sent_waiting_ack'",
                (error, schedule_id, command_id),
            )
            return cur.rowcount == 1

    def cancel_schedule(self, schedule_id: int) -> bool:
        with self.connect() as c:
            cur = c.execute("UPDATE schedules SET status='cancelled' WHERE id=? AND status='pending'", (schedule_id,))
            return cur.rowcount == 1

    def delete_schedule_record(self, schedule_id: int) -> tuple[bool, str | None]:
        """Remove a finished/cancelled schedule row from the list without touching command_acks."""
        with self.connect() as c:
            row = c.execute("SELECT status FROM schedules WHERE id=?", (schedule_id,)).fetchone()
            if not row:
                return False, "not_found"
            status = str(row["status"] or "")
            if status == "pending":
                return False, "pending"
            if status == "sent_waiting_ack":
                return False, "in_flight"
            cur = c.execute(
                "DELETE FROM schedules WHERE id=? AND status IN ('completed','rejected','cancelled','failed')",
                (schedule_id,),
            )
            return (cur.rowcount == 1), (None if cur.rowcount == 1 else "in_flight")

    def list_recurring_rules(self, device_id: str = "") -> list[dict[str, Any]]:
        return self.rows("SELECT * FROM recurring_rules WHERE device_id=? ORDER BY id DESC", (device_id,)) if device_id else self.rows("SELECT * FROM recurring_rules ORDER BY id DESC")

    def create_recurring_rule(self, device_id: str, name: str, action: str, local_time: str, weekdays: str, next_run_at: str, created_at: str) -> dict[str, Any]:
        with self.connect() as c:
            cur = c.execute("INSERT INTO recurring_rules(device_id,name,action,local_time,weekdays,next_run_at,created_at) VALUES(?,?,?,?,?,?,?)",
                            (device_id, name, action, local_time, weekdays, next_run_at, created_at))
            return dict(c.execute("SELECT * FROM recurring_rules WHERE id=?", (cur.lastrowid,)).fetchone())

    def due_recurring_rules(self, now: str) -> list[dict[str, Any]]:
        return self.rows("SELECT * FROM recurring_rules WHERE enabled=1 AND next_run_at<=? ORDER BY next_run_at", (now,))

    def advance_recurring_rule(self, rule_id: int, old_run_at: str, next_run_at: str, command_id: str) -> bool:
        with self.connect() as c:
            cur = c.execute("UPDATE recurring_rules SET next_run_at=?,last_run_at=?,last_command_id=?,last_status='sent_waiting_ack' WHERE id=? AND enabled=1 AND next_run_at=?",
                            (next_run_at, old_run_at, command_id, rule_id, old_run_at))
            return cur.rowcount == 1

    def set_recurring_enabled(self, rule_id: int, enabled: bool, next_run_at: str | None = None) -> bool:
        with self.connect() as c:
            cur = c.execute("UPDATE recurring_rules SET enabled=?,next_run_at=COALESCE(?,next_run_at) WHERE id=?", (int(enabled), next_run_at, rule_id))
            return cur.rowcount == 1

    def delete_recurring_rule(self, rule_id: int) -> bool:
        with self.connect() as c:
            cur = c.execute("DELETE FROM recurring_rules WHERE id=?", (rule_id,))
            return cur.rowcount == 1

    def update_recurring_rule(self, rule_id: int, name: str, action: str, local_time: str, weekdays: str, next_run_at: str) -> bool:
        with self.connect() as c:
            cur = c.execute("UPDATE recurring_rules SET name=?,action=?,local_time=?,weekdays=?,next_run_at=?,last_status=NULL WHERE id=?",
                            (name, action, local_time, weekdays, next_run_at, rule_id))
            return cur.rowcount == 1

    def clear_telemetry(self) -> dict[str, int]:
        with self.connect() as c:
            counts = {}
            for table in ("measurements", "alerts", "alert_reads", "command_acks", "devices"):
                counts[table] = c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                c.execute(f"DELETE FROM {table}")
            return counts

    def rows(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self.connect() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        rows = self.rows(sql, params)
        return rows[0] if rows else None

