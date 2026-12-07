"""Loading a drill library from TOML."""

from __future__ import annotations

import tomllib
from pathlib import Path

from swing.domain.coaching import Drill, DrillLibrary, DrillSetting

_REQUIRED = ("name", "summary", "steps", "feel", "success", "reps", "setting")


class DrillLibraryError(ValueError):
    """The drill file is malformed; the message names the drill and field."""


def load_drill_library(path: Path) -> DrillLibrary:
    """Parse and validate a drill file (one TOML table per drill).

    Raises:
        DrillLibraryError: missing or mistyped fields, unknown setting.
        FileNotFoundError / tomllib.TOMLDecodeError: unreadable file.
    """
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    drills = []
    for key, table in data.items():
        if not isinstance(table, dict):
            raise DrillLibraryError(f"{key}: expected a table")
        missing = [f for f in _REQUIRED if f not in table]
        if missing:
            raise DrillLibraryError(f"{key}: missing {', '.join(missing)}")
        steps = table["steps"]
        equipment = table.get("equipment", [])
        if not isinstance(steps, list) or not all(isinstance(s, str) for s in steps):
            raise DrillLibraryError(f"{key}: steps must be a list of strings")
        if not isinstance(equipment, list) or not all(isinstance(e, str) for e in equipment):
            raise DrillLibraryError(f"{key}: equipment must be a list of strings")
        try:
            setting = DrillSetting(table["setting"])
            drills.append(Drill(
                key=key, name=table["name"], summary=table["summary"], steps=tuple(steps),
                feel=table["feel"], success=table["success"], equipment=tuple(equipment),
                reps=table["reps"], setting=setting,
            ))
        except ValueError as exc:
            raise DrillLibraryError(f"{key}: {exc}") from exc
    return DrillLibrary(drills)
