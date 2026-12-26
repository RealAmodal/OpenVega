"""The ways to press a stick's buttons: what goes to the board or to this computer's Bluetooth, and which stick it is for."""
import re
import unittest
from pathlib import Path

from openvega.core import bluetooth, board, presses, remote, session
from openvega.core.device import Device
from openvega.core.loop import Signal
from openvega.core.names import BLUETOOTH, CEC, USB

FIRMWARE = Path(__file__).resolve().parents[1] / "esp32-s3/main"


class Now:
    """A loop where nothing takes time."""

    def later(self, seconds, do, every=0):
        return self

    def stop(self):
        pass


class Sender(presses.Presses):
    def __init__(self):
        super().__init__(Now())
        self.said, self.answers, self.changed = [], [], Signal()
        self.known, self.version, self.ready, self.awake, self.locked, self.cec = True, 4, False, False, False, 0
        self.done.connect(self.answers.append)

    def say(self, text):
        self.said.append(text)

    def can_send(self):
        return True


class SameAsTheFirmware(unittest.TestCase):
    def numbers(self, file, start, end):
        text = (FIRMWARE / file).read_text(encoding="utf-8")
        return re.sub(r"//.*", "", text[text.index(start) + len(start):].split(end)[0])

    def test_what_a_stick_reads_from_the_remote(self):
        self.assertEqual(bytes(int(x, 16) for x in re.findall(r"0x(..)", self.numbers("bluetooth.c", "REPORTS[] = {", "};"))), bluetooth.REPORTS)

    def test_the_pins(self):
        self.assertEqual(tuple(int(x) for x in re.findall(r"\d+", self.numbers("cec.c", "PINS[] = {", "};"))), board.PINS)

    def test_the_version(self):
        self.assertIn(f'"BOARD {board.VERSION} ', (FIRMWARE / "main.c").read_text(encoding="utf-8"))

    def test_every_wait_is_long_enough(self):
        """The board counts time in steps of 10 ms. Anything shorter is no wait at all, and then a second button was given up on at once."""
        for file in FIRMWARE.glob("*.c"):
            for wait in re.findall(r"pdMS_TO_TICKS\((\d+)\)", file.read_text(encoding="utf-8")):
                self.assertGreaterEqual(int(wait), 10, file.name)

    def test_the_board_remembers_after_new_firmware(self):
        """Its memory comes after all of the file that is put on it."""
        at = next(int(line.split(",")[3], 16) for line in (FIRMWARE.parent / "partitions.csv").read_text().splitlines() if line.startswith("nvs"))
        self.assertLess((FIRMWARE.parent / "openvega-esp32-s3.bin").stat().st_size, at)


class Lines(unittest.TestCase):
    def line(self, *press):
        one = Sender()
        one.press(*press)
        return one.said

    def test_usb_is_as_it_was(self):
        self.assertEqual(self.line("SELECT"), ["KEY 40 0 0 60"])
        self.assertEqual(self.line("HOME"), ["KEY 0 547 0 60"])
        self.assertEqual(self.line("A"), ["KEY 4 0 2 60"])
        self.assertEqual(self.line("Reset"), ["KEY 79 548 0 12000"])

    def test_bluetooth(self):
        self.assertEqual(self.line("SELECT", BLUETOOTH, "0A"), ["BLE 0A 88 0 0 60"])
        self.assertEqual(self.line("A", BLUETOOTH, "0A"), ["BLE 0A 225,4 0 0 60"])
        self.assertEqual(self.line("APP4", BLUETOOTH, "0A"), ["BLE 0A 0 0 164 60"])
        self.assertEqual(self.line("Reset", BLUETOOTH, "0A"), ["BLE 0A 79 548 0 12000"])

    def test_cec(self):
        self.assertEqual(self.line("BACK", CEC), ["CEC 13 60"])

    def test_a_combo_with_a_second_part(self):
        one = Sender()
        one.loop.later = lambda seconds, do, every=0: do() if seconds == .15 else one.loop
        one.press("Dev Menu", BLUETOOTH, "0A")
        one.finish(True)
        self.assertEqual(one.said, ["BLE 0A 81,88 0 0 3500", "BLE 0A 0 64 0 60"])
        one.finish(True)
        self.assertEqual(one.answers, [True])

    def test_every_button_that_can_be_pressed_has_a_code(self):
        for way in (USB, BLUETOOTH, CEC):
            for key in [*remote.BUTTONS, *presses.CODES, *presses.COMBOS, *presses.CEC_CODES]:
                if remote.can(way, key):
                    self.line(key, way, "0A")

    def test_a_remote_takes_three_keys_and_two_media_buttons(self):
        for combo in presses.COMBOS.values():
            both = [presses.CODES.get(name) for name in combo["hold"].split("+")]
            self.assertLessEqual(sum(bool(code) for code, _ in both), 3)
            self.assertLessEqual(sum(bool(media) for _, media in both), 2)


class Pairing(unittest.TestCase):
    def setUp(self):
        self.s = s = session.Session()
        s.board, s.radio, s.settings, s.networks, s.pairing = Sender(), None, dict(session.SETTINGS), [], None
        self.a, self.b = (Device(serial, "AFTCA002", save=False, https=[]) for serial in ("A", "B"))
        s.devices, s.current = [self.a, self.b], self.a

    def now(self, *remotes, pairing=False):
        self.s.board.remotes, self.s.board.pairing = list(remotes), pairing
        self.s.show_remotes()

    def test_a_new_stick(self):
        self.assertEqual(self.s.ways(self.a)[:2], ([BLUETOOTH], []))
        self.s.pair()
        self.now(pairing=True)
        self.assertEqual(self.s.about_way(self.a, BLUETOOTH), session.PAIRING)
        self.now("01")
        self.assertEqual((self.a.bluetooth, self.b.bluetooth), ("01", ""))
        self.assertEqual(self.s.ways(self.a)[:2], ([BLUETOOTH], [BLUETOOTH]))
        self.assertEqual(self.s.board.said, ["PAIR 1", "PAIR 0"])

    def test_another_stick_that_comes_back_is_not_taken_for_it(self):
        self.b.bluetooth = "02"
        self.s.pair()
        self.now(pairing=True)
        self.now("02", pairing=True)
        self.assertEqual(self.a.bluetooth, "")
        self.now("02", "01")
        self.assertEqual((self.a.bluetooth, self.b.bluetooth), ("01", "02"))

    def test_you_choose_which_stick_it_is_with(self):
        self.a.bluetooth = "01"  # saved with the wrong one
        self.s.show_list = lambda d: None
        self.now("01")
        self.assertEqual((self.s.connections(), self.s.paired(self.b)), ([("01", self.a)], False))
        self.s.choose_remote("01", self.b)
        self.assertEqual((self.a.bluetooth, self.b.bluetooth, self.s.paired(self.b)), ("", "01", True))
        self.assertEqual(self.s.board.said, [])  # the connection itself stays as it is

    def test_nobody_pairs(self):
        self.now("09")  # there already, and nobody's
        self.s.pair()
        self.now("09", pairing=True)
        self.now("09")
        self.assertEqual((self.a.bluetooth, self.s.pairing), ("", None))

    def test_it_was_only_away(self):
        self.a.bluetooth = "01"
        self.s.pair()
        self.now("01", pairing=True)
        self.assertIsNone(self.s.pairing)
        self.assertEqual(self.a.events, [])

    def test_the_way_that_is_used(self):
        use = remote.way_to_use
        self.assertEqual(use("USB", "", [BLUETOOTH], []), "")  # pulled out of the stick: nothing is picked for you
        self.assertEqual(use(BLUETOOTH, "", [USB, BLUETOOTH], [USB]), USB)  # and back
        self.assertEqual(use(BLUETOOTH, BLUETOOTH, [USB, BLUETOOTH], [USB]), BLUETOOTH)  # you want it, so it waits for that
        self.assertEqual(use(BLUETOOTH, BLUETOOTH, [USB], [USB]), USB)
        self.assertEqual(use(CEC, "", [USB, CEC], [USB, CEC]), CEC)
        self.assertEqual(use("", "", [], []), "")

    def test_older_firmware_has_neither(self):
        self.s.board.version, self.s.board.cec = 3, 0
        self.assertEqual(self.s.ways(self.a)[0], [])

    def test_cec_is_for_the_stick_the_board_is_in(self):
        class On:
            board, state = True, "on"
        self.s.board.cec, self.s.board.ready, self.s.networks = 4, True, [On()]
        self.b.network = self.s.networks[0]
        self.assertNotIn(CEC, self.s.ways(self.a)[0])
        self.assertIn(CEC, self.s.ways(self.b)[1])
        self.s.board.ready = False  # only the wire is connected
        self.assertIn(CEC, self.s.ways(self.a)[1])


class Model(unittest.TestCase):
    def test_the_stick_says_its_model_itself(self):
        """Another model can have the same firmware, so the lists don't decide it."""
        s = session.Session()
        s.board, s.radio, s.settings, s.networks, s.pairing, s.save, s.waiting, s.starting = Sender(), None, dict(session.SETTINGS), [], None, False, False, None
        d = Device("", "", save=False, https=[])
        s.devices, s.current = [d], d
        s.learn(d, {"serial": "", "model": "AFTCL001", "build": "532N", "full_version": "2602000053220", "browser": ""})
        self.assertEqual((d.model, d.firmware()), ("AFTCL001", "532N"))


class Names(unittest.TestCase):
    def test_a_stick_without_a_serial_yet(self):
        d = Device("", "", save=False, https=[])
        self.assertEqual((d.title(), d.called()), ("Identifying\u2026", "Identifying\u2026"))
        d.arrived -= 100
        self.assertEqual(d.title(), "Not identified")
        d.model = "AFTCL001"
        self.assertEqual((d.title(), d.called(), d.known()), ("HD", "HD", ""))
        d.serial, d.number = "x", 1
        self.assertEqual((d.title(), d.called()), ("A", "HD A"))


if __name__ == "__main__":
    unittest.main()
