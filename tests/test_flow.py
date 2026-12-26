"""From plugging in to Setup Bypass working, through core/bridge.py, with the pretend stick: what every version runs, on whichever system this is."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ["XDG_DATA_HOME"] = os.environ["LOCALAPPDATA"] = os.environ["OPENVEGA_DATA"] = tempfile.mkdtemp()  # never what is really kept on this computer

from openvega.core import adb_client, bridge, network
from openvega.system import here as system
from tests.stick import Stick


class Flow(unittest.TestCase):
    def setUp(self):
        self.stick, self.shown = Stick(), []

        def frames(adapter, heard):
            self.stick.give = heard
            return self.stick
        for name, value in {"OWN": ("Ethernet", "ESP32-S3"), "Frames": frames, "adapters": lambda: [{"name": "x1", "kind": "Ethernet", "internet": False, "usb": True}], "boards": lambda: [],
                            "missing": lambda kind: [], "cable": lambda name: True, "ADB": adb_client.run}.items():
            patch = mock.patch.object(system, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)
        self.phone = bridge.start(self, mock.Mock(), save=False)
        self.addCleanup(lambda: self.phone.loop.ask(self.phone.end, 20))

    def show(self, text):
        self.shown.append(json.loads(text))

    @property
    def now(self):
        return self.shown[-1] if self.shown else {}

    def until(self, look, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                if look():
                    return
            except (KeyError, TypeError, StopIteration, IndexError):  # not there yet
                pass
            time.sleep(.02)
        self.fail(json.dumps(self.now)[:3000])

    def card(self, name):
        return next(one for one in self.now["stick"]["cards"] if one.get("id") == name)

    def test_from_plugging_in_to_setup_bypass(self):
        self.until(lambda: self.now["new"]["button"] == ["Start hotspot", "start"])
        self.phone.do("connect")
        self.until(lambda: self.now["groups"][0]["on"])
        first = self.stick.join()
        self.assertTrue(first.startswith("10.89."))
        self.assertEqual(self.stick.web("firetvcaptiveportal.com", "/generate_204")[0], 302)  # its captive portal
        self.until(lambda: self.now["page"] == "stick" and self.now["stick"]["model"] == "AFTCA002")
        self.assertIsNone(self.stick.config("aizz6oj8"))  # nothing while everything is off
        self.until(lambda: ["Serial", self.stick.serial, "Confirmed"] in self.now["stick"]["serial"])
        self.assertIn(["Firmware", "70N (701010007020)", "Confirmed"], self.now["stick"]["facts"])

        self.phone.do("control", json.dumps(self.card("setup-bypass-menu")["controls"][0]["do"]), "true")
        self.until(lambda: self.card("setup-bypass-menu")["waiting"])
        self.until(lambda: self.stick.plugged and self.phone.networks[0].state == "on")
        self.assertNotEqual(self.stick.join(), first)  # a network it has not seen
        self.assertGreater(self.stick.time() - time.time(), 47 * 3600)  # two days ahead
        self.assertEqual(self.stick.web("firetvcaptiveportal.com", "/generate_204")[0], 204)  # online now
        opens, buttons = self.stick.config("aizz6oj8"), self.stick.config("amdytu4l")
        self.assertIn("openvega_menu", [one["application"] for one in opens["application_configs"]])
        self.assertIn({"event": "KEY_MENU", "tag": "openvega_menu"}, buttons["remoteWithSkuidDefaultKeyMap"])
        self.until(lambda: self.card("setup-bypass-menu")["line"] == "Press Menu on the remote.")
        self.assertEqual(self.now["stick"]["history"][0][1], "Setup Bypass on")

        self.phone.do("stop", "x1")
        self.until(lambda: self.now["groups"][-1]["name"] == "Previously seen")
        self.assertIsNone(self.now["problem"])

    def test_the_certificate_comes_with_it(self):
        self.assertTrue(network.CERT.is_file() and network.KEY.is_file())


if __name__ == "__main__":
    unittest.main()
