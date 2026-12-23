"""Scuri/tapparelle Kblue: comando 1=chiudi, 2=apri, 3=stop; il master da' impulsi da 1 s."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from . import KblueConfigEntry
from .const import DEFAULT_TRAVEL_TIME, OPT_TRAVEL_TIME
from .entity import KblueEntity, display_name, object_override
from .project import KEY_SHUTTER, KObject

CLOSE, OPEN, STOP = 1, 2, 3


class KblueCover(KblueEntity, CoverEntity, RestoreEntity):
    """Nessuna posizione: stato dedotto dagli impulsi e da un tempo di corsa."""

    _attr_device_class = CoverDeviceClass.SHUTTER
    _attr_supported_features = (
        CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
    )

    def __init__(self, entry: KblueConfigEntry, obj: KObject) -> None:
        super().__init__(entry, obj.master, obj.ixo, display_name(entry, obj, "Scuro"))
        self._obj = obj
        self._closed: bool | None = None
        self._moving: str | None = None
        self._timer: CALLBACK_TYPE | None = None
        self._travel = int(
            object_override(entry, obj.ixo).get("travel_time")
            or entry.options.get(OPT_TRAVEL_TIME, DEFAULT_TRAVEL_TIME)
        )

    @property
    def is_closed(self) -> bool | None:
        return None if self._moving else self._closed

    @property
    def is_opening(self) -> bool:
        return self._moving == "opening"

    @property
    def is_closing(self) -> bool:
        return self._moving == "closing"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if last := await self.async_get_last_state():
            if last.state == "closed":
                self._closed = True
            elif last.state == "open":
                self._closed = False
        # S[0] = impulso chiusura, S[1] = impulso apertura (verificato in cattura)
        self.async_on_remove(
            self._hub.subscribe(self._master, self._obj.state[0], self._pulse_close)
        )
        self.async_on_remove(
            self._hub.subscribe(self._master, self._obj.state[1], self._pulse_open)
        )

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_timer()

    def _cancel_timer(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None

    @callback
    def _pulse_close(self, value: float | int) -> None:
        if value:
            self._start("closing")

    @callback
    def _pulse_open(self, value: float | int) -> None:
        if value:
            self._start("opening")

    @callback
    def _start(self, direction: str) -> None:
        self._cancel_timer()
        self._moving = direction
        self._timer = async_call_later(self.hass, self._travel, self._finished)
        self.async_write_ha_state()

    @callback
    def _finished(self, _now: Any) -> None:
        self._timer = None
        self._closed = self._moving == "closing"
        self._moving = None
        self.async_write_ha_state()

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._hub.async_command(self._master, self._obj.cmd[0], OPEN)
        self._start("opening")

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._hub.async_command(self._master, self._obj.cmd[0], CLOSE)
        self._start("closing")

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self._hub.async_command(self._master, self._obj.cmd[0], STOP)
        self._cancel_timer()
        self._moving = None
        self._closed = None  # posizione intermedia sconosciuta
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        KblueCover(entry, obj) for obj in entry.runtime_data.project.by_key(KEY_SHUTTER)
    )
