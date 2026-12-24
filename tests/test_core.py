"""Test senza Home Assistant: protocollo e lettura progetto.

    python tests/test_core.py          (oppure: pytest tests)
Il test sul progetto reale gira solo se ../Designer/Default/resource/cns02.dat esiste.
"""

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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
