"""Sensori Kblue: multimetro trifase e temperature dei termoregolatori (sola lettura)."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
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
from .entity import KblueEntity, object_override
from .project import KEY_THERMOSTAT, KObject, Measure


@dataclass(frozen=True, slots=True)
class QuantitySpec:
    label: str
    device_class: SensorDeviceClass
    unit: str
    scale: float
    state_class: SensorStateClass
    precision: int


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
    "energy": QuantitySpec("Energia", SensorDeviceClass.ENERGY, UnitOfEnergy.KILO_WATT_HOUR,
                           0.1, SensorStateClass.TOTAL_INCREASING, 1),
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

    @property
    def native_value(self) -> float | None:
        return self._raw if isinstance(self._raw, float) else None

    @callback
    def _handle_value(self, value: float | int) -> None:
        # Accetta solo i float: alcuni indici trasportano interi non di temperatura.
        if isinstance(value, float):
            super()._handle_value(value)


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
    async_add_entities(entities)

