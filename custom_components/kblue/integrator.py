"""Integrazione della potenza di rete in energia prelevata/immessa. Senza dipendenze da HA.

Convenzione: potenza netta positiva = prelievo dalla rete, negativa = immissione
(es. produzione fotovoltaica in eccesso). La potenza e' mantenuta costante
(sample & hold) fino alla variazione successiva: il master trasmette solo i cambi.
"""

from __future__ import annotations

MAX_GAP_S = 120.0  # al massimo 2 minuti integrati senza nuovi aggiornamenti dell'orologio


class NetEnergy:
    def __init__(self, import_kwh: float = 0.0, export_kwh: float = 0.0) -> None:
        self.import_wh = import_kwh * 1000.0
        self.export_wh = export_kwh * 1000.0
        self._power: float | None = None
        self._last: float | None = None

    @property
    def import_kwh(self) -> float:
        return self.import_wh / 1000.0

    @property
    def export_kwh(self) -> float:
        return self.export_wh / 1000.0

    def advance(self, now: float, active: bool) -> None:
        """Integra la potenza corrente fino a ``now``.

        ``active`` False (nessun ritorno dal master): non si integra e si riparte
        dall'istante successivo, per non inventare energia durante i buchi.
        """
        if not active:
            self._last = None
            return
        if self._last is not None and self._power is not None:
            dt = min(max(now - self._last, 0.0), MAX_GAP_S)
            wh = self._power * dt / 3600.0
            if wh >= 0:
                self.import_wh += wh
            else:
                self.export_wh += -wh
        self._last = now

    def set_power(self, power_w: float | None) -> None:
        self._power = power_w

    def restore(self, import_kwh: float | None, export_kwh: float | None) -> None:
        """Ripristina i totali salvati (solo se non gia' maggiori)."""
        if import_kwh is not None:
            self.import_wh = max(self.import_wh, import_kwh * 1000.0)
        if export_kwh is not None:
            self.export_wh = max(self.export_wh, export_kwh * 1000.0)
