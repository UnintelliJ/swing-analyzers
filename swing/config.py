"""Where things live. Override with environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    model_path: Path

    @classmethod
    def from_env(cls) -> Settings:
        data_dir = Path(os.environ.get("SWING_DATA_DIR", REPO_ROOT / "data"))
        model = Path(os.environ.get("SWING_MODEL_PATH", REPO_ROOT / "models" / "pose_landmarker_heavy.task"))
        return cls(data_dir.expanduser().resolve(), model.expanduser().resolve())

    @property
    def db_path(self) -> Path:
        return self.data_dir / "swings.db"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def exports_dir(self) -> Path:
        """Bundles for Claude Code and rendered teach tapes."""
        return self.data_dir / "exports"

    @property
    def web_dist(self) -> Path:
        return REPO_ROOT / "web" / "dist"
