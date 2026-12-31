"""Termostati Kblue: un'entita' ``climate`` per ogni zona termoregolata."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KblueConfigEntry
from .const import DOMAIN
from .entity import KblueEntity, object_override
from .project import KEY_THERMOSTAT, KObject
from .thermo import MAX_TEMP, MIN_TEMP, SEASONS, STEP, ThermoError, ThermoTable

PRESET_PROGRAM = "program"
PRESET_MANUAL = "manual"

# Posizioni nelle liste C (comandi) e S (stati) del termoregolatore, dal progetto:
C_ON, C_SEASON, C_AUTO = 0, 1, 2  # on/off, stagione (condivisa), ritorno in automatico
S_ON, S_SEASON, S_TEMP, S_OUT_A, S_OUT_B, S_SETPOINT, S_MANUAL = 0, 1, 2, 6, 7, 10, 12


def _slot(values: tuple[int, ...], pos: int) -> int | None:
    return values[pos] if pos < len(values) and values[pos] >= 0 else None


class KblueClimate(KblueEntity, ClimateEntity):
    """Una zona: temperatura, setpoint attivo, on/off e ritorno al programma.

    ``hvac_mode``: ``off`` o ``auto`` (acceso: segue il programma o il setpoint manuale).
    Caldo/freddo dipende dalla stagione del master (entita' *Stagione*), non dalla zona.
    """

    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.AUTO]
    _attr_preset_modes = [PRESET_PROGRAM, PRESET_MANUAL]
    _attr_target_temperature_step = STEP
    _attr_min_temp = MIN_TEMP
    _attr_max_temp = 30.0
    _attr_translation_key = "thermostat"
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, entry: KblueConfigEntry, obj: KObject) -> None:
        zone = obj.param if obj.param is not None else obj.text_id
        name = object_override(entry, obj.ixo).get("name") or f"Termostato zona {zone}"
        super().__init__(entry, obj.master, f"{obj.ixo}_climate", name)
        self._obj = obj
        self._table = obj.param
        self._idx = {
            "on": _slot(obj.state, S_ON),
            "season": _slot(obj.state, S_SEASON),
            "temp": _slot(obj.state, S_TEMP),
            "out_a": _slot(obj.state, S_OUT_A),
            "out_b": _slot(obj.state, S_OUT_B),
            "setpoint": _slot(obj.state, S_SETPOINT),
            "manual": _slot(obj.state, S_MANUAL),
        }
        self._cmd_on = _slot(obj.cmd, C_ON)
        self._cmd_auto = _slot(obj.cmd, C_AUTO)
        self._local: dict[str, Any] = {}  # valori assunti quando manca il ritorno UDP
        self._set_seq = 0  # richieste ravvicinate: conta solo l'ultima
        self._set_lock = asyncio.Lock()

    # --- valori -------------------------------------------------------------
    def _value(self, key: str) -> float | int | None:
        idx = self._idx[key]
        if idx is None:
            return None
        if key in self._local:
            return self._local[key]
        return self._hub.values.get((self._master, idx))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        for key, idx in self._idx.items():
            if idx is not None:
                self.async_on_remove(self._hub.subscribe(self._master, idx, self._handle_value))

    @callback
    def _handle_value(self, value: float | int) -> None:
        self._local.clear()  # un valore reale sostituisce quelli assunti
        self.async_write_ha_state()

    @property
    def native_current_temperature(self) -> float | None:
        value = self._value("temp")
        return value if isinstance(value, float) else None

    @property
    def native_target_temperature(self) -> float | None:
        value = self._value("setpoint")
        return value if isinstance(value, float) else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        on = self._value("on")
        if on is None:
            return None
        return HVACMode.AUTO if on else HVACMode.OFF

    @property
    def preset_mode(self) -> str | None:
        manual = self._value("manual")
        if manual is None:
            return None
        return PRESET_MANUAL if manual else PRESET_PROGRAM

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Uscite del termoregolatore (significato caldo/freddo da verificare sull'impianto)."""
        season = self._value("season")
        return {
            "kblue_season": SEASONS.get(int(season)) if season is not None else None,
            "kblue_table": self._table,
            "kblue_output_a": self._value("out_a"),
            "kblue_output_b": self._value("out_b"),
        }

    # --- comandi ------------------------------------------------------------
    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        if self._table is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_table")
        temp = round(float(temp) * 2) / 2  # mezzo grado
        if not MIN_TEMP <= temp <= self._attr_max_temp:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="temperature_out_of_range",
                translation_placeholders={"min": str(MIN_TEMP), "max": str(self._attr_max_temp)},
            )

        def modify(data: bytes) -> bytes:
            try:
                return ThermoTable(data).with_manual_setpoint(temp)
            except ThermoError as err:  # tabella inattesa: non scrivere nulla
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="unexpected_table",
                    translation_placeholders={"error": str(err)},
                ) from err

        self._set_seq += 1
        seq = self._set_seq
        async with self._set_lock:
            if seq != self._set_seq:  # una richiesta piu' recente e' gia' in coda: questa e' superata
                return
            await self._hub.async_update_table(self._master, self._table, modify)
            # il master conferma con un broadcast; senza ritorno UDP il valore resta assunto
            self._local.update(setpoint=float(temp), manual=1)
            self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if self._cmd_on is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_command")
        on = hvac_mode != HVACMode.OFF
        await self._hub.async_command(self._master, self._cmd_on, int(on))
        self._local["on"] = int(on)
        self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.AUTO)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode == PRESET_MANUAL:
            # manuale = setpoint manuale uguale a quello in uso, cosi' la temperatura non salta
            current = self.native_target_temperature
            if current is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="preset_manual"
                )
            await self.async_set_temperature(temperature=current)
            return
        if self._cmd_auto is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_command")
        await self._hub.async_command(self._master, self._cmd_auto, 0)  # torna al programma
        self._local["manual"] = 0
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        KblueClimate(entry, o)
        for o in entry.runtime_data.project.by_key(KEY_THERMOSTAT)
        if o.param is not None and len(o.state) > S_TEMP and o.state[S_TEMP] >= 0
    )
