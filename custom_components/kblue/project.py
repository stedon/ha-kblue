"""Lettura del progetto Kblue (file ``cns02.dat``). Nessuna dipendenza da Home Assistant.

``cns02.dat`` e' il file JSON che il Designer carica sul webserver in /resource.
Contiene tutto cio' che serve: master, oggetti, variabili di comando (C) e
indici di stato (S). Viene ridotto a un formato compatto prima di essere salvato.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

KEY_INPUT = 300
KEY_RELAY = 200
KEY_SHUTTER = 216
KEY_THERMOSTAT = 307
THERMOSTAT_STATE_SLOTS = (0, 1, 2, 6, 7, 10, 12)
KIND_INT32_INPUT = 10  # parametro P[0] degli ingressi di misura (I32)

SCHEMA_VERSION = 1

# Ordine dei segnali del multimetro trifase ETH (verificato per potenza,
# corrente e tensione; le energie sono dedotte dall'ordine del progetto).
METER_TEMPLATE: tuple[tuple[str, str], ...] = (
    ("power", "L1"), ("power", "L2"), ("power", "L3"),
    ("current", "L1"), ("current", "L2"), ("current", "L3"),
    ("voltage", "L1"), ("voltage", "L2"), ("voltage", "L3"),
    ("energy", "L1"), ("energy", "L2"), ("energy", "L3"), ("energy", "total"),
)  # fmt: skip
VERIFIED_QUANTITIES = {"power", "current", "voltage"}


class ProjectError(Exception):
    """Il file non e' un progetto Kblue valido."""


@dataclass(frozen=True, slots=True)
class MasterInfo:
    ip: str
    index: int
    crc: int
    version: str

    @property
    def label(self) -> str:
        return f"M{self.index:03d}"


@dataclass(frozen=True, slots=True)
class KObject:
    ixo: str
    key: int
    master: str
    cmd: tuple[int, ...]
    state: tuple[int, ...]
    name: str | None
    text_id: int
    param: int | None


@dataclass(frozen=True, slots=True)
class Measure:
    ixo: str
    master: str
    idx: int
    quantity: str
    phase: str

    @property
    def verified(self) -> bool:
        return self.quantity in VERIFIED_QUANTITIES


@dataclass(frozen=True, slots=True)
class Project:
    masters: tuple[MasterInfo, ...]
    objects: tuple[KObject, ...]

    def master(self, ip: str) -> MasterInfo:
        return next(m for m in self.masters if m.ip == ip)

    def by_key(self, key: int) -> list[KObject]:
        return [o for o in self.objects if o.key == key]

    @property
    def measures(self) -> list[Measure]:
        return detect_measures(self.objects)

    def state_indices(self, master: str) -> list[int]:
        """Indici di stato usati dalle entita' (da rileggere con VS1)."""
        idx: set[int] = set()
        for o in self.objects:
            if o.master != master:
                continue
            if o.key == KEY_RELAY and o.state:
                idx.add(o.state[0])
            elif o.key == KEY_SHUTTER and len(o.state) >= 2:
                idx.update(o.state[:2])
            elif o.key == KEY_THERMOSTAT and len(o.state) > 2 and o.state[2] >= 0:
                # on/off, stagione, temperatura, uscite, setpoint attivo, flag manuale
                idx.update(i for i in (o.state[j] for j in THERMOSTAT_STATE_SLOTS if j < len(o.state)) if i >= 0)
        idx.update(m.idx for m in self.measures if m.master == master)
        return sorted(idx)

    def slow_indices(self, master: str) -> list[int]:
        """Indici che il master non ritrasmette da solo (temperature, setpoint): rinfresco periodico."""
        idx: set[int] = set()
        for o in self.objects:
            if o.master == master and o.key == KEY_THERMOSTAT and len(o.state) > 2:
                idx.update(i for i in (o.state[2], o.state[10] if len(o.state) > 10 else -1) if i >= 0)
        return sorted(idx)  # temperatura e setpoint attivo

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Project:
        return cls(
            masters=tuple(
                MasterInfo(m["ip"], m["i"], m["crc"], m.get("ver", ""))
                for m in data["masters"]
            ),
            objects=tuple(
                KObject(
                    ixo=o["o"], key=o["k"], master=o["m"], cmd=tuple(o["c"]),
                    state=tuple(o["s"]), name=o.get("n"), text_id=o["t"], param=o.get("p"),
                )  # fmt: skip
                for o in data["objects"]
            ),
        )


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def compact_project(raw: bytes | str) -> dict[str, Any]:
    """Valida ``cns02.dat`` e ne estrae solo i dati necessari all'integrazione."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    start = text.find('{"root"')
    if start < 0:
        raise ProjectError("not_a_project")
    try:
        cfg, _ = json.JSONDecoder().raw_decode(text, start)
        masters = {m["ixm"]: m for m in cfg["MASTER"]}
        objects = cfg["OGGETTI"]
    except (ValueError, KeyError, TypeError) as err:
        raise ProjectError("not_a_project") from err
    if not masters:
        raise ProjectError("no_masters")

    names = {
        r["ixogm"]: r["nome"]
        for r in (cfg.get("comandiapi") or {}).get("RESOURCES", [])
        if r.get("nome")
    }
    out: list[dict[str, Any]] = []
    for o in objects:
        ixm = o.get("IXM") or []
        if not ixm or ixm[0] not in masters:
            continue
        key = o.get("key")
        cmd = [c for c in o.get("C", []) if isinstance(c, int) and c >= 0]
        state = [s for s in o.get("S", []) if isinstance(s, int)]  # -1 = non usato
        p0 = (o.get("P") or [None])[0]
        if key == KEY_RELAY:
            keep = bool(cmd) and bool(state)
        elif key == KEY_SHUTTER:
            keep = bool(cmd) and len(state) >= 2
        elif key == KEY_THERMOSTAT:
            keep = len(o.get("S", [])) >= 3 and o["S"][2] >= 0
            state = list(o["S"])  # conserva le posizioni (S[2] = temperatura)
            cmd = list(o.get("C", []))
        elif key == KEY_INPUT:
            keep = _as_int(p0) == KIND_INT32_INPUT and bool(state)
        else:
            keep = False
        if not keep:
            continue
        item: dict[str, Any] = {
            "o": o["ixo"], "k": key, "m": masters[ixm[0]]["ip"],
            "c": cmd, "s": state, "t": o.get("ixtesti", 0), "p": _as_int(p0),
        }  # fmt: skip
        if o["ixo"] in names:
            item["n"] = names[o["ixo"]]
        out.append(item)
    if not out:
        raise ProjectError("no_objects")
    return {
        "v": SCHEMA_VERSION,
        "masters": [
            {"ip": m["ip"], "i": m.get("indice", i + 1), "crc": m.get("crc", 0),
             "ver": m.get("versione", "")}
            for i, m in enumerate(masters.values())
        ],
        "objects": out,
    }  # fmt: skip


def detect_measures(objects: tuple[KObject, ...] | list[KObject]) -> list[Measure]:
    """Riconosce il multimetro trifase: serie consecutiva di >= 9 ingressi I32."""
    result: list[Measure] = []
    by_master: dict[str, list[KObject]] = {}
    for o in objects:
        if o.key == KEY_INPUT and o.param == KIND_INT32_INPUT:
            by_master.setdefault(o.master, []).append(o)
    for master, items in by_master.items():
        items.sort(key=lambda o: o.text_id)
        run: list[KObject] = []
        for o in [*items, None]:
            if o is not None and (not run or o.text_id == run[-1].text_id + 1):
                run.append(o)
                continue
            if len(run) >= 9:
                for obj, (quantity, phase) in zip(run, METER_TEMPLATE, strict=False):
                    result.append(Measure(obj.ixo, master, obj.state[0], quantity, phase))
            run = [o] if o is not None else []
    return result


_SPLIT = re.compile(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z])")


def prettify(name: str) -> str:
    """``LuceCamera5`` -> ``Luce Camera 5``."""
    return _SPLIT.sub(" ", name).strip()


def classify_relay(obj: KObject, override: str | None = None) -> str:
    """Un rele' con nome che inizia per 'Luce' e' una luce, altrimenti un interruttore."""
    if override in ("light", "switch", "dimmer"):
        return override
    return "light" if (obj.name or "").lower().startswith("luce") else "switch"
