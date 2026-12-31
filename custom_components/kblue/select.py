"""Stagione dell'impianto (estate / inverno / vacanza): vale per tutti i termostati."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KblueConfigEntry
from .const import DOMAIN
from .entity import KblueEntity
from .project import KEY_THERMOSTAT
from .thermo import SEASONS

_LOGGER = logging.getLogger(__name__)

OPTIONS = list(SEASONS.values())
C_SEASON, S_SEASON = 1, 1  # posizioni nelle liste C e S del termoregolatore


class KblueSeason(KblueEntity, SelectEntity):
    """Una sola stagione per tutto l'impianto: viene scritta su ogni master."""

    _attr_translation_key = "season"
    _attr_options = OPTIONS

    def __init__(
        self, entry: KblueConfigEntry, masters: dict[str, tuple[int, int]]
    ) -> None:
        """``masters``: ip -> (variabile di comando, indice di stato) della stagione."""
        first = next(iter(masters))
        super().__init__(entry, first, f"{entry.entry_id}_season", "Stagione")
        self._masters = masters
        self._local: int | None = None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Kblue ETHome",
            manufacturer="Kblue",
        )

    # lo stato dipende da tutti i master, non da uno solo
    @property
    def available(self) -> bool:
        return True

    @property
    def assumed_state(self) -> bool:
        return not all(self._hub.has_feedback(m) for m in self._masters)

    def _per_master(self) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for ip, (_, idx) in self._masters.items():
            raw = self._hub.values.get((ip, idx))
            out[self._label(ip)] = SEASONS.get(int(raw)) if raw is not None else None
        return out

    def _label(self, ip: str) -> str:
        return self._entry.runtime_data.project.master(ip).label

    @property
    def current_option(self) -> str | None:
        if self._local is not None:
            return SEASONS.get(self._local)
        known = {v for v in self._per_master().values() if v is not None}
        return known.pop() if len(known) == 1 else None  # None se i master non concordano

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"kblue_seasons": self._per_master()}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        for ip, (_, idx) in self._masters.items():
            self.async_on_remove(self._hub.subscribe(ip, idx, self._handle_value))
            self.async_on_remove(self._hub.subscribe_status(ip, self._write))

    @callback
    def _handle_value(self, value: float | int) -> None:
        self._local = None
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        value = {v: k for k, v in SEASONS.items()}[option]
        errors: list[str] = []
        for ip, (cmd, _) in self._masters.items():
            try:
                await self._hub.async_command(ip, cmd, value)
            except HomeAssistantError as err:  # prova comunque gli altri master
                errors.append(f"{self._label(ip)}: {err}")
        if errors:
            raise HomeAssistantError("; ".join(errors))
        self._local = value
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    project = entry.runtime_data.project
    masters: dict[str, tuple[int, int]] = {}
    for o in project.by_key(KEY_THERMOSTAT):
        if len(o.cmd) > C_SEASON and o.cmd[C_SEASON] >= 0 and len(o.state) > S_SEASON and o.state[S_SEASON] >= 0:
            masters.setdefault(o.master, (o.cmd[C_SEASON], o.state[S_SEASON]))
    # Dalla 0.5.0 c'era un selettore per master: ora ce n'e' uno solo, per tutto l'impianto.
    registry = er.async_get(hass)
    for ip in masters:
        if old := registry.async_get_entity_id("select", DOMAIN, f"{ip}_season"):
            _LOGGER.debug("Rimuovo il vecchio selettore stagione %s", old)
            registry.async_remove(old)
    if masters:
        async_add_entities([KblueSeason(entry, masters)])
