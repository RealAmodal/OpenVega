"""Sticks that have not said their serial yet: they are kept like any other, and joined with an older record once it comes."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from openvega.core import device, report, session
from openvega.core.names import ETHERNET, WIFI

ONE, TWO, THREE = (f"firestick-{n * 16}" for n in "abc")
ADAPTER, MINE = "02:11:22:33:44:55", "68:9a:00:00:00:01"


class Later:
    def later(self, *_, **__):
        return self

    soon = every = later


class Hotspot:
    ahead = 0
    board, message = False, ""

    def __init__(self, kind=ETHERNET):
        self.kind, self.state, self.sticks, self.adapter, self.replugged = kind, "on", {}, "x", 0

    def label(self):
        return self.kind

    def tell(self, text):
        pass


class KnownAgain(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "devices"
        for where in (device, session):
            patch = mock.patch.object(where, "USER", self.folder)
            patch.start()
            self.addCleanup(patch.stop)
        self.open()

    def open(self):
        """OpenVega is started again."""
        self.s = s = session.Session()
        s.loop, s.save, s.settings, s.networks, s.current, s.ask, s.starting, s.waiting = Later(), True, dict(session.SETTINGS), [], None, None, None, False
        s.radio = s.pairing = None
        s.board = mock.Mock(known=False, ready=False, locked=False, cec=0)
        s.devices = device.saved()

    def join(self, host, mac=ADAPTER, kind=ETHERNET, ip="10.89.1.5"):
        d = self.s.on_joined(Hotspot(kind), ip, mac, host)
        self.s.groups()
        return d

    def says(self, d, serial="", model="AFTCL001", version="1101010002020", build="20N"):
        d = self.s.learn(d, {"serial": serial, "model": model, "build": build, "full_version": version, "browser": ""})
        self.s.groups()
        return d

    def files(self):
        return sorted(p.stem for p in self.folder.glob("*.json")) if self.folder.exists() else []

    def test_kept_without_a_serial(self):
        d = self.says(self.join(ONE))
        self.assertEqual((d.title(), self.files()), ("A", [ONE]))
        d.name = "Bedroom"
        d.write()
        self.open()
        again = self.join(ONE)
        self.assertEqual((again.title(), again.model, again.firmware(), len(self.s.devices)), ("Bedroom", "AFTCL001", "20N", 1))

    def test_its_name_is_not_in_a_report(self):
        self.assertEqual(report.scrub(f"devices/{ONE}.json: G0B1TEST00000001 at 10.89.1.5"), "devices/NAME.json: SERIAL at IP")

    def test_the_serial_comes_later(self):
        d = self.says(self.join(ONE))
        d.add_https([{"time": "1", "host": "x", "path": "/", "ask": ""}], live=True)
        d = self.says(d, "SERIAL1")
        self.assertEqual((d.title(), self.files(), len(d.https)), ("A", ["SERIAL1"], 1))
        self.assertEqual([e["what"] for e in d.events].count("First seen"), 1)
        self.open()
        self.assertEqual([(x.serial, x.title(), len(x.https)) for x in self.s.devices], [("SERIAL1", "A", 1)])

    def test_online_from_its_start_when_menu_opens_settings(self):
        d = self.says(self.join(ONE), "SERIAL1", model="AFTCA002", version="701010007020", build="70N")
        d.configs.update(on=["setup-bypass-menu"], answer="captive")
        self.join(ONE)  # the hotspot restarted, as for its captive portal: it wasn't away
        self.assertEqual(session.answer(d), "captive")
        self.s.drop(d, d.network)
        self.assertEqual((self.join(ONE), session.answer(d)), (d, "online"))
        d.configs.update(on=[], answer="captive")
        self.s.drop(d, d.network)
        self.join(ONE)
        self.assertEqual(session.answer(d), "captive")  # nothing needs it

    def test_its_clock_goes_past_what_it_had_before(self):
        d = self.says(self.join(ONE), "SERIAL1", model="AFTCA002", version="701010007020", build="70N")
        n, told, day = d.network, [], 24 * 3600
        n.ahead, n.tell = 0, told.append
        self.s.drop(d, n)
        self.assertEqual((n.ahead, told), (0, []))  # nothing to ask for
        d.configs.update(on=["setup-bypass-menu"], clock=time.time() + 400 * day)
        self.s.set_clock(n)
        self.assertTrue(400 * day < n.ahead < 402 * day)
        self.assertEqual(told, [f"ahead {n.ahead}"])
        self.s.on_said(n, {"peer": "10.89.1.5", "exchange": {"time": "1", "host": "x", "path": "/", "ask": ""}})
        d.configs["asked"] = {"setup-bypass-menu": {"binds": "now"}}
        n.ahead = 0
        self.s.set_clock(n)
        self.assertEqual(n.ahead, 0)  # it has them

    def test_a_firmware_that_two_models_have(self):
        """102N is in the 4K Select's list, and an HD can have it too."""
        d = self.says(self.join(ONE), "SERIAL1", version="1401010010220", build="102N")
        self.assertEqual((d.model, d.firmware()), ("AFTCL001", "102N"))
        log = self.folder.parent / "https.jsonl"
        ask = json.dumps({"deviceSerialNumber": "SERIAL2", "softwareVersion": "1401010010220"})
        log.write_text(json.dumps({"kind": "request", "t": "10:00:00", "host": "x", "headers": {"User-Agent": "Vega (AFTCL001)"}, "body_text": ask}) + "\n")
        d, _ = self.s.place(session.read_log(log), "Opened an HTTPS log")
        self.assertEqual((d.serial, d.model, d.firmware()), ("SERIAL2", "AFTCL001", "102N"))

    def test_factory_reset_then_its_serial(self):
        self.says(self.join(ONE), "SERIAL1").name = "Bedroom"
        self.s.devices[0].write()
        self.open()
        new = self.says(self.join(TWO))
        self.assertEqual((new.title(), len(self.s.devices)), ("B", 2))
        new.configs["on"].append("setup-bypass-turnstile")
        new.add("Setup Bypass on")
        self.s.current = new
        old = self.says(new, "SERIAL1")
        self.assertEqual((old.title(), self.files(), len(self.s.devices), self.s.current is old), ("Bedroom", ["SERIAL1"], 1, True))
        self.assertIn("Setup Bypass on", [e["what"] for e in old.events])
        self.assertIn("setup-bypass-turnstile", old.configs["on"])
        self.assertEqual((old.host, old.ip), (TWO, "10.89.1.5"))

    def test_not_saved_twice_after_a_factory_reset(self):
        """Same order as in the log of a real 70N: the new hostname first, then the MAC address of its adapter without a hostname, then the serial number."""
        d = self.says(self.join(ONE), "SERIAL1", model="AFTCA002", version="701010007020", build="70N")
        d.configs.update(on=["setup-bypass-menu"], clock=5)
        self.s.drop(d, d.network)
        for _ in range(2):  # twice: the same sequence again on the next start
            n = Hotspot()
            self.s.on_joined(n, "10.89.1.5", ADAPTER, TWO)
            self.s.on_joined(n, "10.89.1.5", ADAPTER, "")
            now = self.says(next(x for x in self.s.devices if x.network is n), "SERIAL1", model="AFTCA002", version="701010007020", build="70N")
            self.assertEqual((now, d.host, self.files(), len(self.s.devices)), (d, TWO, ["SERIAL1"], 1))
            self.assertEqual((d.configs["on"], d.configs["clock"]), (["setup-bypass-menu"], 5))
            self.s.drop(d, n)

    def test_two_sticks_in_one_adapter(self):
        first = self.says(self.join(ONE))
        first.network = None
        second = self.says(self.join(TWO, ip="10.89.1.6"), model="AFTCR001", version="2001010001520", build="15N")
        self.assertIsNot(first, second)
        self.assertEqual((first.title(), second.title(), self.files()), ("A", "B", [ONE, TWO]))
        self.assertEqual((first.model, second.model), ("AFTCL001", "AFTCR001"))

    def test_wifi_after_a_factory_reset(self):
        """Its Wi-Fi address stays, so it is known at once."""
        self.says(self.join(ONE, MINE, WIFI))
        self.open()
        d = self.join(THREE, MINE, WIFI)
        self.assertEqual((d.title(), self.files(), len(self.s.devices)), ("A", [THREE], 1))

    def test_another_stick_gets_an_old_address(self):
        """Neither record goes into the other."""
        network = Hotspot(WIFI)
        a = self.s.on_joined(network, "10.89.1.5", MINE, ONE)
        b = self.s.on_joined(network, "10.89.1.6", MINE[:-1] + "2", TWO)
        self.s.on_joined(network, "10.89.1.5", MINE[:-1] + "2", TWO)
        self.assertEqual((len(self.s.devices), a.host, b.host, self.files()), (2, ONE, TWO, [ONE, TWO]))

    def test_something_else_on_the_hotspot(self):
        self.join("some-laptop", MINE, WIFI)
        self.assertEqual((self.files(), self.s.devices[0].title()), ([], "Identifying\u2026"))

    def test_deleted_is_gone(self):
        d = self.says(self.join(ONE))
        self.s.deleted(d)
        self.assertEqual((self.files(), self.s.devices), ([], []))


if __name__ == "__main__":
    unittest.main()
