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
    DEFAULT_FULL_SYNC_INTERVAL,
    DEFAULT_REFRESH_INTERVAL,
    DOMAIN,
    OPT_FEEDBACK_TIMEOUT,
    OPT_FULL_SYNC_INTERVAL,
    OPT_REFRESH_INTERVAL,
    OPT_UDP_PORT,
)
from .project import Project
from .protocol import (
    EVENT_PORT,
    SYNC_DELAY,
    Event,
    EventListener,
    Heartbeat,
    KblueBusyError,
    KblueError,
    encode_sync,
    query_version,
    read_table,
    send_command,
    send_raw,
    start_listener,
    write_table,
)

# Il webserver non apre mai una connessione verso lo stesso master prima di ~0,05-0,10 s dalla
# precedente (misurato nelle catture): il master la rifiuta se arriva troppo presto.
CONN_GAP_S = 0.15
# Il master puo' rispondere 00 06 (rifiuto) alla scrittura di una tabella: si rilegge e si riprova.
TABLE_WRITE_ATTEMPTS = 4
TABLE_RETRY_WAIT_S = 0.6  # attesa prima della rilettura, moltiplicata per il numero del tentativo
HEARTBEAT_GAP_S = 35  # heartbeat ogni 10 s: oltre 3 mancanti il master e' stato riavviato/isolato


_LOGGER = logging.getLogger(__name__)


class KblueHub:
    """Stato condiviso di tutti i master di un progetto."""

    def __init__(self, hass: HomeAssistant, project: Project, options: dict[str, Any]) -> None:
        self.hass = hass
        self.project = project
        self._port: int = options.get(OPT_UDP_PORT, EVENT_PORT)
        self._timeout: int = options.get(OPT_FEEDBACK_TIMEOUT, DEFAULT_FEEDBACK_TIMEOUT)
        self._refresh: int = options.get(OPT_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL)
        self._full_sync: int = options.get(OPT_FULL_SYNC_INTERVAL, DEFAULT_FULL_SYNC_INTERVAL)
        self.serials: dict[str, str] = {}
        self.sync_status: dict[str, str] = {}
        self.table_status: dict[str, str] = {}  # ultimo esito di scrittura tabella, per master
        self._sync_warned: set[str] = set()
        self._last_hb: dict[str, float] = {}
        self._sync_tasks: dict[str, asyncio.Task[None]] = {}
        self._last_conn: dict[str, float] = {}
        self._unsub_sync: list[CALLBACK_TYPE] = []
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
        if self._refresh > 0:
            self._unsub_sync.append(
                async_track_time_interval(
                    self.hass, self._refresh_slow, timedelta(seconds=self._refresh)
                )
            )
        if self._full_sync > 0:
            self._unsub_sync.append(
                async_track_time_interval(
                    self.hass, self._refresh_all, timedelta(seconds=self._full_sync)
                )
            )

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsub_sync:
            unsub()
        self._unsub_sync.clear()
        for task in self._sync_tasks.values():
            task.cancel()
        self._sync_tasks.clear()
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
        now = time.monotonic()
        prev = self._last_hb.get(hb.master)
        self._last_hb[hb.master] = now
        self._touch(hb.master)
        self.versions[hb.master] = hb.version
        self._check_crc(hb.master, hb.crc)
        for cb in list(self._heartbeat_cbs):
            cb(hb)
        if prev is not None and now - prev > HEARTBEAT_GAP_S:
            # il master e' tornato dopo un'interruzione (riavvio?): rileggi tutti gli stati
            _LOGGER.info("Master %s di nuovo online dopo %.0f s: risincronizzo", hb.master, now - prev)
            self.schedule_sync(hb.master)

    @callback
    def _check_crc(self, master: str, crc: int) -> None:
        info = self.project.master(master)
        issue_id = f"project_changed_{master}"
        if info.crc and crc != info.crc:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="project_changed",
                translation_placeholders={"master": info.label, "ip": master},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    async def _paced(self, master: str, call: Callable[..., Any], *args: Any, retry: bool = True) -> Any:
        """Esegue ``call(master, *args)`` (una connessione TCP) rispettando la pausa minima.

        Da chiamare con il blocco del master gia' acquisito. Un solo nuovo tentativo.
        """
        for attempt in (1, 2):
            wait = self._last_conn.get(master, 0.0) + CONN_GAP_S - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                return await call(master, *args)
            except KblueBusyError:
                raise  # rifiuto del master: lo gestisce chi chiama (rilettura e nuovo tentativo)
            except KblueError:
                if attempt == 2 or not retry:
                    raise
                _LOGGER.debug("Connessione a %s fallita, nuovo tentativo", master)
                await asyncio.sleep(0.3)
            finally:
                self._last_conn[master] = time.monotonic()

    # --- sincronizzazione (lettura forzata con VS1) -----------------------
    async def async_sync(self, master: str, *, slow: bool = False) -> None:
        """Chiede al master di ritrasmettere il valore corrente degli indici usati.

        ``slow``: solo gli indici che il master non ritrasmette da solo (temperature).
        La risposta arriva come normali eventi UDP.
        """
        indices = (
            self.project.slow_indices(master) if slow else self.project.state_indices(master)
        )
        for payload in encode_sync(indices):
            try:
                async with self._locks[master]:  # rilasciato tra un comando e l'altro
                    await self._paced(master, send_raw, payload, retry=False)
            except KblueError as err:
                self.sync_status[master] = f"errore: {err}"
                if master not in self._sync_warned:
                    self._sync_warned.add(master)
                    _LOGGER.warning("Rilettura stati di %s non riuscita: %s", master, err)
                return
            await asyncio.sleep(SYNC_DELAY)
        self._sync_warned.discard(master)
        self.sync_status[master] = f"ok ({'temperature' if slow else 'completa'}, {len(indices)} indici)"
        _LOGGER.debug("Rilettura %s %s", master, self.sync_status[master])

    @callback
    def schedule_sync(self, master: str, *, slow: bool = False) -> None:
        task = self._sync_tasks.get(master)
        if task is not None and not task.done():
            return  # gia' in corso
        self._sync_tasks[master] = self.hass.async_create_background_task(
            self.async_sync(master, slow=slow), f"kblue sync {master}"
        )

    @callback
    def _refresh_slow(self, _now: Any = None) -> None:
        for master in self._known:
            if self.ever_heard(master):  # senza ritorno UDP la lettura sarebbe inutile
                self.schedule_sync(master, slow=True)

    @callback
    def _refresh_all(self, _now: Any = None) -> None:
        for master in self._known:
            if self.ever_heard(master):
                self.schedule_sync(master)

    async def async_startup_sync(self) -> None:
        """Come il webserver all'avvio: ``SV`` (versione/CRC) e rilettura di tutti gli stati."""

        async def one(master: str) -> None:
            try:
                async with self._locks[master]:
                    info = await self._paced(master, query_version, retry=False)
                self.versions.setdefault(master, info.firmware)
                self.serials[master] = info.serial
                self._check_crc(master, info.crc)
            except KblueError as err:
                _LOGGER.warning("Master %s non risponde a SV: %s", master, err)
                return
            await self.async_sync(master)

        await asyncio.gather(*(one(m) for m in self._known))

    # --- comandi ----------------------------------------------------------
    async def async_update_table(
        self, master: str, table: int, modify: Callable[[bytes], bytes]
    ) -> None:
        """Legge la tabella di un termoregolatore, la modifica e la riscrive (``CR`` + ``CW``).

        Tutto sotto lo stesso blocco: nessun altro comando al master si inserisce in mezzo.
        """
        try:
            async with self._locks[master]:
                try:
                    data = await self._paced(master, read_table, table)
                except KblueError as err:
                    raise KblueError(f"lettura tabella {table}: {err}") from err
                for attempt in range(1, TABLE_WRITE_ATTEMPTS + 1):
                    new = modify(data)
                    if new == data:  # il master ha gia' questo contenuto: niente da scrivere
                        self.table_status[master] = f"tabella {table}: gia' aggiornata (tentativo {attempt})"
                        return
                    try:
                        await self._paced(master, write_table, table, new)
                    except KblueBusyError as err:
                        self.table_status[master] = f"tabella {table}: rifiutata (tentativo {attempt})"
                        _LOGGER.debug("%s, tentativo %d/%d", err, attempt, TABLE_WRITE_ATTEMPTS)
                        if attempt == TABLE_WRITE_ATTEMPTS:
                            raise KblueError(
                                f"scrittura tabella {table}: {err} dopo {attempt} tentativi"
                            ) from err
                        await asyncio.sleep(TABLE_RETRY_WAIT_S * attempt)
                        try:  # rilettura: la scrittura potrebbe essere stata applicata comunque
                            data = await self._paced(master, read_table, table)
                        except KblueError as err2:
                            raise KblueError(f"rilettura tabella {table}: {err2}") from err2
                        continue
                    except KblueError as err:
                        self.table_status[master] = f"tabella {table}: errore (tentativo {attempt})"
                        raise KblueError(f"scrittura tabella {table}: {err}") from err
                    self.table_status[master] = f"tabella {table}: scritta (tentativo {attempt})"
                    return
        except KblueError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"master": master, "error": str(err)},
            ) from err

    async def async_command(self, master: str, var: int, value: int) -> None:
        try:
            async with self._locks[master]:
                await self._paced(master, send_command, var, value)
        except KblueError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"master": master, "error": str(err)},
            ) from err
