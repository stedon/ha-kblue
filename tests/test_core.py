"""Test senza Home Assistant: protocollo e lettura progetto.

    python tests/test_core.py          (oppure: pytest tests)
Il test sul progetto reale gira solo se ../Designer/Default/resource/cns02.dat esiste.
"""

import asyncio
import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "kblue"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, PKG / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


integrator = _load("integrator")
protocol = _load("protocol")
project = _load("project")
pushdimmer = _load("pushdimmer")
thermo = _load("thermo")


def test_encode_command():
    assert protocol.encode_command(261, 1) == b"VW261=1"


def test_parse_events_from_capture():
    # frame reali delle catture
    int_ev = protocol.parse_frame(bytes.fromhex("53c0a80064c002040a5d00e4000000"))
    assert int_ev == [protocol.Event("192.168.0.100", 10, 93, 228)]
    flt = protocol.parse_frame(bytes.fromhex("53c0a80064c3010409580000009041"))
    assert flt == [protocol.Event("192.168.0.100", 9, 88, 18.0)]
    multi = protocol.parse_frame(
        bytes.fromhex("53c0a80064c8010409620004010000" "0a6300d2000000" "098700" "3d0a573e" "098c00b81e853e")
    )
    assert [e.idx for e in multi] == [98, 99, 135, 140]


def test_parse_heartbeat():
    hb = protocol.parse_frame(
        bytes.fromhex("53c0a80064c501060000000000004d5930392e32312e34345e61313300000300110c1a130e0004")
    )
    assert hb == protocol.Heartbeat("192.168.0.100", "MY09.21.44", 24926)


def test_garbage_ignored():
    assert protocol.parse_frame(b"") is None
    assert protocol.parse_frame(b'{"cmd":800}' + b"\x00" * 70) is None


def test_prettify():
    assert project.prettify("LuceCamera5") == "Luce Camera 5"
    assert project.prettify("ScuriBagnoScala") == "Scuri Bagno Scala"


def test_net_energy():
    e = integrator.NetEnergy()
    e.advance(0, True)
    e.set_power(1000.0)  # prelievo 1 kW
    e.advance(100, True)
    e.advance(200, True)
    assert round(e.import_wh, 3) == round(1000 * 200 / 3600, 3) and e.export_wh == 0
    e.set_power(-500.0)  # immissione 0,5 kW
    e.advance(300, True)
    assert round(e.export_wh, 3) == round(500 * 100 / 3600, 3)
    before = (e.import_wh, e.export_wh)
    e.advance(5000, False)  # niente ritorno dal master: non integra
    e.advance(5100, True)  # riparte dal nuovo istante
    assert (e.import_wh, e.export_wh) == before
    e.advance(5100 + 10_000, True)  # buco lungo: massimo MAX_GAP_S
    assert round(e.export_wh - before[1], 3) == round(500 * integrator.MAX_GAP_S / 3600, 3)
    e.restore(10.0, 2.0)
    assert e.import_kwh >= 10.0 and e.export_kwh >= 2.0


def test_real_project():
    path = ROOT.parent / "Designer" / "Default" / "resource" / "cns02.dat"
    if not path.exists():
        return
    data = project.compact_project(path.read_bytes())
    json.dumps(data)  # serializzabile nel config entry
    p = project.Project.from_dict(data)
    assert {m.ip for m in p.masters} == {"192.168.0.100", "192.168.0.101"}
    lights = [o for o in p.by_key(200) if project.classify_relay(o) == "light"]
    assert len(p.by_key(200)) == 29 and len(lights) == 29
    assert len(p.by_key(216)) == 13 and len(p.by_key(307)) == 9
    cam5 = next(o for o in p.objects if o.name == "LuceCamera5")
    assert (cam5.master, cam5.cmd, cam5.state) == ("192.168.0.100", (309,), (60,))
    scuro = next(o for o in p.objects if o.name == "ScuriCam5")
    assert scuro.cmd == (261,) and scuro.state[:2] == (52, 53)
    ms = {(m.quantity, m.phase): m.idx for m in p.measures}
    assert ms[("voltage", "L1")] == 92 and ms[("current", "L1")] == 95 and ms[("power", "L1")] == 98
    assert ms[("energy", "total")] == 102 and len(ms) == 13
    print("progetto reale:", len(p.objects), "oggetti,", len(ms), "misure,", len(data["objects"]), "salvati")


def test_encode_sync():
    # stesso formato del webserver nelle catture
    assert protocol.encode_sync([0, 1, 2, 259, 3]) == [b"VS10,1,2,259,3"]
    assert protocol.encode_sync([1, 2, 3, 4, 5, 6, 2]) == [b"VS11,2,3,4,5", b"VS16"]
    assert protocol.encode_sync([]) == []
    assert protocol.encode_sync([-1, 70000]) == []


def _sv_reply(fw="MY09.21.44", serial="27553738458529752728", crc=34718):
    return fw.encode().ljust(16, b"\x00") + serial.encode() + crc.to_bytes(2, "little") + bytes(60)


def test_parse_version():
    info = protocol.parse_version(_sv_reply())
    assert (info.firmware, info.serial, info.crc) == ("MY09.21.44", "27553738458529752728", 34718)
    assert len(_sv_reply()) == protocol.SV_REPLY_SIZE
    assert protocol.parse_version(b"short") is None


def test_network_exchange():
    """Finto master su una porta locale: ACK, rifiuto, SV a pezzi, nessuna risposta."""
    received: list[bytes] = []

    async def handler(reader, writer):
        data = await reader.read(64)
        received.append(data)
        if data == b"SV":
            reply = _sv_reply()
            writer.write(reply[:10])
            await writer.drain()
            await asyncio.sleep(0.05)
            writer.write(reply[10:])
        elif data == b"VW1=9":
            writer.write(b"\x15")  # NAK
        elif data != b"SILENT":
            writer.write(b"\x06")
        await writer.drain()
        if data != b"SILENT":
            writer.close()

    async def run():
        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            await protocol.send_command("127.0.0.1", 261, 1, port=port)
            await protocol.send_raw("127.0.0.1", b"VS10,1,2,259,3", port=port)
            info = await protocol.query_version("127.0.0.1", port=port)
            assert info.firmware == "MY09.21.44" and info.crc == 34718
            for coro, exc in (
                (protocol.send_command("127.0.0.1", 1, 9, port=port), protocol.KblueRejectedError),
                (protocol.send_raw("127.0.0.1", b"SILENT", port=port, timeout=0.3), protocol.KblueConnectionError),
                (protocol.send_command("127.0.0.1", 1, 1, port=1, timeout=0.5), protocol.KblueConnectionError),
            ):
                try:
                    await coro
                except exc:
                    pass
                else:
                    raise AssertionError(f"atteso {exc.__name__}")

    asyncio.run(run())
    assert received[0] == b"VW261=1" and received[1] == b"VS10,1,2,259,3"


def test_state_indices_cover_sync():
    path = ROOT.parent / "Designer" / "Default" / "resource" / "cns02.dat"
    if not path.exists():
        return
    p = project.Project.from_dict(project.compact_project(path.read_bytes()))
    for m in p.masters:
        full, slow = set(p.state_indices(m.ip)), set(p.slow_indices(m.ip))
        assert slow <= full, "gli indici lenti sono un sottoinsieme"
    # le temperature di M002 (zone 1-3) sono negli indici lenti: la zona 3 e' l'idx 93
    assert {85, 86, 93} <= set(p.slow_indices("192.168.0.101"))
    # i comandi di sincronizzazione stanno in 5 indici ciascuno
    assert all(len(c.split(b",")) <= 5 for c in protocol.encode_sync(p.state_indices("192.168.0.100")))



class _Driver:
    """Driver "a pulsante" reale simulato con le regole misurate sull'impianto."""

    def __init__(self, decide=1.0, ramp=4.0, jitter=0.0):
        self.on, self.level, self.dir, self.decide, self.ramp, self.jit = False, 50.0, 1, decide, ramp, jitter

    def press(self, step):
        h = step.seconds + self.jit
        if step.kind == "tap" or h < self.decide:
            self.on = not self.on  # on->off mantiene il livello; off->on lo ripristina
            return
        move = (h - self.decide) * 100.0 / self.ramp
        if not self.on:  # da spento: parte dal minimo e sale
            self.on, self.level, self.dir = True, min(100.0, move), -1
        else:
            self.level = min(100.0, max(0.0, self.level + self.dir * move))
            self.dir = -self.dir


def _drive(model, drv, steps):
    for s in steps:
        drv.press(s)
        model.apply(s)


def test_pushdimmer_basic_timings():
    d = pushdimmer.PushDimmer(on=False, level=40, next_dir=1)
    assert d.plan_on() == [pushdimmer.Step("tap", 0.3)]
    assert d.plan_off() == []
    # dallo spento: 50 % = 2 s di rampa + 1 s di decisione + margine
    (s,) = d.plan_level(50)
    assert s.kind == "hold" and 3.0 < s.seconds <= 3.2
    d = pushdimmer.PushDimmer(on=True, level=100.0, next_dir=-1)
    assert d.plan_level(100) == []  # gia' al massimo
    (s,) = d.plan_level(0)  # corsa completa verso il minimo
    assert s.seconds >= 1.0 + 4.0


def test_pushdimmer_against_driver():
    import random

    rnd = random.Random(7)
    worst = [0.0]
    for jitter in (0.0, 0.05, -0.05):
        model = pushdimmer.PushDimmer()
        drv = _Driver(jitter=jitter)
        _drive(model, drv, model.plan_level(60))  # parte spento
        assert drv.on and abs(drv.level - 60) <= 6
        for _ in range(40):
            target = rnd.choice([0, 100, rnd.uniform(5, 95), rnd.uniform(5, 95)])
            _drive(model, drv, model.plan_level(target))
            assert drv.on, "la luce deve restare accesa"
            # esatto ai fine corsa; tra i due, il margine di sicurezza e la risoluzione
            # del timer (0,1 s = 2,5 %) fanno derivare la stima di qualche punto
            tol = 6 if target in (0, 100) else 12
            worst[0] = max(worst[0], abs(drv.level - target))
            assert abs(drv.level - target) <= tol, (target, drv.level, jitter)
        # spegni e riaccendi: il tocco ripristina il livello, e la stima resta valida
        _drive(model, drv, model.plan_off())
        assert not drv.on and model.on is False
        _drive(model, drv, model.plan_on())
        assert drv.on and model.on is True and abs(model.level - drv.level) <= 12
    print('pushdimmer: errore massimo', round(worst[0], 1), '%')


def test_pushdimmer_levels():
    assert pushdimmer.level_to_brightness(0) == 1 and pushdimmer.level_to_brightness(100) == 255
    assert pushdimmer.brightness_to_level(1) == 0 and pushdimmer.brightness_to_level(255) == 100



def _synthetic_table():
    day = bytes((76, 23, 59)) * 6  # 18 gradi tutto il giorno
    return bytearray(day * 21 + bytes(27))  # 3 programmi x 7 giorni, poi la coda


def test_thermo_codec():
    assert thermo.temp_to_code(20.0) == 80 and thermo.temp_to_code(22.0) == 84
    assert thermo.temp_to_code(18.0) == 76 and thermo.code_to_temp(79) == 19.5
    for bad in (4.5, 36.0):
        try:
            thermo.temp_to_code(bad)
        except thermo.ThermoError:
            pass
        else:
            raise AssertionError(bad)
    table = thermo.ThermoTable(bytes(_synthetic_table()))
    assert table.manual is False and table.program(2, 1) == [thermo.Slot(18.0, 23, 59)]
    # setpoint manuale: cambiano solo i byte 403 e 404 (come fa il webserver)
    new = table.with_manual_setpoint(22.0)
    diff = [i for i in range(405) if new[i] != table.to_bytes()[i]]
    assert diff == [403, 404] and new[403] == 84 and new[404] & 0x40
    assert thermo.ThermoTable(new).manual and thermo.ThermoTable(new).manual_setpoint == 22.0
    # programma del lunedi' (domenica = 0): 18 fino alle 10, 19 fino alle 17, 17 fino a 23:59
    slots = [thermo.Slot(18.0, 10, 0), thermo.Slot(19.0, 17, 0), thermo.Slot(17.0, 23, 59)]
    edited = thermo.ThermoTable(table.with_day_program(2, 1, slots))
    assert edited.program(2, 1) == slots and edited.program(2, 0) == table.program(2, 0)
    assert thermo.weekday_index(0) == 1 and thermo.weekday_index(6) == 0  # lun -> 1, dom -> 0
    for bad in ([], slots[:2], [thermo.Slot(18, 12, 0), thermo.Slot(18, 11, 0), thermo.Slot(18, 23, 59)]):
        try:
            table.with_day_program(2, 1, bad)
        except thermo.ThermoError:
            pass
        else:
            raise AssertionError(bad)


def test_thermo_from_real_capture():
    """Cattura reale: zona 6 del master M001, tabella ``CW6`` (se il file esiste)."""
    cap = ROOT.parent / "whireshark" / "domotica_programma_temp_cam4.pcapng"
    tools = ROOT.parent / "tools"
    if not cap.exists() or not (tools / "pcap_lite.py").exists():
        return
    sys.path.insert(0, str(tools))
    import pcap_lite

    writes, flows = [], {}
    for _, frame in pcap_lite.packets(str(cap)):
        r = pcap_lite.parse(frame)
        if r and r[0] == "tcp" and r[4] == 11000 and r[5][:3] == b"CW6":
            writes.append(r[5][3:])
    assert len(writes) == 5 and all(len(w) == 405 for w in writes)
    manual20, manual22, manual18, monday, restored = (thermo.ThermoTable(w) for w in writes)
    assert (manual20.manual_setpoint, manual22.manual_setpoint, manual18.manual_setpoint) == (20.0, 22.0, 18.0)
    assert manual20.manual and manual18.manual and not monday.manual  # 0xcc manuale, 0x8c automatico
    # inverno (programma 2), lunedi' e martedi' modificati come nella schermata del webserver
    want = [thermo.Slot(18.0, 10, 0), thermo.Slot(19.0, 17, 0), thermo.Slot(17.0, 23, 59)]
    assert monday.program(2, 1) == want and monday.program(2, 2) == want
    assert monday.program(2, 3) == [thermo.Slot(18.0, 23, 59)]  # mercoledi' invariato
    assert restored.program(2, 1) == [thermo.Slot(18.0, 23, 59)]  # tornato a 18 tutto il giorno
    # il nostro codificatore riproduce il byte del webserver
    assert manual22.to_bytes()[403] == manual20.with_manual_setpoint(22.0)[403]


def test_table_exchange():
    """CR: 405 byte + ``00 06``; CW: ``CW<n>`` + 405 byte in un invio, risposta ``01 06``."""
    table = bytes(range(256)) + bytes(149)
    seen = []

    async def handler(reader, writer):
        data = await reader.read(1024)
        seen.append(data)
        if data.startswith(b"CR"):
            writer.write(table + b"\x00\x06")
        elif data.startswith(b"CW"):
            writer.write(b"\x01\x06")
        await writer.drain()
        writer.close()

    async def run():
        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            got = await protocol.read_table("127.0.0.1", 6, port=port)
            assert got == table
            await protocol.write_table("127.0.0.1", 6, got, port=port)
            try:
                await protocol.write_table("127.0.0.1", 6, b"x", port=port)
            except ValueError:
                pass
            else:
                raise AssertionError("lunghezza non controllata")

    asyncio.run(run())
    assert seen[0] == b"CR6" and seen[1] == b"CW6" + table and len(seen[1]) == 408


def test_table_write_busy():
    """Risposta ``00 06`` a CW: rifiuto distinto (KblueBusyError); ``01 06`` e' l'unico successo."""
    table = bytes(405)
    replies = [b"\x00\x06", b"\x01\x06", b"\x02\x06"]

    async def handler(reader, writer):
        await reader.read(1024)
        writer.write(replies.pop(0))
        await writer.drain()
        writer.close()

    async def run():
        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            try:
                await protocol.write_table("127.0.0.1", 3, table, port=port)
            except protocol.KblueBusyError:
                pass
            else:
                raise AssertionError("00 06 non riconosciuto come rifiuto")
            await protocol.write_table("127.0.0.1", 3, table, port=port)  # 01 06: ok
            try:
                await protocol.write_table("127.0.0.1", 3, table, port=port)
            except protocol.KblueRejectedError as err:
                assert not isinstance(err, protocol.KblueBusyError)
            else:
                raise AssertionError("risposta inattesa accettata")

    asyncio.run(run())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
