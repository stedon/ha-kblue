"""Modello di una luce dimmerabile con driver "a pulsante" (senza retroazione).

Il driver riceve solo un contatto che simula la pressione di un pulsante:

* pressione **breve** (sotto ``decide_s``): accende/spegne; alla riaccensione torna
  l'ultimo livello;
* pressione **lunga**: dopo ``decide_s`` la luminosita' varia, da minimo a massimo in
  ``ramp_s``; il verso si inverte a ogni pressione lunga (anche dopo un fine corsa);
  da spento, la pressione lunga parte sempre dal minimo e sale.

Poiche' non c'e' retroazione, il livello e' una *stima*: e' esatto dopo una pressione
dallo spento o una corsa fino al fine corsa, e deriva un po' con i passi intermedi.
Il livello va da 0 (minimo, acceso) a 100 (massimo).
"""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Step:
    """Una pressione: ``tap`` (commuta) o ``hold`` (tenuto premuto ``seconds``)."""

    kind: str
    seconds: float


@dataclass
class PushDimmer:
    tap_s: float = 0.3  # durata del tocco breve
    decide_s: float = 1.0  # tempo con cui il driver decide tra commutazione e dimmerazione
    ramp_s: float = 4.0  # da minimo a massimo, escluso il tempo di decisione
    guard_s: float = 0.05  # margine oltre decide_s, per cadere con certezza nella dimmerazione
    full_extra_s: float = 0.5  # margine per arrivare con certezza al fine corsa
    resolution_s: float = 0.1  # risoluzione del timer del master

    on: bool | None = None
    level: float | None = None  # 0..100, stima
    next_dir: int | None = None  # +1 sale, -1 scende alla prossima pressione lunga

    # --- utilita' ---------------------------------------------------------
    @property
    def rate(self) -> float:
        """Punti percentuali al secondo."""
        return 100.0 / self.ramp_s

    @property
    def resolution_pct(self) -> float:
        return self.resolution_s * self.rate

    def _hold(self, move_s: float) -> Step:
        total = self.decide_s + self.guard_s + max(move_s, 0.0)
        steps = round(total / self.resolution_s + 0.4999)  # per eccesso: mai sotto la soglia
        return Step("hold", round(steps * self.resolution_s, 3))

    def _tap(self) -> Step:
        return Step("tap", self.tap_s)

    # --- effetto di una pressione sul modello ----------------------------------
    def apply(self, step: Step) -> None:
        if step.kind == "tap" or step.seconds < self.decide_s:
            self.on = True if self.on is None else not self.on
            return
        move = (step.seconds - self.decide_s) * self.rate
        if self.on is not True:  # dallo spento: parte dal minimo e sale
            self.on = True
            self.level = min(100.0, move)
            self.next_dir = -1
            return
        if self.level is None or self.next_dir is None:
            self.next_dir = -(self.next_dir or 1)
            return
        self.level = min(100.0, max(0.0, self.level + self.next_dir * move))
        self.next_dir = -self.next_dir

    # --- pianificazione --------------------------------------------------------
    def plan_off(self) -> list[Step]:
        return [] if self.on is False else [self._tap()]

    def plan_on(self) -> list[Step]:
        """Accensione semplice: un tocco riporta l'ultimo livello."""
        return [] if self.on is True else [self._tap()]

    def plan_level(self, target: float) -> list[Step]:
        """Passi per portare la luce al livello ``target`` (0..100)."""
        target = min(100.0, max(0.0, target))
        sim = copy(self)
        steps: list[Step] = []

        def do(step: Step) -> None:
            steps.append(step)
            sim.apply(step)

        def move_for(pct: float, *, to_limit: bool) -> float:
            if to_limit:  # corsa completa: arriva sempre al fine corsa e ricalibra la stima
                return self.ramp_s + self.full_extra_s
            return abs(pct) / 100.0 * self.ramp_s

        if sim.on is not True:  # dallo spento il livello e' assoluto
            do(self._hold(move_for(target, to_limit=target >= 100.0)))
            return steps
        if sim.level is None or sim.next_dir is None:
            # livello ignoto: si passa dallo spento, dove il riferimento e' certo
            do(self._tap())
            do(self._hold(move_for(target, to_limit=target >= 100.0)))
            return steps

        for _ in range(2):  # al piu' un cambio di verso e il movimento
            at_limit = target >= 100.0 or target <= 0.0
            delta = target - (sim.level if sim.level is not None else 0.0)
            if at_limit:
                want = 1 if target >= 100.0 else -1
                if (want == 1 and sim.level >= 100.0) or (want == -1 and sim.level <= 0.0):
                    break  # gia' al fine corsa richiesto
            else:
                if abs(delta) < self.resolution_pct:
                    break
                want = 1 if delta > 0 else -1
            if sim.next_dir == want:
                do(self._hold(move_for(delta, to_limit=at_limit)))
                break
            do(self._hold(0.0))  # pressione lunga minima: inverte il verso
        return steps


def brightness_to_level(brightness: int) -> float:
    """Luminosita' di Home Assistant (1..255) -> livello 0..100."""
    return (min(255, max(1, brightness)) - 1) / 254.0 * 100.0


def level_to_brightness(level: float) -> int:
    return round(1 + min(100.0, max(0.0, level)) / 100.0 * 254.0)
