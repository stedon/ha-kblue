"""Diagnostica: utile per mappare progetti diversi (eventi non associati a oggetti)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import KblueConfigEntry
from .const import CONF_FTP_PASSWORD, CONF_FTP_USER, CONF_SOURCE

TO_REDACT = {CONF_FTP_PASSWORD, CONF_FTP_USER}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: KblueConfigEntry
) -> dict[str, Any]:
    hub = entry.runtime_data.hub
    project = entry.runtime_data.project
    return {
        "source": async_redact_data(entry.data.get(CONF_SOURCE, {}), TO_REDACT),
        "options": dict(entry.options),
        "masters": [
            {
                "ip": m.ip,
                "label": m.label,
                "project_crc": m.crc,
                "firmware": hub.versions.get(m.ip),
                "feedback": hub.has_feedback(m.ip),
                "serial": hub.serials.get(m.ip),
                "last_sync": hub.sync_status.get(m.ip),
                "last_table_write": hub.table_status.get(m.ip),
            }
            for m in project.masters
        ],
        "objects": len(project.objects),
        # Ultimo evento per ogni indice collegato a un'entita' (quanto e' "vecchio")
        "last_events": [
            {"master": m, "idx": i, "kind": k, "value": v, "age_s": round(__import__("time").monotonic() - t), "count": n}
            for (m, i), (k, v, t, n) in sorted(hub.last_event.items())
        ],
        # Indici ricevuti ma non collegati ad alcuna entita' (nuovi oggetti?)
        "unmapped_events": [
            {"master": m, "kind": k, "idx": i, "count": c}
            for (m, k, i), c in hub.unmapped.most_common(50)
        ],
    }
