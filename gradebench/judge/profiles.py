"""Named judge profiles: which model and endpoint a judge run uses.

The `JUDGE_*` settings give the default profile. More profiles go in `judges.json` in the data directory, or
in the file named by `JUDGE_PROFILES`. A profile never holds an API key: `api_key_env` is the NAME of the
environment variable that holds it, so the file can be shared and committed safely.

    [
      {"name": "gemini-flash", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
       "model": "gemini-2.5-flash", "api_key_env": "GEMINI_API_KEY", "rpm": 10},
      {"name": "llama-local", "base_url": "http://localhost:11434/v1", "model": "llama3.1:8b", "rpm": 0}
    ]
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Settings

DEFAULT_NAME = "default"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,99}$")
# Prefixes of real keys. Seeing one, or a long mixed-case string, in api_key_env means someone pasted the key.
_KEY_PREFIX = re.compile(r"^(sk-|gsk_|AIza|hf_|xai-|ghp_|sk_live|pk_live)")
_FIELDS = {"name", "base_url", "model", "api_key_env", "rpm", "timeout_s"}


@dataclass(frozen=True)
class JudgeProfile:
    name: str
    base_url: str
    model: str
    api_key_env: str = ""
    rpm: int = 15
    timeout_s: float = 60.0
    key: str = field(default="", repr=False, compare=False)  # only for the default profile, from settings

    def api_key(self) -> str:
        if self.key:
            return self.key
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""

    @property
    def key_missing(self) -> bool:
        """The profile names a key variable that is not set."""
        return bool(self.api_key_env) and not self.api_key()


@dataclass
class Profiles:
    profiles: list[JudgeProfile] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    source: Path | None = None  # the profiles file, when one exists

    def get(self, name: str) -> JudgeProfile | None:
        return next((p for p in self.profiles if p.name == name), None)

    def for_run(self, model: str, base_url: str) -> JudgeProfile | None:
        """The profile a stored run was made with (runs record model and endpoint, not the profile name)."""
        return next((p for p in self.profiles if p.model == model and p.base_url == base_url), None)

    @property
    def configured(self) -> bool:
        return bool(self.profiles)


def profiles_path(settings: Settings) -> Path:
    env = os.environ.get("JUDGE_PROFILES", "").strip()
    return Path(env) if env else settings.data_dir / "judges.json"


def _looks_like_key(value: str) -> bool:
    return bool(_KEY_PREFIX.match(value)) or (len(value) >= 24 and any(c.islower() for c in value))


def _parse_one(raw: object, n: int) -> tuple[JudgeProfile | None, list[str]]:
    where = f"Profile {n}"
    if not isinstance(raw, dict):
        return None, [f"{where} is not an object with name, base_url and model."]
    if isinstance(raw.get("name"), str) and raw["name"].strip():
        where = f"Profile '{raw['name'].strip()}'"
    errors = [f"{where}: unknown field '{k}'." for k in sorted(set(raw) - _FIELDS)]
    name = str(raw.get("name", "")).strip()
    base_url = str(raw.get("base_url", "")).strip().rstrip("/")
    model = str(raw.get("model", "")).strip()
    key_env = str(raw.get("api_key_env", "") or "").strip()
    if not _NAME.match(name):
        errors.append(f"{where}: name must be 1 to 50 letters, digits, dots, dashes or underscores.")
    if not re.match(r"^https?://\S+$", base_url):
        errors.append(f"{where}: base_url must start with http:// or https://.")
    if not model:
        errors.append(f"{where}: model is missing.")
    if key_env and _looks_like_key(key_env):
        errors.append(f"{where}: api_key_env looks like an API key. Put the key in .env and write only the "
                      "variable's NAME here, for example \"GEMINI_API_KEY\".")
    elif key_env and not _ENV_NAME.match(key_env):
        errors.append(f"{where}: api_key_env must be an environment variable name in capitals, "
                      "for example \"GROQ_API_KEY\".")
    try:
        rpm = int(raw.get("rpm", 15))
        timeout = float(raw.get("timeout_s", 60))
        if rpm < 0 or timeout <= 0:
            raise ValueError
    except (TypeError, ValueError):
        errors.append(f"{where}: rpm must be a whole number from 0 up, and timeout_s a positive number.")
        rpm, timeout = 15, 60.0
    if errors:
        return None, errors
    return JudgeProfile(name, base_url, model, key_env, rpm, timeout), []


def load_profiles(settings: Settings) -> Profiles:
    """The default profile from JUDGE_* (if set) plus every valid profile in the profiles file."""
    out = Profiles()
    if settings.judge_base_url and settings.judge_model:
        out.profiles.append(JudgeProfile(DEFAULT_NAME, settings.judge_base_url, settings.judge_model,
                                         "JUDGE_API_KEY" if settings.judge_api_key else "",
                                         settings.judge_rpm, settings.judge_timeout_s, settings.judge_api_key))
    path = profiles_path(settings)
    if not path.is_file():
        if os.environ.get("JUDGE_PROFILES", "").strip():
            out.errors.append(f"JUDGE_PROFILES points to {path}, which does not exist.")
        return out
    out.source = path
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        out.errors.append(f"{path.name} could not be read: {exc}")
        return out
    if not isinstance(data, list):
        out.errors.append(f"{path.name} must contain a list of profiles, [ ... ].")
        return out
    for n, raw in enumerate(data, start=1):
        profile, errors = _parse_one(raw, n)
        out.errors += errors
        if profile is None:
            continue
        if out.get(profile.name):
            out.errors.append(f"Profile '{profile.name}': the name is used twice"
                              + (" (\"default\" is the JUDGE_* settings)." if profile.name == DEFAULT_NAME else "."))
        elif out.for_run(profile.model, profile.base_url):
            out.errors.append(f"Profile '{profile.name}': another profile already uses {profile.model} at "
                              f"{profile.base_url}. Runs are matched to profiles by model and address, so keep one.")
        else:
            out.profiles.append(profile)
    return out
