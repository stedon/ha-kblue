"""Tabella di programmazione di un termoregolatore (comandi ``CR<n>`` / ``CW<n>``).

Nessuna dipendenza da Home Assistant. Formato decodificato dalle catture (405 byte):

* 3 blocchi da 126 byte = programmi **estate (1), inverno (2), vacanza (3)**, nello
  stesso ordine della variabile stagione del master;
* ogni blocco: 7 giorni (domenica per primo) da 18 byte = 6 fasce da 3 byte
  ``[temperatura][ora fine][minuto fine]``; l'ultima fascia attiva termina alle 23:59 e le
  fasce non usate la ripetono;
* temperatura codificata a mezzo grado: ``codice = 2 * gradi + 40``;
* byte 378..402: dati che il master non legge in scrittura;
* byte 403: setpoint **manuale** (stessa codifica);
* byte 404: flag, il bit ``0x40`` vale 1 quando la zona e' in manuale.
"""

from __future__ import annotations

from dataclasses import dataclass

TABLE_SIZE = 405
SLOT_SIZE = 3
SLOTS_PER_DAY = 6
DAY_SIZE = SLOT_SIZE * SLOTS_PER_DAY  # 18
WEEK_SIZE = 7 * DAY_SIZE  # 126
PROGRAMS = 3
MANUAL_SETPOINT = 403
FLAGS = 404
MANUAL_BIT = 0x40

SEASONS = {1: "summer", 2: "winter", 3: "vacation"}  # variabile stagione del master

MIN_TEMP = 5.0
MAX_TEMP = 35.0
STEP = 0.5


class ThermoError(ValueError):
    """Tabella o programma non validi."""


def temp_to_code(temp: float) -> int:
    code = round(temp * 2 + 40)
    if not MIN_TEMP <= temp <= MAX_TEMP:
        raise ThermoError(f"temperatura fuori campo ({MIN_TEMP}..{MAX_TEMP}): {temp}")
    return code


def code_to_temp(code: int) -> float:
    return (code - 40) / 2


@dataclass(frozen=True, slots=True)
class Slot:
    temp: float
    end_hour: int
    end_minute: int

    @property
    def end(self) -> str:
        return f"{self.end_hour:02d}:{self.end_minute:02d}"


def weekday_index(python_weekday: int) -> int:
    """``datetime.weekday()`` (lunedi' = 0) -> indice della tabella (domenica = 0)."""
    return (python_weekday + 1) % 7


class ThermoTable:
    """Vista in sola lettura/scrittura dei 405 byte di una tabella."""

    def __init__(self, data: bytes) -> None:
        if len(data) != TABLE_SIZE:
            raise ThermoError(f"tabella di {len(data)} byte, attesi {TABLE_SIZE}")
        self._d = bytearray(data)

    def to_bytes(self) -> bytes:
        return bytes(self._d)

    @property
    def manual_setpoint(self) -> float:
        return code_to_temp(self._d[MANUAL_SETPOINT])

    @property
    def manual(self) -> bool:
        return bool(self._d[FLAGS] & MANUAL_BIT)

    def with_manual_setpoint(self, temp: float) -> bytes:
        """Copia con setpoint manuale ``temp`` e zona in manuale (come fa il webserver)."""
        out = bytearray(self._d)
        out[MANUAL_SETPOINT] = temp_to_code(temp)
        out[FLAGS] |= MANUAL_BIT
        return bytes(out)

    def program(self, season: int, weekday: int) -> list[Slot]:
        """Fasce di un giorno (``season`` 1..3, ``weekday`` 0 = domenica), senza ripetizioni."""
        off = self._offset(season, weekday)
        slots: list[Slot] = []
        for i in range(SLOTS_PER_DAY):
            code, hh, mm = self._d[off + i * SLOT_SIZE : off + (i + 1) * SLOT_SIZE]
            slot = Slot(code_to_temp(code), hh, mm)
            if slots and slots[-1] == slot:
                break  # fasce non usate: ripetono l'ultima
            slots.append(slot)
        return slots

    def with_day_program(self, season: int, weekday: int, slots: list[Slot]) -> bytes:
        """Copia con il programma di un giorno sostituito (massimo 6 fasce)."""
        if not 1 <= len(slots) <= SLOTS_PER_DAY:
            raise ThermoError("servono da 1 a 6 fasce")
        last = -1
        for s in slots:
            end = s.end_hour * 60 + s.end_minute
            if not (0 <= s.end_hour <= 23 and 0 <= s.end_minute <= 59) or end <= last:
                raise ThermoError("le fasce devono avere orari di fine crescenti")
            last = end
            temp_to_code(s.temp)
        if (slots[-1].end_hour, slots[-1].end_minute) != (23, 59):
            raise ThermoError("l'ultima fascia deve terminare alle 23:59")
        padded = slots + [slots[-1]] * (SLOTS_PER_DAY - len(slots))
        out = bytearray(self._d)
        off = self._offset(season, weekday)
        for i, s in enumerate(padded):
            out[off + i * SLOT_SIZE : off + (i + 1) * SLOT_SIZE] = bytes(
                (temp_to_code(s.temp), s.end_hour, s.end_minute)
            )
        return bytes(out)

    @staticmethod
    def _offset(season: int, weekday: int) -> int:
        if season not in (1, 2, 3) or not 0 <= weekday <= 6:
            raise ThermoError("stagione 1..3 e giorno 0..6")
        return (season - 1) * WEEK_SIZE + weekday * DAY_SIZE
