from __future__ import annotations

import gzip
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd


MODEL_FEATURES = ["power_w", "current_a", "pf", "power_delta_w"]
COMMON_FEATURES = ["voltage_v", "current_a", "power_w"]
PROCESSED_COLUMNS = ["timestamp", "voltage_v", "current_a", "power_w", "pf", "power_delta_w"]
UCI_SOURCE_URL = "https://archive.ics.uci.edu/dataset/235/individual"
UCI_ARCHIVE_URL = "https://archive.ics.uci.edu/static/public/235/individual+household+electric+power+consumption.zip"
UCI_DOI = "10.24432/C58K54"


@dataclass
class PreprocessStats:
    source: str
    raw_rows: int = 0
    processed_rows: int = 0
    dropped_rows: int = 0
    missing_rows: int = 0
    invalid_rows: int = 0
    output: str = ""


def _numeric(frame: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    for column in columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def _uci_chunk(chunk: pd.DataFrame, previous_power: float | None) -> tuple[pd.DataFrame, float | None, int, int]:
    rename = {
        "Date": "date",
        "Time": "time",
        "Global_active_power": "active_kw",
        "Global_reactive_power": "reactive_kw",
        "Voltage": "voltage_v",
        "Global_intensity": "current_a",
    }
    frame = chunk.rename(columns=rename).copy()
    numeric = ["active_kw", "reactive_kw", "voltage_v", "current_a"]
    frame = _numeric(frame, numeric)
    timestamp = pd.to_datetime(
        frame["date"].astype("string") + " " + frame["time"].astype("string"),
        format="%d/%m/%Y %H:%M:%S",
        errors="coerce",
        dayfirst=True,
    )
    power_w = frame["active_kw"] * 1000.0
    reactive_w = frame["reactive_kw"] * 1000.0
    apparent_w = np.sqrt(np.square(power_w) + np.square(reactive_w))
    pf = (power_w / apparent_w.replace(0, np.nan)).fillna(0.0)
    out = pd.DataFrame(
        {
            "timestamp": timestamp,
            "voltage_v": frame["voltage_v"],
            "current_a": frame["current_a"],
            "power_w": power_w,
            "pf": pf,
        }
    )
    out["power_delta_w"] = out["power_w"].diff()
    if previous_power is not None and len(out):
        out.iloc[0, out.columns.get_loc("power_delta_w")] = out.iloc[0]["power_w"] - previous_power
    out["power_delta_w"] = out["power_delta_w"].fillna(0.0)
    missing = int(out.isna().any(axis=1).sum())
    valid = (
        out["timestamp"].notna()
        & out[["voltage_v", "current_a", "power_w", "pf", "power_delta_w"]].notna().all(axis=1)
        & out["voltage_v"].between(80, 300)
        & (out["current_a"] >= 0)
        & (out["power_w"] >= 0)
        & out["pf"].between(0, 1.05)
    )
    invalid = int((~valid).sum())
    clean = out.loc[valid, PROCESSED_COLUMNS].copy()
    if len(out):
        previous_power = float(out.iloc[-1]["power_w"]) if pd.notna(out.iloc[-1]["power_w"]) else previous_power
    return clean, previous_power, missing, invalid


def preprocess_uci(raw_path: str | Path, output_path: str | Path, chunksize: int = 200_000) -> PreprocessStats:
    raw_path = Path(raw_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    stats = PreprocessStats(source=str(raw_path), output=str(output_path))
    previous_power: float | None = None
    first = True
    opener = gzip.open if output_path.suffix == ".gz" else open
    with opener(output_path, "wt", encoding="utf-8", newline="") as handle:
        for chunk in pd.read_csv(raw_path, sep=";", na_values=["?"], dtype=str, chunksize=chunksize):
            stats.raw_rows += len(chunk)
            clean, previous_power, missing, invalid = _uci_chunk(chunk, previous_power)
            stats.missing_rows += missing
            stats.invalid_rows += invalid
            stats.processed_rows += len(clean)
            clean.to_csv(handle, index=False, header=first)
            first = False
    stats.dropped_rows = stats.raw_rows - stats.processed_rows
    return stats


def write_json(path: str | Path, payload: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def read_processed(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(path, compression="infer", parse_dates=["timestamp"])
    missing = [column for column in PROCESSED_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"Processed dataset thiếu cột: {missing}")
    frame = frame.sort_values("timestamp", kind="stable").reset_index(drop=True)
    return frame


def split_by_time(frame: pd.DataFrame, test_fraction: float = 0.2) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    if not 0 < test_fraction < 1:
        raise ValueError("test_fraction phải nằm trong (0, 1)")
    cutoff = max(1, min(len(frame) - 1, int(len(frame) * (1 - test_fraction))))
    train = frame.iloc[:cutoff].copy()
    test = frame.iloc[cutoff:].copy()
    return train, test, str(test.iloc[0]["timestamp"])


def feature_matrix(frame: pd.DataFrame) -> pd.DataFrame:
    missing = [column for column in MODEL_FEATURES if column not in frame.columns]
    if missing:
        raise ValueError(f"Dữ liệu thiếu đặc trưng AI: {missing}")
    values = frame[MODEL_FEATURES].apply(pd.to_numeric, errors="coerce")
    if values.isna().any().any():
        raise ValueError("Dữ liệu AI có giá trị thiếu hoặc sai kiểu")
    return values


def stats_dict(stats: PreprocessStats) -> dict:
    return asdict(stats)

