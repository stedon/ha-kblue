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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
