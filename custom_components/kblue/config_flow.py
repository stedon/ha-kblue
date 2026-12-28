"""Config flow: il progetto si importa dal webserver (FTP) o da un solo file cns02.dat."""

from __future__ import annotations

import ftplib
import hashlib
import io
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from . import KblueConfigEntry
from .const import (
    CONF_FTP_HOST,
    CONF_FTP_PASSWORD,
    CONF_FTP_PATH,
    CONF_FTP_USER,
    CONF_PROJECT,
    CONF_SOURCE,
    DEFAULT_FEEDBACK_TIMEOUT,
    DEFAULT_FTP_PATH,
    DEFAULT_FULL_SYNC_INTERVAL,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_TRAVEL_TIME,
    DOMAIN,
    OPT_FEEDBACK_TIMEOUT,
    OPT_FULL_SYNC_INTERVAL,
    OPT_GRID_INVERT,
    OBJ_DIMMER_DECIDE,
    OBJ_DIMMER_DURATION_VAR,
    OBJ_DIMMER_RAMP,
    OBJ_DIMMER_TAP,
    OPT_OBJECTS,
    OPT_PRETTY_NAMES,
    OPT_REFRESH_INTERVAL,
    OPT_TRAVEL_TIME,
    OPT_UDP_PORT,
)
from .entity import display_name
from .project import (
    KEY_RELAY,
    KEY_SHUTTER,
    KEY_THERMOSTAT,
    Project,
    ProjectError,
    classify_relay,
    compact_project,
)
from .protocol import EVENT_PORT

DONE = "__done__"


def _fetch_ftp(host: str, user: str, password: str, path: str) -> bytes:
    """Scarica cns02.dat dal webserver (bloccante: da eseguire in executor)."""
    buf = io.BytesIO()
    with ftplib.FTP(timeout=10) as ftp:  # noqa: S321 - rete locale dell'impianto
        ftp.connect(host)
        ftp.login(user or "anonymous", password or "")
        ftp.retrbinary(f"RETR {path}", buf.write)
    return buf.getvalue()


def _read_upload(hass: HomeAssistant, file_id: str) -> bytes:
    with process_uploaded_file(hass, file_id) as path:
        return Path(path).read_bytes()


def _unique_id(project: dict[str, Any]) -> str:
    ips = ",".join(sorted(m["ip"] for m in project["masters"]))
    return hashlib.sha1(ips.encode()).hexdigest()[:12]  # noqa: S324


class KblueConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._project: dict[str, Any] | None = None
        self._source: dict[str, Any] = {}

    # --- scelta della sorgente ---------------------------------------------
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["ftp", "upload"])

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(step_id="reconfigure", menu_options=["ftp", "upload"])

    async def async_step_ftp(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                raw = await self.hass.async_add_executor_job(
                    _fetch_ftp,
                    user_input[CONF_FTP_HOST],
                    user_input.get(CONF_FTP_USER, ""),
                    user_input.get(CONF_FTP_PASSWORD, ""),
                    user_input[CONF_FTP_PATH],
                )
                self._source = {"type": "ftp", **user_input}
                return await self._finish(compact_project(raw))
            except ProjectError as err:
                errors["base"] = str(err)
            except (OSError, ftplib.Error):
                errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="ftp",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_FTP_HOST): str,
                    vol.Optional(CONF_FTP_USER): str,
                    vol.Optional(CONF_FTP_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                    vol.Required(CONF_FTP_PATH, default=DEFAULT_FTP_PATH): str,
                }
            ),
            errors=errors,
        )

    async def async_step_upload(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                raw = await self.hass.async_add_executor_job(
                    _read_upload, self.hass, user_input["file"]
                )
                self._source = {"type": "upload"}
                return await self._finish(compact_project(raw))
            except ProjectError as err:
                errors["base"] = str(err)
        return self.async_show_form(
            step_id="upload",
            data_schema=vol.Schema(
                {vol.Required("file"): selector.FileSelector(
                    selector.FileSelectorConfig(accept=".dat,application/octet-stream,*/*")
                )}
            ),
            errors=errors,
        )

    async def _finish(self, project: dict[str, Any]) -> ConfigFlowResult:
        if self.source == "reconfigure":
            entry = self._get_reconfigure_entry()
            await self.async_set_unique_id(_unique_id(project))
            self._abort_if_unique_id_mismatch(reason="different_project")
            return self.async_update_reload_and_abort(
                entry, data_updates={CONF_PROJECT: project, CONF_SOURCE: self._source}
            )
        await self.async_set_unique_id(_unique_id(project))
        self._abort_if_unique_id_configured()
        count = sum(1 for o in project["objects"] if o["k"] in (KEY_RELAY, KEY_SHUTTER))
        return self.async_create_entry(
            title=f"Kblue ({len(project['masters'])} master, {count} comandi)",
            data={CONF_PROJECT: project, CONF_SOURCE: self._source},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: KblueConfigEntry) -> KblueOptionsFlow:
        return KblueOptionsFlow()


class KblueOptionsFlow(OptionsFlowWithReload):
    """Nomi, tipo e tempi di corsa degli oggetti + parametri di rete."""

    def __init__(self) -> None:
        self._objects: dict[str, dict[str, Any]] | None = None
        self._selected: str | None = None

    @property
    def _entry(self) -> KblueConfigEntry:
        return self.config_entry  # type: ignore[return-value]

    def _opts(self) -> dict[str, Any]:
        return dict(self.config_entry.options)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["objects", "settings"])

    # --- parametri generali --------------------------------------------------
    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={**self._opts(), **user_input})
        o = self.config_entry.options
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        OPT_TRAVEL_TIME, default=o.get(OPT_TRAVEL_TIME, DEFAULT_TRAVEL_TIME)
                    ): vol.All(vol.Coerce(int), vol.Range(min=3, max=300)),
                    vol.Required(
                        OPT_PRETTY_NAMES, default=o.get(OPT_PRETTY_NAMES, True)
                    ): bool,
                    vol.Required(OPT_GRID_INVERT, default=o.get(OPT_GRID_INVERT, False)): bool,
                    vol.Required(
                        OPT_REFRESH_INTERVAL,
                        default=o.get(OPT_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=0, max=3600)),
                    vol.Required(
                        OPT_FULL_SYNC_INTERVAL,
                        default=o.get(OPT_FULL_SYNC_INTERVAL, DEFAULT_FULL_SYNC_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=0, max=86400)),
                    vol.Required(
                        OPT_FEEDBACK_TIMEOUT,
                        default=o.get(OPT_FEEDBACK_TIMEOUT, DEFAULT_FEEDBACK_TIMEOUT),
                    ): vol.All(vol.Coerce(int), vol.Range(min=30, max=900)),
                    vol.Required(OPT_UDP_PORT, default=o.get(OPT_UDP_PORT, EVENT_PORT)): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                }
            ),
        )

    # --- rinomina oggetti ----------------------------------------------------
    def _editable(self) -> dict[str, tuple[Any, str]]:
        project: Project = self._entry.runtime_data.project
        items: dict[str, tuple[Any, str]] = {}
        for obj in project.objects:
            if obj.key == KEY_RELAY:
                kind = classify_relay(obj, self._objects_ovr(obj.ixo).get("platform"))
            elif obj.key == KEY_SHUTTER:
                kind = "cover"
            elif obj.key == KEY_THERMOSTAT:
                kind = "sensor"
            else:
                continue
            items[obj.ixo] = (obj, kind)
        return items

    def _objects_ovr(self, ixo: str) -> dict[str, Any]:
        src = self._objects if self._objects is not None else self._entry.options.get(OPT_OBJECTS, {})
        return src.get(ixo, {})

    async def async_step_objects(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self._objects is None:
            self._objects = {k: dict(v) for k, v in self._entry.options.get(OPT_OBJECTS, {}).items()}
        if user_input is not None:
            choice = user_input["object"]
            if choice == DONE:
                return self.async_create_entry(data={**self._opts(), OPT_OBJECTS: self._objects})
            self._selected = choice
            return await self.async_step_edit()
        options = [selector.SelectOptionDict(value=DONE, label="✔ Salva e chiudi")]
        for ixo, (obj, kind) in self._editable().items():
            label = display_name(self._entry, obj, kind.capitalize())
            mark = "✎ " if self._objects.get(ixo, {}).get("name") else ""
            options.append(
                selector.SelectOptionDict(value=ixo, label=f"{mark}{label} ({kind}, {obj.master})")
            )
        return self.async_show_form(
            step_id="objects",
            data_schema=vol.Schema(
                {
                    vol.Required("object", default=DONE): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options, mode=selector.SelectSelectorMode.DROPDOWN
                        )
                    )
                }
            ),
        )

    async def async_step_edit(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._selected is not None and self._objects is not None
        obj, kind = self._editable()[self._selected]
        if user_input is not None:
            data = {k: v for k, v in user_input.items() if v not in ("", None)}
            if data:
                self._objects[self._selected] = data
            else:
                self._objects.pop(self._selected, None)  # ripristina il nome originale
            return await self.async_step_objects()
        ovr = self._objects.get(self._selected, {})
        schema: dict[Any, Any] = {
            vol.Optional("name", description={"suggested_value": ovr.get("name", "")}): str
        }
        if obj.key == KEY_RELAY:
            schema[vol.Optional("platform", default=kind)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["light", "switch", "dimmer"],
                    translation_key="platform",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        if obj.key == KEY_RELAY:
            for key, lo, hi, kind_ in (
                (OBJ_DIMMER_TAP, 0.1, 0.9, float),
                (OBJ_DIMMER_DECIDE, 0.5, 5.0, float),
                (OBJ_DIMMER_RAMP, 1.0, 60.0, float),
                (OBJ_DIMMER_DURATION_VAR, 0, 65535, int),
            ):
                schema[vol.Optional(key, description={"suggested_value": ovr.get(key)})] = vol.All(
                    vol.Coerce(kind_), vol.Range(min=lo, max=hi)
                )
        if obj.key == KEY_SHUTTER:
            schema[
                vol.Optional("travel_time", description={"suggested_value": ovr.get("travel_time")})
            ] = vol.All(vol.Coerce(int), vol.Range(min=3, max=300))
        return self.async_show_form(
            step_id="edit",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "original": obj.name or "—",
                "master": obj.master,
                "command": str(obj.cmd[0]) if obj.cmd and obj.cmd[0] >= 0 else "—",
            },
        )
