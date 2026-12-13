"""Settings from environment variables (12-factor style), with local defaults."""

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    db_path: Path
    target: Path
    host: str
    port: int

    @classmethod
    def from_env(cls, env=os.environ):
        return cls(
            db_path=Path(env.get("DESK_DB", ROOT / "data" / "desk.db")),
            target=Path(env.get("DESK_TARGET", ROOT / "target_app")),
            host=env.get("DESK_HOST", "127.0.0.1"),
            port=int(env.get("DESK_PORT", "8010")),
        )
