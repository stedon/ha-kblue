"""Potenza ed energia di rete derivate dal multimetro trifase (per la scheda Energia)."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import timedelta

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from .hub import KblueHub
from .integrator import NetEnergy

TICK = timedelta(seconds=10)


class GridMeter:
    """Somma le tre fasi, integra l'energia e avvisa le entita' collegate."""

    def __init__(
        self,
        hass: HomeAssistant,
        hub: KblueHub,
        master: str,
        power_idx: list[int],
        invert: bool = False,
    ) -> None:
        self._hass = hass
        self._hub = hub
        self.master = master
        self._idx = power_idx
        self._sign = -1.0 if invert else 1.0
        self._phase: dict[int, float | None] = {i: None for i in power_idx}
        self.energy = NetEnergy()
        self._listeners: list[CALLBACK_TYPE] = []

    @property
    def net_power(self) -> float | None:
        """Watt; positivo = prelievo dalla rete. None finche' mancano fasi."""
        if any(v is None for v in self._phase.values()):
            return None
        return self._sign * sum(v for v in self._phase.values() if v is not None)

    def add_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def start(self) -> CALLBACK_TYPE:
        unsubs: list[Callable[[], None]] = []
        for idx in self._idx:
            if (v := self._hub.values.get((self.master, idx))) is not None:
                self._phase[idx] = float(v)
            unsubs.append(self._hub.subscribe(self.master, idx, lambda v, i=idx: self._on_power(i, v)))
        unsubs.append(async_track_time_interval(self._hass, self._tick, TICK))
        self.energy.set_power(self.net_power)
        self.energy.advance(time.monotonic(), self._hub.has_feedback(self.master))
        return lambda: [u() for u in unsubs] and None

    def _advance(self) -> None:
        self.energy.advance(time.monotonic(), self._hub.has_feedback(self.master))

    @callback
    def _on_power(self, idx: int, value: float | int) -> None:
        self._advance()  # integra col valore precedente prima di aggiornarlo
        self._phase[idx] = float(value)
        self.energy.set_power(self.net_power)
        self._notify()

    @callback
    def _tick(self, _now: object) -> None:
        self._advance()
        self._notify()

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()
