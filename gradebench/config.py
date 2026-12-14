"""Settings read from environment variables (and an optional .env file).

Nothing secret has a default. The session key is generated once and stored
in the data directory if SECRET_KEY is not set.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: Path) -> None:
    """Set variables from a KEY=value file without overriding ones already set."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    database_url: str
    secret_key: str
    judge_base_url: str
    judge_api_key: str
    judge_model: str
    judge_rpm: int
    judge_timeout_s: float
    log_level: str
    load_sample_data: bool = True


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false, not {raw!r}.")


def _secret_key(data_dir: Path) -> str:
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    key_file = data_dir / ".secret_key"
    if key_file.is_file():
        return key_file.read_text().strip()
    key = secrets.token_urlsafe(48)
    key_file.write_text(key)
    key_file.chmod(0o600)
    return key


def load_settings() -> Settings:
    load_dotenv(Path.cwd() / ".env")
    data_dir = Path(os.environ.get("GRADEBENCH_DATA_DIR", "./var")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=data_dir,
        database_url=os.environ.get("DATABASE_URL", f"sqlite:///{data_dir / 'gradebench.db'}"),
        secret_key=_secret_key(data_dir),
        judge_base_url=os.environ.get("JUDGE_BASE_URL", "").rstrip("/"),
        judge_api_key=os.environ.get("JUDGE_API_KEY", ""),
        judge_model=os.environ.get("JUDGE_MODEL", ""),
        judge_rpm=int(os.environ.get("JUDGE_RPM", "15")),
        judge_timeout_s=float(os.environ.get("JUDGE_TIMEOUT_S", "60")),
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        load_sample_data=_flag("LOAD_SAMPLE_DATA", True),
    )
