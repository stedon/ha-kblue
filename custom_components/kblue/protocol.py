"""Protocollo master Kblue (ETH-MY88). Nessuna dipendenza da Home Assistant.

Ricavato da catture di rete (vedi README):
* Comandi: TCP porta 11000, ASCII ``VW<n>=<v>``, il master risponde 0x06 (ACK).
* Eventi : UDP broadcast porta 9000, record da 7 byte ``[tipo][idx LE16][valore LE32]``.
* Heartbeat (tipo frame 6): versione firmware e CRC del progetto.
* ``VS1<i1>,..,<i5>``: il master ritrasmette via UDP il valore corrente degli indici.
* ``SV``: versione firmware, seriale e CRC del progetto.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
from collections.abc import Callable, Iterable
from dataclasses import dataclass

CMD_PORT = 11000
EVENT_PORT = 9000
ACK = b"\x06"

FRAME_MAGIC = 0x53
FRAME_EVENTS = 4
FRAME_HEARTBEAT = 6
KIND_FLOAT = 9
SYNC_CHUNK = 5
TABLE_SIZE = 405  # tabella di un termoregolatore (vedi thermo.py)
SV_REPLY_SIZE = 98  # lunghezza della risposta al comando SV (vista in cattura)  # indici per comando VS1, come il webserver
SYNC_DELAY = 0.1  # pausa tra due comandi VS1 (s)


class KblueError(Exception):
    """Errore generico."""


class KblueConnectionError(KblueError):
    """Master non raggiungibile."""


class KblueRejectedError(KblueError):
    """Il master non ha risposto con ACK."""


@dataclass(frozen=True, slots=True)
class Event:
    """Variazione di stato/misura trasmessa da un master."""

    master: str
    kind: int
    idx: int
    value: float | int


@dataclass(frozen=True, slots=True)
class Heartbeat:
    """Messaggio periodico di presenza del master."""

    master: str
    version: str
    crc: int


def encode_command(var: int, value: int) -> bytes:
    """Comando di scrittura variabile, es. ``VW261=1``."""
    return f"VW{int(var)}={int(value)}".encode("ascii")


def parse_frame(data: bytes) -> Event | Heartbeat | list[Event] | None:
    """Decodifica un datagramma UDP; ``None`` se non riconosciuto."""
    if len(data) < 8 or data[0] != FRAME_MAGIC:
        return None
    master = ".".join(str(b) for b in data[1:5])
    ftype = data[7]
    if ftype == FRAME_EVENTS:
        events: list[Event] = []
        for i in range(8, len(data) - 6, 7):
            kind = data[i]
            idx = data[i + 1] | data[i + 2] << 8
            raw = data[i + 3 : i + 7]
            if kind == KIND_FLOAT:
                value: float | int = round(struct.unpack("<f", raw)[0], 3)
            else:
                value = struct.unpack("<i", raw)[0]
            events.append(Event(master, kind, idx, value))
        return events
    if ftype == FRAME_HEARTBEAT and len(data) >= 26:
        version = data[14:24].decode("ascii", "replace").strip("\x00 ")
        return Heartbeat(master, version, int.from_bytes(data[24:26], "little"))
    return None


async def _exchange(
    host: str, payload: bytes, *, port: int, timeout: float, size: int
) -> bytes:
    """Una connessione TCP: invia ``payload`` e legge la risposta (``size`` byte al massimo)."""
    writer: asyncio.StreamWriter | None = None
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(payload)
            await writer.drain()
            if size == 1:
                return await reader.readexactly(1)
            data = b""
            while len(data) < size:  # la risposta puo' arrivare in piu' segmenti
                chunk = await reader.read(size - len(data))
                if not chunk:
                    break
                data += chunk
            return data
    except (OSError, TimeoutError, asyncio.IncompleteReadError) as err:
        raise KblueConnectionError(f"{host}: {err or type(err).__name__}") from err
    finally:
        if writer is not None:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()


async def send_raw(
    host: str, payload: bytes, *, port: int = CMD_PORT, timeout: float = 3.0
) -> None:
    """Invia un comando e attende l'ACK."""
    ack = await _exchange(host, payload, port=port, timeout=timeout, size=1)
    if ack != ACK:
        raise KblueRejectedError(f"{host}: risposta inattesa {ack!r}")


async def send_command(
    host: str, var: int, value: int, *, port: int = CMD_PORT, timeout: float = 3.0
) -> None:
    """Scrive una variabile (una connessione per comando)."""
    await send_raw(host, encode_command(var, value), port=port, timeout=timeout)


def encode_sync(indices: Iterable[int]) -> list[bytes]:
    """Comandi ``VS1`` che chiedono al master di ritrasmettere il valore corrente.

    Come fa il webserver all'avvio: 5 indici per comando; il master risponde ACK e
    trasmette subito in broadcast UDP il valore di quegli indici, anche se invariati.
    """
    unique = list(dict.fromkeys(i for i in indices if 0 <= i < 65535))
    return [
        b"VS1" + ",".join(map(str, unique[i : i + SYNC_CHUNK])).encode("ascii")
        for i in range(0, len(unique), SYNC_CHUNK)
    ]


@dataclass(frozen=True, slots=True)
class VersionInfo:
    firmware: str
    serial: str
    crc: int


def parse_version(data: bytes) -> VersionInfo | None:
    """Risposta al comando ``SV``: firmware (16 B), seriale (20 B), CRC progetto (2 B LE)."""
    if len(data) < 38:
        return None
    return VersionInfo(
        firmware=data[0:16].decode("ascii", "replace").strip("\x00 "),
        serial=data[16:36].decode("ascii", "replace").strip("\x00 "),
        crc=int.from_bytes(data[36:38], "little"),
    )


async def query_version(
    host: str, *, port: int = CMD_PORT, timeout: float = 3.0
) -> VersionInfo:
    """Chiede versione, seriale e CRC del progetto (comando ``SV``)."""
    info = parse_version(await _exchange(host, b"SV", port=port, timeout=timeout, size=SV_REPLY_SIZE))
    if info is None:
        raise KblueRejectedError(f"{host}: risposta SV non valida")
    return info


class EventListener(asyncio.DatagramProtocol):
    """Riceve i broadcast UDP dei master e li inoltra ai callback."""

    def __init__(
        self,
        on_events: Callable[[list[Event]], None],
        on_heartbeat: Callable[[Heartbeat], None],
    ) -> None:
        self._on_events = on_events
        self._on_heartbeat = on_heartbeat

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        # L'IP del master e' nel payload: funziona anche se un relay UDP
        # cambia l'indirizzo sorgente.
        parsed = parse_frame(data)
        if isinstance(parsed, Heartbeat):
            self._on_heartbeat(parsed)
        elif parsed:
            self._on_events(parsed)


async def start_listener(
    loop: asyncio.AbstractEventLoop, protocol: EventListener, port: int = EVENT_PORT
) -> asyncio.DatagramTransport:
    """Apre il socket UDP di ascolto (condivisibile con altri ascoltatori)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("0.0.0.0", port))
        sock.setblocking(False)
        transport, _ = await loop.create_datagram_endpoint(lambda: protocol, sock=sock)
    except OSError:
        sock.close()
        raise
    return transport  # type: ignore[return-value]


async def read_table(
    host: str, table: int, *, port: int = CMD_PORT, timeout: float = 3.0
) -> bytes:
    """Legge la tabella ``table`` di un termoregolatore (``CR<n>``): 405 byte + ``00 06``."""
    reply = await _exchange(
        host, f"CR{table}".encode("ascii"), port=port, timeout=timeout, size=TABLE_SIZE + 2
    )
    if len(reply) != TABLE_SIZE + 2 or reply[-1:] != ACK:
        raise KblueRejectedError(f"{host}: risposta CR{table} non valida ({len(reply)} byte)")
    return reply[:TABLE_SIZE]


async def write_table(
    host: str, table: int, data: bytes, *, port: int = CMD_PORT, timeout: float = 3.0
) -> int:
    """Scrive la tabella ``table`` (``CW<n>`` + 405 byte in un solo invio).

    Il primo byte della risposta dipende da cosa cambia, non da chi scrive (osservato in cattura):
    ``00 06`` quando cambiano solo il setpoint manuale e il flag (byte 403/404), ``01 06`` quando
    cambia anche altro (programmi o coda della tabella). In entrambi i casi la modifica e'
    applicata. Restituisce il primo byte (0 o 1).
    """
    if len(data) != TABLE_SIZE:
        raise ValueError(f"la tabella deve essere di {TABLE_SIZE} byte")
    reply = await _exchange(
        host, f"CW{table}".encode("ascii") + data, port=port, timeout=timeout, size=2
    )
    if reply not in (b"\x00" + ACK, b"\x01" + ACK):
        raise KblueRejectedError(f"{host}: risposta CW{table} inattesa {reply!r}")
    return reply[0]
