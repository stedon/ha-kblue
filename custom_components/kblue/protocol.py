"""Protocollo master Kblue (ETH-MY88). Nessuna dipendenza da Home Assistant.

Ricavato da catture di rete (vedi README):
* Comandi: TCP porta 11000, ASCII ``VW<n>=<v>``, il master risponde 0x06 (ACK).
* Eventi : UDP broadcast porta 9000, record da 7 byte ``[tipo][idx LE16][valore LE32]``.
* Heartbeat (tipo frame 6): versione firmware e CRC del progetto.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
from collections.abc import Callable
from dataclasses import dataclass

CMD_PORT = 11000
EVENT_PORT = 9000
ACK = b"\x06"

FRAME_MAGIC = 0x53
FRAME_EVENTS = 4
FRAME_HEARTBEAT = 6
KIND_FLOAT = 9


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


async def send_command(
    host: str, var: int, value: int, *, port: int = CMD_PORT, timeout: float = 3.0
) -> None:
    """Invia un comando e attende l'ACK (una connessione per comando)."""
    writer: asyncio.StreamWriter | None = None
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(encode_command(var, value))
            await writer.drain()
            ack = await reader.readexactly(1)
    except (OSError, TimeoutError, asyncio.IncompleteReadError) as err:
        raise KblueConnectionError(f"{host}: {err or type(err).__name__}") from err
    finally:
        if writer is not None:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()
    if ack != ACK:
        raise KblueRejectedError(f"{host}: risposta inattesa {ack!r}")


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
