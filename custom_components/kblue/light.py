"""Luci Kblue (rele' con nome che inizia per 'Luce')."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import KblueConfigEntry
from .entity import KblueEntity, display_name, object_override
from .project import KEY_RELAY, KObject, classify_relay


class KblueRelayEntity(KblueEntity, RestoreEntity):
    """Rele' on/off con stato dal broadcast UDP e ripristino all'avvio."""

    def __init__(self, entry: KblueConfigEntry, obj: KObject) -> None:
        super().__init__(entry, obj.master, obj.ixo, display_name(entry, obj, "Luce"))
        self._obj = obj
        self._is_on: bool | None = None

    @property
    def is_on(self) -> bool | None:
        return self._is_on

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state in ("on", "off"):
            self._is_on = last.state == "on"
        if (value := self._hub.values.get((self._master, self._obj.state[0]))) is not None:
            self._is_on = bool(value)
        self.async_on_remove(
            self._hub.subscribe(self._master, self._obj.state[0], self._handle_value)
        )

    @callback
    def _handle_value(self, value: float | int) -> None:
        self._is_on = bool(value)
        self.async_write_ha_state()

    async def _set(self, on: bool) -> None:
        await self._hub.async_command(self._master, self._obj.cmd[0], int(on))
        self._is_on = on  # stato assunto; il broadcast lo confermera'
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class KblueLight(KblueRelayEntity, LightEntity):
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        KblueLight(entry, obj)
        for obj in entry.runtime_data.project.by_key(KEY_RELAY)
        if classify_relay(obj, object_override(entry, obj.ixo).get("platform")) == "light"
    )
