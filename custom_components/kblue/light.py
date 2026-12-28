"""Luci Kblue (rele' con nome che inizia per 'Luce')."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import voluptuous as vol
from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import KblueConfigEntry
from .const import (
    DOMAIN,
    OBJ_DIMMER_DECIDE,
    OBJ_DIMMER_DURATION_VAR,
    OBJ_DIMMER_RAMP,
    OBJ_DIMMER_TAP,
)
from .entity import KblueEntity, display_name, object_override
from .project import KEY_RELAY, KObject, classify_relay
from .pushdimmer import PushDimmer, Step, brightness_to_level, level_to_brightness

GAP_S = 0.6  # pausa tra una pressione e la successiva (il driver deve vedere il rilascio)


class KblueRelayEntity(KblueEntity, RestoreEntity):
    """Rele' on/off con stato dal broadcast UDP e ripristino all'avvio."""

    def __init__(self, entry: KblueConfigEntry, obj: KObject) -> None:
        super().__init__(entry, obj.master, obj.ixo, display_name(entry, obj, "Luce"))
        self._obj = obj
        self._is_on: bool | None = None

    @property
    def is_on(self) -> bool | None:
        return self._is_on

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state in ("on", "off"):
            self._is_on = last.state == "on"
        if (value := self._hub.values.get((self._master, self._obj.state[0]))) is not None:
            self._is_on = bool(value)
        self.async_on_remove(
            self._hub.subscribe(self._master, self._obj.state[0], self._handle_value)
        )

    @callback
    def _handle_value(self, value: float | int) -> None:
        self._is_on = bool(value)
        self.async_write_ha_state()

    async def _set(self, on: bool) -> None:
        await self._hub.async_command(self._master, self._obj.cmd[0], int(on))
        self._is_on = on  # stato assunto; il broadcast lo confermera'
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class KblueLight(KblueRelayEntity, LightEntity):
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    async def async_hold(self, seconds: float) -> None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_dimmer"
        )


class KblueDimmer(KblueEntity, RestoreEntity, LightEntity):
    """Luce con driver "a pulsante": il master simula la pressione del pulsante.

    Non c'e' retroazione: stato e luminosita' sono stimati (vedi ``pushdimmer``).
    """

    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, entry: KblueConfigEntry, obj: KObject) -> None:
        super().__init__(entry, obj.master, obj.ixo, display_name(entry, obj, "Luce"))
        self._obj = obj
        ovr = object_override(entry, obj.ixo)
        self._model = PushDimmer(
            tap_s=float(ovr.get(OBJ_DIMMER_TAP) or 0.3),
            decide_s=float(ovr.get(OBJ_DIMMER_DECIDE) or 1.0),
            ramp_s=float(ovr.get(OBJ_DIMMER_RAMP) or 4.0),
        )
        self._duration_var: int | None = ovr.get(OBJ_DIMMER_DURATION_VAR) or None
        self._lock = asyncio.Lock()

    @property
    def assumed_state(self) -> bool:
        return True  # il driver non restituisce nulla

    @property
    def is_on(self) -> bool | None:
        return self._model.on

    @property
    def brightness(self) -> int | None:
        if self._model.on and self._model.level is not None:
            return level_to_brightness(self._model.level)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        m = self._model
        return {
            "kblue_level_estimate": None if m.level is None else round(m.level, 1),
            "kblue_next_dim_direction": {1: "up", -1: "down"}.get(m.next_dir),
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if last := await self.async_get_last_state():
            if last.state in ("on", "off"):
                self._model.on = last.state == "on"
            attrs = last.attributes
            if (lv := attrs.get("kblue_level_estimate")) is not None:
                self._model.level = float(lv)
            self._model.next_dir = {"up": 1, "down": -1}.get(attrs.get("kblue_next_dim_direction"))

    # --- esecuzione delle pressioni ----------------------------------------
    async def _press(self, seconds: float) -> None:
        """Tiene premuto il contatto per ``seconds`` e lo rilascia sempre."""
        hub, master, cmd = self._hub, self._master, self._obj.cmd[0]
        if self._duration_var is not None:
            # il master tiene il contatto per la durata scritta (timer monostabile)
            await hub.async_command(master, self._duration_var, round(seconds * 10))
        await hub.async_command(master, cmd, 1)
        try:
            await asyncio.sleep(seconds + (0.1 if self._duration_var is not None else 0))
        finally:
            # rilascio (e riarmo del timer): protetto dalla cancellazione
            with contextlib.suppress(HomeAssistantError):
                await asyncio.shield(hub.async_command(master, cmd, 0))

    async def _run(self, steps: list[Step]) -> None:
        for n, step in enumerate(steps):
            if n:
                await asyncio.sleep(GAP_S)
            try:
                await self._press(step.seconds)
            except (asyncio.CancelledError, HomeAssistantError):
                # pressione interrotta o fallita: l'effetto sul driver e' incerto, la stima
                # del livello non e' piu' affidabile (si ricalibra dallo spento)
                self._model.level = None
                self._model.next_dir = None
                self.async_write_ha_state()
                raise
            self._model.apply(step)
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        async with self._lock:
            if ATTR_BRIGHTNESS in kwargs:
                steps = self._model.plan_level(brightness_to_level(kwargs[ATTR_BRIGHTNESS]))
            else:
                steps = self._model.plan_on()
            await self._run(steps)

    async def async_turn_off(self, **kwargs: Any) -> None:
        async with self._lock:
            await self._run(self._model.plan_off())

    async def async_hold(self, seconds: float) -> None:
        """Servizio ``kblue.dimmer_hold``: tiene premuto il pulsante per ``seconds``."""
        async with self._lock:
            await self._run([Step("hold", float(seconds))])


async def async_setup_entry(
    hass: HomeAssistant, entry: KblueConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    entities: list[LightEntity] = []
    for obj in entry.runtime_data.project.by_key(KEY_RELAY):
        kind = classify_relay(obj, object_override(entry, obj.ixo).get("platform"))
        if kind == "light":
            entities.append(KblueLight(entry, obj))
        elif kind == "dimmer":
            entities.append(KblueDimmer(entry, obj))
    async_add_entities(entities)
    entity_platform.async_get_current_platform().async_register_entity_service(
        "dimmer_hold",
        {vol.Required("seconds"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=30))},
        "async_hold",
    )
