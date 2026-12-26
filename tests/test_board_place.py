"""Which stick the ESP32-S3 is in, what that stick has of it, and what it is called."""
import unittest
from pathlib import Path
from unittest import mock

from openvega.core import session
from openvega.core.board import Board
from openvega.core.device import Device
from openvega.core.names import ETHERNET, USB, WIFI

ONE, TWO, NEW = (f"firestick-{n * 16}" for n in "abc")


class Later:
    def later(self, *_, **__):
        return self

    soon = every = later


class Hotspot:
    ahead = 0
    message, state, replugged, adapter = "", "on", 0, "x"

    def __init__(self, kind, board=False):
        self.kind, self.board, self.sticks = kind, board, {}

    def label(self):
        return "ESP32-S3-A" if self.board else self.kind

    def tell(self, text):
        pass


class Place(unittest.TestCase):
    def setUp(self):
        self.s = s = session.Session()
        s.loop, s.save, s.settings, s.current, s.ask, s.starting, s.waiting = Later(), False, dict(session.SETTINGS), None, None, None, False
        s.radio = s.pairing = None
        s.board = mock.Mock(known=True, ready=True, awake=True, locked=False, cec=0, version=3, since=-100)
        self.wifi, self.net = Hotspot(WIFI), Hotspot(ETHERNET, True)
        s.networks = [self.wifi, self.net]
        self.a, self.b = (Device(serial, "AFTCA002", save=False, https=[], host=host, number=n) for n, serial, host in ((1, "DEMO-A", ONE), (2, "DEMO-B", TWO)))
        s.devices = [self.a, self.b]
        self.join(self.wifi, "10.89.1.5", ONE)

    def join(self, network, ip, host):
        network.sticks[host] = ip
        return self.s.on_joined(network, ip, "", host)

    def groups(self):
        return [(who if isinstance(who, str) else "board" if who is self.s.board else who.label(), sticks) for who, sticks in self.s.groups() if sticks or who is self.s.board]

    def test_not_known_which(self):
        self.assertEqual(self.groups(), [("Wi-Fi", [self.a]), ("board", []), ("Previously seen", [self.b])])
        self.assertEqual((self.s.uses(), self.s.could_be()), (["keyboard"], [self.a, self.b]))
        self.assertNotIn(USB, self.s.ways(self.a)[0])

    def test_a_keyboard_for_a_stick_on_wifi(self):
        self.s.link(self.a)
        self.assertEqual(self.groups(), [("Wi-Fi", [self.a]), ("Previously seen", [self.b])])
        self.assertIs(self.s.hanging(), self.a)
        self.assertIs(self.a.network, self.wifi)
        self.assertEqual((USB in self.s.ways(self.a)[1], USB in self.s.ways(self.b)[0]), (True, False))
        self.assertEqual(self.s.could_be(), [self.b])  # it can still be changed

    def test_a_keyboard_and_nothing_else(self):
        self.s.link(self.b)
        self.assertEqual(self.groups(), [("Wi-Fi", [self.a]), ("board", [self.b])])
        self.assertIsNone(self.s.hanging())
        self.assertEqual((self.s.uses(), self.s.in_list(self.b)[0]), (["keyboard"], True))

    def test_its_ethernet_says_which(self):
        self.s.link(self.a)
        self.join(self.net, "10.89.2.5", TWO)
        self.assertEqual(self.groups(), [("Wi-Fi", [self.a]), ("board", [self.b])])
        self.assertEqual((self.s.uses(), self.s.could_be()), (["keyboard", "ethernet"], []))
        self.assertEqual((USB in self.s.ways(self.a)[0], USB in self.s.ways(self.b)[1]), (False, True))

    def test_from_wifi_to_its_ethernet(self):
        self.join(self.net, "10.89.2.5", ONE)
        self.assertEqual(self.groups(), [("board", [self.a]), ("Previously seen", [self.b])])

    def test_you_said_which_after_a_factory_reset(self):
        self.s.link(self.b)
        self.assertIs(self.join(self.net, "10.89.2.5", NEW), self.b)
        self.assertEqual((self.b.host, len(self.s.devices)), (NEW, 2))

    def test_on_its_ethernet_but_not_known_yet(self):
        new = self.join(self.net, "10.89.2.5", "")
        self.assertIs(self.s.board_stick(), new)
        self.assertEqual(self.s.could_be(), [self.b])  # A is on Wi-Fi, so it is not that one
        self.s.link(self.b)
        self.assertEqual((self.s.board_stick(), self.b.ip, self.s.devices), (self.b, "10.89.2.5", [self.a, self.b]))

    def test_the_ethernet_goes_and_the_keyboard_stays(self):
        self.join(self.net, "10.89.2.5", TWO)
        self.net.state = "off"
        self.net.sticks.clear()
        self.s.drop(self.b, self.net)
        self.assertEqual((self.groups()[1], self.s.uses()), (("board", [self.b]), ["keyboard"]))

    def test_pulled_out(self):
        self.s.link(self.a)
        self.s.board.ready = self.s.board.awake = False
        self.s.show_networks()
        self.s.board.ready = True
        self.assertIsNone(self.s.board_stick())
        self.s.board.ready = self.s.board.known = False
        self.net.state = "off"
        self.assertEqual(self.groups(), [("Wi-Fi", [self.a]), ("Previously seen", [self.b])])

    def test_the_stick_is_deleted(self):
        self.s.link(self.b)
        self.s.devices.remove(self.b)
        self.assertIsNone(self.s.board_stick())

    def test_each_board_keeps_its_letter(self):
        board = self.s.board = Board(Later())
        self.s.networks, self.s.tap = [self.wifi], None
        self.s.board_asked, self.s.board_started, self.s.closing = False, True, False
        said = []
        with mock.patch.object(session.boards, "plugged", lambda: board.port), mock.patch.object(session.system, "allowed", lambda port: False), mock.patch.object(Board, "look", lambda s: None):
            for name in ("one", "two", "one"):
                board.port, board.known = Path("/dev") / name, True
                self.s.use_board()
                said.append(board.label())
        self.assertEqual(said, ["ESP32-S3-A", "ESP32-S3-B", "ESP32-S3-A"])
        self.assertEqual(session.SETTINGS["boards"], [])


if __name__ == "__main__":
    unittest.main()
