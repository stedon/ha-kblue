"""Entita' di base Kblue."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, OPT_OBJECTS, OPT_PRETTY_NAMES
from .project import KObject, prettify

if TYPE_CHECKING:
    from . import KblueConfigEntry


def object_override(entry: KblueConfigEntry, ixo: str) -> dict[str, Any]:
    return entry.options.get(OPT_OBJECTS, {}).get(ixo, {})


def display_name(entry: KblueConfigEntry, obj: KObject, fallback: str) -> str:
    """Nome scelto dall'utente > nome del progetto > nome generico."""
    if custom := object_override(entry, obj.ixo).get("name"):
        return custom
    if obj.name:
        return prettify(obj.name) if entry.options.get(OPT_PRETTY_NAMES, True) else obj.name
    return f"{fallback} {obj.master.rsplit('.', 1)[-1]}/{obj.cmd[0] if obj.cmd else obj.state[0]}"


class KblueEntity(Entity):
    """Base: push da UDP, nessun polling, un device per master."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, entry: KblueConfigEntry, master: str, unique_id: str, name: str) -> None:
        self._entry = entry
        self._hub = entry.runtime_data.hub
        self._master = master
        self._attr_unique_id = unique_id
        self._attr_name = name
        label = entry.runtime_data.project.master(master).label
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, master)},
            name=f"Kblue {label}",
            manufacturer="Kblue",
            model="ETH master",
            configuration_url=None,
        )

    @property
    def available(self) -> bool:
        # Disponibile finche' non si riceve un heartbeat e poi lo si perde.
        return not self._hub.ever_heard(self._master) or self._hub.has_feedback(self._master)

    @property
    def assumed_state(self) -> bool:
        return not self._hub.has_feedback(self._master)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._hub.subscribe_status(self._master, self.async_write_ha_state))

    @callback
    def _write(self, *_: Any) -> None:
        self.async_write_ha_state()
