"""The log has everything as it was said, and a stick that is gone is shown as gone."""
import subprocess
import sys
import threading
import unittest
from unittest import mock

from openvega.core import cards, log, session
from openvega.core.device import Device
from openvega.core.loop import Loop
from openvega.core.names import ETHERNET
from tests.test_known_again import Hotspot, Later


def since(start):
    return [line.split("  ", 1)[1] for line in list(log.LINES)[-(log.count - start):]] if log.count > start else []


class Log(unittest.TestCase):
    def test_a_program_word_for_word(self):
        loop, over, heard = Loop(), threading.Event(), []
        loop.start()
        start = log.count
        code = "import sys; print('one', flush=True); print(sys.stdin.readline().strip()); print('~ only for the log', file=sys.stderr); print('it broke', file=sys.stderr); sys.exit(3)"
        child = loop.run([sys.executable, "-c", code], heard.append, lambda child: over.set())
        child.write(b"two\n")
        self.assertTrue(over.wait(10))
        lines = since(start)
        name = log.name([sys.executable])
        for text in ("one", "< two", "two", "only for the log", "it broke", "ended, exit code 3"):
            self.assertIn(f"{name}  {text}", lines)
        self.assertEqual((heard, child.error), (["one", "two"], "it broke"))  # what the rest of OpenVega gets is as before

    def test_no_password(self):
        log.hide("hunter22")
        start = log.count
        log.write("x", "the password is hunter22")
        self.assertEqual(since(start), ["x  the password is ****"])

    def test_said_again_and_again(self):
        start = log.count
        for text in ("BOARD 4 awake=1", "BOARD 4 awake=1", "BOARD 4 awake=0"):
            log.changed("esp32-s3", "test", text)
        self.assertEqual(len(since(start)), 2)

    def test_names(self):
        self.assertEqual(log.name(["sudo", "-n", "bash", "/x/linux-network.sh", "wlan0"]), "linux-network.sh")
        self.assertEqual(log.name([sys.executable, "-m", "openvega.core.responder", "--bind", "x"]), "responder")

    def test_what_the_stick_answers_and_why_it_failed(self):
        """The responder's own words, from a real one that can't reach the stick."""
        code = ("from openvega.core import responder as r; r.tcp_open('127.0.0.1', 9); r.tcp_open('127.0.0.1', 9)\n"
                "try: r.start_turnstile(None, '127.0.0.1')\nexcept OSError: r.raw(r.traceback.format_exc())")
        said = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20).stderr
        self.assertEqual(said.count("connect 127.0.0.1:9: ConnectionRefusedError"), 1)
        self.assertIn("connecting to 127.0.0.1:8009", said)
        self.assertIn("Traceback", said)
        self.assertTrue(all(line.startswith(log.RAW) for line in said.splitlines()))


class Gone(unittest.TestCase):
    def setUp(self):
        self.s = s = session.Session()
        self.n = n = Hotspot(ETHERNET)
        n.cable, n.out, n.cabled = False, 0, lambda: self.cable
        self.cable = True
        self.waits = []
        s.loop = type("L", (Later,), {"later": lambda _, seconds, do: self.waits.append(do)})()
        s.networks, s.settings, s.save, s.current, s.pairing, s.radio = [n], dict(session.SETTINGS), False, None, None, None
        self.d = d = Device("", "AFTCL001", save=False, https=[], host="firestick-" + "a" * 16)
        d.add("x", set={"Firmware": ["20N (1101010002020)", "Confirmed"]})
        d.network, d.ip, n.sticks = n, "10.89.1.5", {"m": "10.89.1.5"}
        s.devices, s.starting, s.board = [d], None, mock.Mock(ready=False, known=False)
        s.look_at_cables()

    def card(self):
        return next(one for one in cards.cards(self.d, cards.View()) if one.get("id") == "setup-bypass-turnstile")

    def test_it_goes_and_comes_back(self):
        self.assertTrue(self.s.in_list(self.d)[0] and self.card()["controls"][0]["enabled"])
        self.d.doing.go("setup-bypass-turnstile", "Waiting for the Fire Stick\u2026")
        self.cable = False
        self.s.look_at_cables()
        self.waits.pop()()
        self.assertEqual((self.card()["line"], self.card()["waiting"], self.card()["controls"][0]["enabled"], self.s.in_list(self.d)[0]), ("Waiting for the Fire Stick\u2026", True, False, False))  # goes on after its restart
        self.d.doing.end("setup-bypass-turnstile")
        self.assertEqual((self.card()["line"], self.card()["waiting"]), ("Fire Stick not connected", False))
        self.assertEqual((self.d.events[-1]["what"], self.d.network, [name for name, _ in self.s.groups()][-1]), ("Left Ethernet", None, "Previously seen"))
        self.cable = True
        self.s.look_at_cables()
        self.s.on_joined(self.n, "10.89.1.5", "m", self.d.host)
        self.assertTrue(self.card()["controls"][0]["enabled"] and self.s.in_list(self.d)[0])
        self.assertEqual(self.d.events[-1]["what"], "Joined Ethernet")

    def test_our_own_question_does_not_bring_it_back(self):
        self.s.drop(self.d, self.n)
        for said in ({"turnstile": False}, {"posted": ["setup-bypass-turnstile", 0, 0]}, {"workflow": "opening_settings"}):
            self.s.on_said(self.n, {"peer": "10.89.1.5", **said})
        self.assertIsNone(self.d.network)

    def test_it_stays_online(self):
        self.s.waits = {}
        self.d.configs["answer"] = "captive"
        self.s.on_said(self.n, {"peer": "10.89.1.5", "posting": ["setup-bypass-turnstile", 0]})
        self.s.on_said(self.n, {"peer": "10.89.1.5", "posted": ["setup-bypass-turnstile", 0, 0]})
        self.assertEqual((session.answer(self.d), self.card()["line"]), ("online", "No answer yet."))

    def test_an_old_key(self):
        self.s.waits = {}
        self.s.on_said(self.n, {"peer": "10.89.1.5", "posting": ["setup-bypass-turnstile", 0]})
        self.s.on_said(self.n, {"peer": "10.89.1.5", "restart": True})
        self.assertEqual((self.card()["line"], self.card()["waiting"]), (session.OLD_KEY, True))
        self.s.drop(self.d, self.n)
        self.assertEqual((self.card()["line"], self.card()["waiting"]), (session.OLD_KEY, True))  # while it is off

    def test_our_own_restart_is_not_gone(self):
        self.cable = False
        self.s.look_at_cables()
        self.cable = True
        self.s.look_at_cables()
        self.waits.pop()()
        self.assertFalse(self.d.away)


if __name__ == "__main__":
    unittest.main()
