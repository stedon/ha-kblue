"""Integrazione Kblue ETHome: controllo diretto dei master senza webserver."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr

from .const import CONF_PROJECT, DOMAIN
from .hub import KblueHub
from .project import Project
from .protocol import Heartbeat

PLATFORMS = [
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.COVER,
    Platform.LIGHT,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


@dataclass
class KblueRuntimeData:
    hub: KblueHub
    project: Project


type KblueConfigEntry = ConfigEntry[KblueRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: KblueConfigEntry) -> bool:
    project = Project.from_dict(entry.data[CONF_PROJECT])
    hub = KblueHub(hass, project, dict(entry.options))
    try:
        await hub.async_start()
    except OSError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="listen_failed",
            translation_placeholders={"error": str(err)},
        ) from err
    entry.runtime_data = KblueRuntimeData(hub=hub, project=project)

    registry = dr.async_get(hass)
    device_ids: dict[str, str] = {}  # ip del master -> id del dispositivo (senza ricerche nel registro)
    for master in project.masters:
        device = registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, master.ip)},
            name=f"Kblue {master.label}",
            manufacturer="Kblue",
            model="ETH master",
        )
        device_ids[master.ip] = device.id

    def _update_version(hb: Heartbeat) -> None:
        if (device_id := device_ids.get(hb.master)) and (device := registry.async_get(device_id)):
            if device.sw_version != hb.version:
                registry.async_update_device(device_id, sw_version=hb.version)

    entry.async_on_unload(hub.subscribe_heartbeat(_update_version))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Stato iniziale reale: le entita' sono gia' registrate e ricevono il dump dei master
    entry.async_create_background_task(hass, hub.async_startup_sync(), "kblue startup sync")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: KblueConfigEntry) -> bool:
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        entry.runtime_data.hub.async_stop()
    return unloaded
