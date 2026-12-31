<div align="center">

# Kblue ETHome for Home Assistant

**Control your Kblue home-automation system straight from the masters, bypassing the ETH-WEB webserver.**

![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.12%2B-41BDF5) ![IoT class](https://img.shields.io/badge/IoT%20class-local%20push-green) ![Version](https://img.shields.io/badge/version-0.5.4-blue) ![License](https://img.shields.io/badge/license-MIT-lightgrey)

English · [Italiano](README.md)

</div>

> ⚠️ **Unofficial project, no warranty.** Not affiliated with Kblue srl. It controls lights, shutters and heating: **do not use it for safety functions** (fire protection, alarms, frost protection) and use it at your own risk. Read the [legal notes](#legal-notes).

## Why
The ETH-WEB webserver is a single point of failure with extra latency and no native Home Assistant support. This integration talks **directly to the ETH-MY88 masters**: local, push-based, no cloud.

## Features
| Function | Entity | Status |
|---|---|---|
| Lights | `light` | ✅ verified |
| Other relays | `switch` | ✅ |
| Shutters | `cover` (open/close/stop) | ✅ verified, no position* |
| 3-phase meter: voltage, current, power | `sensor` | ✅ |
| Grid power and **energy imported / exported (kWh)** | `sensor` | ✅ ready for the Energy dashboard (integrated from power) |
| Meter hardware energy counters | `sensor` | 🧪 disabled by default |
| Thermoregulator temperatures | `sensor` | ✅ read-only, refreshed periodically |
| Forced state re-read | `button` (per master) | ✅ |
| Dimmable lights on push-button drivers | `light` with estimated brightness | 🧪 new, to be validated |
| Thermostats: temperature, manual setpoint, on/off, back to program | `climate` (one per zone) | 🧪 new, to be validated |
| Plant season (summer / winter / vacation), on all masters | `select` (a single one) | ✅ |

\* The master only pulses the motor relay for 1 s, so no position is available; state is inferred from a configurable travel time.

## Install
HACS → ⋮ → *Custom repositories* → this repo, category *Integration* → install → restart. Or copy `custom_components/kblue` into `config/custom_components/`. Then *Settings → Devices & services → Add → Kblue ETHome*.

## Setup: one file
The integration reads **`cns02.dat`** (`Designer/Default/resource/` in your ETHstudio project): the compiled project the Designer uploads to the webserver (masters, objects, command variables and state indices). Upload it, or download it via FTP from the webserver (default path `/resource/cns02.dat`, to be confirmed). No manual mapping; `obc01.dat`/`etp01.dat` are not needed.

> 🔒 `cns02.dat` may contain credentials (e.g. MQTT). Never post it publicly.

**Project changed?** Recompile in ETHstudio → integration ⋮ → **Reconfigure** → upload the new file. Entities are keyed on the project's object id, so **names, areas, entity ids and history are preserved**.

## Energy dashboard
With a 3-phase meter in the project, these sensors are created: **Energia prelevata** (grid consumption), **Energia immessa** (return to grid), **Potenza rete** (signed: + import, − export), plus unsigned import/export power and per-phase V/A/W. In *Settings → Dashboards → Energy → Electricity grid*, add *Energia prelevata* as consumption and *Energia immessa* as return. Net power is the sum of the 3 phases; energy is the time integral of power (held between updates, restored across restarts, paused when a master is unreachable). The sign can be inverted in *Options → General settings*. Hardware counters are exposed but disabled until validated.

## Thermostats
Each thermoregulated zone becomes a `climate` entity with temperature, active setpoint, on/off (`off` / `auto`), a **Program / Manual** mode (Manual starts from the current setpoint, so the temperature does not jump) and *set temperature* (starts manual mode, 0.5 °C steps, 5–30 °C). The integration reads the zone table from the master, changes only the manual setpoint and writes it back, like the webserver does. *Program* returns to the schedule. The **season** (summer, winter, vacation) is **one for the whole plant**: the *Season* select (device *Kblue ETHome*) writes it to every master, so it applies to all thermostats. If the masters disagree (e.g. one was changed from the webserver) the state is unknown and the `kblue_seasons` attribute shows each master's season. Add it to a dashboard or an area; the season of a zone's master is also a thermostat attribute (`kblue_season`). The `kblue_output_a/b` attributes show the two regulator outputs; which one is heating and which cooling is not known yet, so no HVAC action is shown. Weekly programs are decoded in the code but cannot be edited from Home Assistant yet.

## Push-button dimmable lights
Some LED drivers have no 0-10 V input: they only see a contact that mimics a push button. A short tap toggles, a long press changes brightness (direction flips at every press). There is no feedback, so **state and brightness are estimated**.

Under *Options → Rename objects* pick the relay that drives the contact and set the type to **Push-button dimmer light**, with your driver's timings: tap duration (0.3 s), tap/dim decision time (1 s), min-to-max time (4 s) and, optionally, a duration variable if the master has a monostable timer whose duration comes from a variable (the master then times the press, which is more precise and safe). From off, brightness is absolute (a long press always starts from minimum); the estimate is recalibrated at the end stops. With a simulated driver the error stays under 5 %. The `kblue.dimmer_hold` service holds the button for a given time.

## Names
Default names come from the project (`LuceCamera5` → *Luce Camera 5*). *Options → Rename objects* sets a name, type (light/switch) and shutter travel time; empty name restores the project one. Entity names, entity ids and areas can also be edited in the normal HA UI and survive updates.

## Updating the integration
Replace the files (or update via HACS) and restart. **Do not remove and re-add** the integration: entity identifiers are stable, so names, areas, dashboards and history are kept. Any future change to identifiers will ship with an automatic migration noted in the [changelog](CHANGELOG.md).

## Live state across VLANs
Masters announce state by **UDP broadcast on port 9000**, which does not cross VLANs. Without it, commands still work but state is *assumed*. Fix it with either a **VLAN interface on Home Assistant OS** or a **UDP broadcast relay** on your router (the master is identified from the payload, so source-IP rewriting is fine).

## Initial state and refresh
At startup (and whenever a master comes back after a reboot or outage) the integration asks the masters to resend **all states**, like the webserver does, so lights, shutters and temperatures start with real values instead of assumed ones. Some sensors, such as certain temperatures, are not resent by the master unless they change, so temperatures are requested again every **60 s** and everything every **15 min**. Both intervals can be changed (or disabled with `0`) under *Options → General settings*. Each master also has an **Update states** diagnostic button. This needs the UDP return path (see above).

## Protocol in brief
* Commands: TCP `master:11000`, `VW<n>=<v>`, ACK `0x06`. Lights `0/1`; shutters `1` close, `2` open, `3` stop.
* State: UDP broadcast `:9000`, 7-byte records `[type][index LE16][value LE32]`, on change, plus a heartbeat with firmware and project CRC.

## Troubleshooting
A stuck temperature: make sure UDP broadcasts arrive (the periodic refresh needs them) and that *Temperature refresh* is not 0; check the sensor attributes (`last_update_s_ago`, `events_received`) and enable `debug` logging for `custom_components.kblue`. Different project? Download the integration **diagnostics**: it lists UDP events not mapped to any entity.

## Roadmap
Editing thermostat programs, real energy counters, separate PyPI protocol library, dimmers/RGB/scenes.

Known limit: some plant functions stay with the webserver, e.g. the periodic renewal of *load control*; keep it powered if you use it.

## Legal notes

**No affiliation.** Independent project: not affiliated with, sponsored or endorsed by Kblue srl. "Kblue", "ETHome" and "ETHstudio" are trademarks of their respective owners, used only to indicate compatibility. The protocol was derived from the network traffic of an installation owned by the author, for interoperability. The repository contains no Kblue software, firmware or documentation.

**No warranty, no liability.** The software is provided "as is" (see [LICENSE](LICENSE)) and you use it at your own risk. To the extent permitted by law, the author is not liable for damage to people, property or the installation, nor for malfunctions, unexpected costs or consumption, or loss of data or warranty.

**What you should know before using it**
- **It controls real devices.** It switches lights, moves shutters, changes temperatures and the heating season. A mistake has real effects at home.
- **It is not a safety system.** Do not make fire protection, alarms, frost protection or anything that must always work depend on it: it can stop working without warning. Those functions need an independent system.
- **It writes to the masters.** It can change how your installation behaves. Keep a copy of your project and check the result.
- **Energy and power values are indicative**, not certified measurements: do not use them for billing.
- **Warranty and support.** Using it may not be covered by the manufacturer or installer: ask them first.
- **Your network is your responsibility.** The masters have no authentication: keep them on an isolated network.

By installing the integration you accept these conditions.

## License
[MIT](LICENSE). Copyright (c) 2026 stedon.
