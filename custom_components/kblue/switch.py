"""Rele' Kblue che non sono luci."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KblueConfigEntry
from .entity import object_override
from .light import KblueRelayEntity
from .project import KEY_RELAY, classify_relay


class KblueSwitch(KblueRelayEntity, SwitchEntity):
    """Interruttore on/off."""


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        KblueSwitch(entry, obj)
        for obj in entry.runtime_data.project.by_key(KEY_RELAY)
        if classify_relay(obj, object_override(entry, obj.ixo).get("platform")) == "switch"
    )
