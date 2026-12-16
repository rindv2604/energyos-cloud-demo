from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    cloud_demo_enabled: bool = _bool("CLOUD_DEMO_ENABLED")
    database_path: str = os.getenv("DATABASE_PATH", str(ROOT / "backend" / "data" / "energy.db"))
    mqtt_host: str = os.getenv("MQTT_HOST", "localhost")
    mqtt_port: int = int(os.getenv("MQTT_PORT", "1883"))
    mqtt_username: str = os.getenv("MQTT_USERNAME", "")
    mqtt_password: str = os.getenv("MQTT_PASSWORD", "")
    mqtt_tls: bool = _bool("MQTT_TLS")
    mqtt_client_id: str = os.getenv("MQTT_CLIENT_ID", "energy-backend")
    model_path: str = os.getenv("MODEL_PATH", str(ROOT / "ai" / "legacy_models" / "isolation_forest.joblib"))
    ai_experiment_model_path: str = os.getenv("AI_EXPERIMENT_MODEL_PATH", str(ROOT / "ai" / "models" / "isolation_forest_uci235.joblib"))
    ai_experiment_metadata_path: str = os.getenv("AI_EXPERIMENT_METADATA_PATH", str(ROOT / "ai" / "models" / "isolation_forest_uci235.metadata.json"))
    ai_score_threshold: float = float(os.getenv("AI_SCORE_THRESHOLD", "0.0"))
    max_power_w: float = float(os.getenv("MAX_POWER_W", "2500"))
    max_current_a: float = float(os.getenv("MAX_CURRENT_A", "12"))
    min_pf: float = float(os.getenv("MIN_PF", "0.35"))
    trip_sustain_seconds: float = float(os.getenv("TRIP_SUSTAIN_SECONDS", "10"))
    web_control_enabled: bool = _bool("WEB_CONTROL_ENABLED")
    electricity_price_vnd_per_kwh: float = float(os.getenv("ELECTRICITY_PRICE_VND_PER_KWH", "2500"))
    sample_period_seconds: float = float(os.getenv("SAMPLE_PERIOD_SECONDS", "5"))
    chatbot_enabled: bool = _bool("CHATBOT_ENABLED", True)
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    ollama_url: str = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    ollama_timeout_seconds: float = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "4"))
    stt_enabled: bool = _bool("STT_ENABLED", True)
    stt_provider: str = os.getenv("STT_PROVIDER", "groq").strip().lower()
    stt_api_key: str = os.getenv("STT_API_KEY", "").strip()
    stt_model: str = os.getenv("STT_MODEL", "").strip()
    stt_max_bytes: int = int(os.getenv("STT_MAX_BYTES", str(3 * 1024 * 1024)))
    stt_max_duration_seconds: int = int(os.getenv("STT_MAX_DURATION_SECONDS", "20"))
    stt_timeout_seconds: float = float(os.getenv("STT_TIMEOUT_SECONDS", "25"))
    stt_rate_limit_per_minute: int = int(os.getenv("STT_RATE_LIMIT_PER_MINUTE", "8"))
    stt_rate_limit_per_day: int = int(os.getenv("STT_RATE_LIMIT_PER_DAY", "120"))


settings = Settings()

