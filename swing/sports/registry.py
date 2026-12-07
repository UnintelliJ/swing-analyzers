"""Which SportModule handles which sport."""

from __future__ import annotations

from swing.domain.records import Sport
from swing.sports.base import SportModule
from swing.sports.golf.module import GolfModule

_MODULES: dict[Sport, SportModule] = {Sport.GOLF: GolfModule()}


def module_for(sport: Sport) -> SportModule:
    """Raises NotImplementedError for sports that aren't built yet."""
    try:
        return _MODULES[sport]
    except KeyError:
        raise NotImplementedError(f"{sport.value} analysis isn't available yet") from None


def supported_sports() -> tuple[Sport, ...]:
    return tuple(_MODULES)
