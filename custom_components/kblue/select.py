"""Stagione del master (estate / inverno / vacanza): variabile unica per tutte le zone."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KblueConfigEntry
from .entity import KblueEntity
from .project import KEY_THERMOSTAT

SEASONS = {1: "summer", 2: "winter", 3: "vacation"}  # verificato con il webserver
OPTIONS = list(SEASONS.values())
C_SEASON, S_SEASON = 1, 1


class KblueSeason(KblueEntity, SelectEntity):
    """Stagione del master: cambia il programma di tutti i termostati."""

    _attr_translation_key = "season"
    _attr_options = OPTIONS

    def __init__(self, entry: KblueConfigEntry, master: str, cmd: int, state_idx: int) -> None:
        super().__init__(entry, master, f"{master}_season", "Stagione")
        self._cmd = cmd
        self._state_idx = state_idx
        self._local: int | None = None

    @property
    def current_option(self) -> str | None:
        raw = self._local
        if raw is None:
            raw = self._hub.values.get((self._master, self._state_idx))
        return SEASONS.get(int(raw)) if raw is not None else None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._hub.subscribe(self._master, self._state_idx, self._handle_value))

    @callback
    def _handle_value(self, value: float | int) -> None:
        self._local = None
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        value = {v: k for k, v in SEASONS.items()}[option]
        await self._hub.async_command(self._master, self._cmd, value)
        self._local = value
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    seen: dict[str, tuple[int, int]] = {}
    for o in entry.runtime_data.project.by_key(KEY_THERMOSTAT):
        if len(o.cmd) > C_SEASON and o.cmd[C_SEASON] >= 0 and len(o.state) > S_SEASON and o.state[S_SEASON] >= 0:
            seen.setdefault(o.master, (o.cmd[C_SEASON], o.state[S_SEASON]))
    async_add_entities(KblueSeason(entry, m, c, s) for m, (c, s) in seen.items())
