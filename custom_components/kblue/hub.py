"""Hub: ascolta gli eventi UDP dei master e invia i comandi TCP."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    DEFAULT_FEEDBACK_TIMEOUT,
    DOMAIN,
    OPT_FEEDBACK_TIMEOUT,
    OPT_UDP_PORT,
)
from .project import Project
from .protocol import (
    EVENT_PORT,
    Event,
    EventListener,
    Heartbeat,
    KblueError,
    send_command,
    start_listener,
)


_LOGGER = logging.getLogger(__name__)


class KblueHub:
    """Stato condiviso di tutti i master di un progetto."""

    def __init__(self, hass: HomeAssistant, project: Project, options: dict[str, Any]) -> None:
        self.hass = hass
        self.project = project
        self._port: int = options.get(OPT_UDP_PORT, EVENT_PORT)
        self._timeout: int = options.get(OPT_FEEDBACK_TIMEOUT, DEFAULT_FEEDBACK_TIMEOUT)
        self.values: dict[tuple[str, int], float | int] = {}
        self.last_seen: dict[str, float] = {}
        self.versions: dict[str, str] = {}
        self.unmapped: Counter[tuple[str, int, int]] = Counter()
        # ultimo evento per indice: (tipo, valore, istante monotonic, n. eventi)
        self.last_event: dict[tuple[str, int], tuple[int, float | int, float, int]] = {}
        self._known = {m.ip for m in project.masters}
        self._mapped: set[tuple[str, int]] = set()
        self._value_cbs: dict[tuple[str, int], list[Callable[[float | int], None]]] = {}
        self._status_cbs: dict[str, list[CALLBACK_TYPE]] = {}
        self._heartbeat_cbs: list[Callable[[Heartbeat], None]] = []
        self._locks = {m.ip: asyncio.Lock() for m in project.masters}
        self._transport: asyncio.DatagramTransport | None = None
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._feedback: dict[str, bool] = {}

    # --- ciclo di vita -------------------------------------------------
    async def async_start(self) -> None:
        listener = EventListener(self._on_events, self._on_heartbeat)
        self._transport = await start_listener(self.hass.loop, listener, self._port)
        self._unsub_timer = async_track_time_interval(
            self.hass, self._check_feedback, timedelta(seconds=15)
        )

    @callback
    def async_stop(self) -> None:
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        if self._transport:
            self._transport.close()
            self._transport = None

    # --- registrazione ascoltatori --------------------------------------
    def register_mapped(self, master: str, idx: int) -> None:
        self._mapped.add((master, idx))

    @callback
    def subscribe(
        self, master: str, idx: int, cb: Callable[[float | int], None]
    ) -> CALLBACK_TYPE:
        self.register_mapped(master, idx)
        self._value_cbs.setdefault((master, idx), []).append(cb)
        return lambda: self._value_cbs[(master, idx)].remove(cb)

    @callback
    def subscribe_status(self, master: str, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._status_cbs.setdefault(master, []).append(cb)
        return lambda: self._status_cbs[master].remove(cb)

    @callback
    def subscribe_heartbeat(self, cb: Callable[[Heartbeat], None]) -> CALLBACK_TYPE:
        self._heartbeat_cbs.append(cb)
        return lambda: self._heartbeat_cbs.remove(cb)

    # --- stato del canale di ritorno ------------------------------------
    def has_feedback(self, master: str) -> bool:
        """True se si ricevono i broadcast del master (altrimenti stato assunto)."""
        seen = self.last_seen.get(master)
        return seen is not None and time.monotonic() - seen < self._timeout

    def ever_heard(self, master: str) -> bool:
        return master in self.last_seen

    @callback
    def _check_feedback(self, _now: Any = None) -> None:
        for master in self._known:
            state = self.has_feedback(master)
            if self._feedback.get(master) != state:
                self._feedback[master] = state
                for cb in list(self._status_cbs.get(master, [])):
                    cb()

    # --- ricezione --------------------------------------------------------
    @callback
    def _touch(self, master: str) -> None:
        was = self.has_feedback(master)
        self.last_seen[master] = time.monotonic()
        if not was:
            self._check_feedback()

    @callback
    def _on_events(self, events: list[Event]) -> None:
        for ev in events:
            if ev.master not in self._known:
                continue
            self._touch(ev.master)
            key = (ev.master, ev.idx)
            self.values[key] = ev.value
            prev = self.last_event.get(key)
            self.last_event[key] = (ev.kind, ev.value, time.monotonic(), (prev[3] if prev else 0) + 1)
            _LOGGER.debug("evento %s idx=%s tipo=%s valore=%s", ev.master, ev.idx, ev.kind, ev.value)
            if key not in self._mapped:
                self.unmapped[(ev.master, ev.kind, ev.idx)] += 1
            for cb in list(self._value_cbs.get(key, [])):
                cb(ev.value)

    @callback
    def _on_heartbeat(self, hb: Heartbeat) -> None:
        if hb.master not in self._known:
            return
        self._touch(hb.master)
        self.versions[hb.master] = hb.version
        info = self.project.master(hb.master)
        issue_id = f"project_changed_{hb.master}"
        if info.crc and hb.crc != info.crc:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="project_changed",
                translation_placeholders={"master": info.label, "ip": hb.master},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        for cb in list(self._heartbeat_cbs):
            cb(hb)

    # --- comandi ----------------------------------------------------------
    async def async_command(self, master: str, var: int, value: int) -> None:
        try:
            async with self._locks[master]:
                try:
                    await send_command(master, var, value)
                except KblueError:
                    await asyncio.sleep(0.3)  # un solo nuovo tentativo
                    await send_command(master, var, value)
        except KblueError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"master": master, "error": str(err)},
            ) from err
