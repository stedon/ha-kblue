"""Sensori Kblue: multimetro trifase e temperature dei termoregolatori (sola lettura)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KblueConfigEntry
from .const import OPT_GRID_INVERT
from .entity import KblueEntity, object_override
from .grid import GridMeter
from .project import KEY_THERMOSTAT, KObject, Measure


@dataclass(frozen=True, slots=True)
class QuantitySpec:
    label: str
    device_class: SensorDeviceClass
    unit: str
    scale: float
    state_class: SensorStateClass
    precision: int


_LOGGER = logging.getLogger(__name__)

QUANTITIES = {
    "power": QuantitySpec("Potenza", SensorDeviceClass.POWER, UnitOfPower.WATT, 1,
                          SensorStateClass.MEASUREMENT, 0),
    "current": QuantitySpec("Corrente", SensorDeviceClass.CURRENT,
                            UnitOfElectricCurrent.AMPERE, 0.001,
                            SensorStateClass.MEASUREMENT, 2),
    "voltage": QuantitySpec("Tensione", SensorDeviceClass.VOLTAGE,
                            UnitOfElectricPotential.VOLT, 1,
                            SensorStateClass.MEASUREMENT, 0),
    # Unita' del progetto: 100 Wh. Non ancora osservata nelle catture.
    "energy": QuantitySpec("Contatore energia", SensorDeviceClass.ENERGY,
                           UnitOfEnergy.KILO_WATT_HOUR, 0.1, SensorStateClass.TOTAL, 1),
}  # fmt: skip


class KblueSensor(KblueEntity, SensorEntity):
    """Sensore numerico alimentato dal broadcast UDP."""

    def __init__(self, entry: KblueConfigEntry, master: str, uid: str, name: str, idx: int) -> None:
        super().__init__(entry, master, uid, name)
        self._idx = idx
        self._raw: float | int | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._raw = self._hub.values.get((self._master, self._idx))
        self.async_on_remove(self._hub.subscribe(self._master, self._idx, self._handle_value))

    @callback
    def _handle_value(self, value: float | int) -> None:
        self._raw = value
        self.async_write_ha_state()

    @property
    def assumed_state(self) -> bool:  # i sensori non hanno stato "assunto"
        return False


class KblueMeasure(KblueSensor):
    def __init__(self, entry: KblueConfigEntry, m: Measure) -> None:
        self._spec = QUANTITIES[m.quantity]
        phase = "totale" if m.phase == "total" else m.phase
        super().__init__(entry, m.master, m.ixo, f"{self._spec.label} {phase}", m.idx)
        self._attr_device_class = self._spec.device_class
        self._attr_native_unit_of_measurement = self._spec.unit
        self._attr_state_class = self._spec.state_class
        self._attr_suggested_display_precision = self._spec.precision
        # Dati non verificati (energia) restano nascosti finche' l'utente li abilita.
        self._attr_entity_registry_enabled_default = m.verified

    @property
    def native_value(self) -> float | None:
        return None if self._raw is None else round(self._raw * self._spec.scale, 4)


class KblueTemperature(KblueSensor):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, entry: KblueConfigEntry, obj: KObject) -> None:
        zone = obj.param if obj.param is not None else obj.text_id
        name = object_override(entry, obj.ixo).get("name") or f"Temperatura zona {zone}"
        super().__init__(entry, obj.master, f"{obj.ixo}_temperature", name, obj.state[2])
        self._warned = False

    @property
    def native_value(self) -> float | None:
        return self._raw if isinstance(self._raw, float) else None

    @callback
    def _handle_value(self, value: float | int) -> None:
        # Accetta solo i float: alcuni indici trasportano interi non di temperatura.
        if isinstance(value, float):
            super()._handle_value(value)
        elif not self._warned:
            self._warned = True
            _LOGGER.warning(
                "%s: valore non float (%r) su indice %s ignorato", self.name, value, self._idx
            )

    @property
    def extra_state_attributes(self) -> dict[str, float | int | None]:
        """Diagnostica: quando e come il master ha trasmesso l'ultimo valore."""
        last = self._hub.last_event.get((self._master, self._idx))
        if last is None:
            return {"kblue_index": self._idx, "last_update_s_ago": None, "events_received": 0}
        return {
            "kblue_index": self._idx,
            "last_kind": last[0],
            "last_update_s_ago": round(time.monotonic() - last[2]),
            "events_received": last[3],
        }


class KblueGridPower(KblueEntity, SensorEntity):
    """Potenza di rete: positiva = prelievo, negativa = immissione."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, entry: KblueConfigEntry, meter: GridMeter, kind: str) -> None:
        names = {"net": "Potenza rete", "import": "Potenza prelevata", "export": "Potenza immessa"}
        super().__init__(entry, meter.master, f"{meter.master}_grid_power_{kind}", names[kind])
        self._meter = meter
        self._kind = kind

    @property
    def assumed_state(self) -> bool:
        return False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._meter.add_listener(self._write))

    @property
    def native_value(self) -> float | None:
        p = self._meter.net_power
        if p is None:
            return None
        if self._kind == "net":
            return round(p, 1)
        return round(max(p, 0.0) if self._kind == "import" else max(-p, 0.0), 1)


class KblueGridEnergy(KblueEntity, RestoreSensor):
    """Energia prelevata/immessa (kWh) integrata dalla potenza di rete."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 3

    def __init__(self, entry: KblueConfigEntry, meter: GridMeter, kind: str) -> None:
        names = {"import": "Energia prelevata", "export": "Energia immessa"}
        super().__init__(entry, meter.master, f"{meter.master}_grid_energy_{kind}", names[kind])
        self._meter = meter
        self._kind = kind

    @property
    def assumed_state(self) -> bool:
        return False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) and last.native_value is not None:
            try:
                value = float(last.native_value)
            except (TypeError, ValueError):
                value = None
            if value is not None:
                if self._kind == "import":
                    self._meter.energy.restore(value, None)
                else:
                    self._meter.energy.restore(None, value)
        self.async_on_remove(self._meter.add_listener(self._write))

    @property
    def native_value(self) -> float:
        e = self._meter.energy
        return round(e.import_kwh if self._kind == "import" else e.export_kwh, 4)

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return {"source": "integrazione della potenza di rete (campionamento a gradino)"}


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    project = entry.runtime_data.project
    entities: list[KblueSensor] = [KblueMeasure(entry, m) for m in project.measures]
    entities += [
        KblueTemperature(entry, o)
        for o in project.by_key(KEY_THERMOSTAT)
        if len(o.state) > 2 and o.state[2] >= 0
    ]
    # Potenza/energia di rete (scheda Energia): un set per ogni multimetro riconosciuto
    by_master: dict[str, list[int]] = {}
    for m in sorted(project.measures, key=lambda m: m.phase):
        if m.quantity == "power" and m.phase != "total":
            by_master.setdefault(m.master, []).append(m.idx)
    for master, idxs in by_master.items():
        if len(idxs) != 3:
            continue
        meter = GridMeter(
            hass, entry.runtime_data.hub, master, idxs, entry.options.get(OPT_GRID_INVERT, False)
        )
        entry.async_on_unload(meter.start())
        entities += [KblueGridPower(entry, meter, k) for k in ("net", "import", "export")]
        entities += [KblueGridEnergy(entry, meter, k) for k in ("import", "export")]
    async_add_entities(entities)

