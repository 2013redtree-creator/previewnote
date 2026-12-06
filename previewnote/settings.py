"""User settings (API key, options) kept in the user's profile, never in the note folder."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Settings:
    api_key: str = ""
    model: str = "claude-opus-5-5"
    languages: list[str] = field(default_factory=lambda: ["ko", "en", "zh", "ja"])
    speakers: bool = True
    translate: bool = True
    last_dir: str = ""


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    return Path(base) / "previewnote" / "settings.json"


def load() -> Settings:
    p = settings_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    known = {k: v for k, v in raw.items() if k in Settings.__dataclass_fields__}
    return Settings(**known)


def save(s: Settings) -> None:
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(s), ensure_ascii=False, indent=1), encoding="utf-8")


def api_key(s: Settings) -> str:
    """The key typed in settings, else ANTHROPIC_API_KEY."""
    return s.api_key.strip() or os.environ.get("ANTHROPIC_API_KEY", "").strip()
