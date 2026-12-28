"""Pulsante per forzare la rilettura degli stati di un master."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KblueConfigEntry
from .entity import KblueEntity


class KblueSyncButton(KblueEntity, ButtonEntity):
    """Rilegge subito tutti gli stati del master (comando VS1)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: KblueConfigEntry, master: str) -> None:
        super().__init__(entry, master, f"{master}_sync", "Aggiorna stati")

    @property
    def assumed_state(self) -> bool:
        return False

    async def async_press(self) -> None:
        await self._hub.async_sync(self._master)


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        KblueSyncButton(entry, m.ip) for m in entry.runtime_data.project.masters
    )
