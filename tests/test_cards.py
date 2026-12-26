"""What a stick's page shows, for every model and firmware there is, without any window. Then, where there is a window, that it shows just that."""
import os
import tempfile
import unittest
from importlib.util import find_spec

os.environ["XDG_DATA_HOME"] = os.environ["LOCALAPPDATA"] = os.environ["OPENVEGA_DATA"] = tempfile.mkdtemp()  # never what is really kept on this computer

from openvega.core import cards, configs, firmware, look, pages, tools
from openvega.core.device import Device
from openvega.core.tools import FAILED, WAITING

NEEDS = {"tool": {"id", "icon", "name", "line", "waiting", "controls", "help"}, "problem": {"id", "name", "line", "colour", "report", "help"}, "patches": {"rows"}, "note": {"text", "look"}, "all": {"text", "open", "do"}}
CONTROLS = {"switch": {"on", "enabled", "do"}, "button": {"words", "enabled", "main", "do"}, "choice": {"items", "now", "enabled", "do"}, "pair": {"items", "now", "do"}, "words": {"words"}}


def sticks():
    """One of each model and firmware, as it is in different moments."""
    hotspot = type("Hotspot", (), {"state": "on", "board": False, "kind": "Ethernet", "sticks": {}, "adapter": "x", "label": lambda self: "Ethernet"})()
    for model in firmware.MODELS:
        for name in [*firmware.listed(model), "Unknown", "999N"]:
            for moment in ("seen before", "hotspot", "adb", "rooted", "waiting", "failed"):
                d = Device("", model, save=False, https=[])
                d.add("x", set={"Firmware": [f"{name} ({firmware.numbers().get(name, 0)})" if name in firmware.numbers() else name, "Confirmed"], **({"Developer Mode": ["On", "Assumed"]} if moment in ("adb", "rooted") else {})})
                d.network = hotspot if moment in ("hotspot", "waiting", "failed") else None
                d.endpoint = "usb" if moment in ("adb", "rooted") else ""
                d.patches = {"persistence": "current"} if moment == "rooted" else None
                for tool in tools.switched():
                    d.doing.go(tool.id, *{"waiting": (WAITING,), "failed": (FAILED, "why")}[moment]) if moment in ("waiting", "failed") else None
                yield f"{model} {name} {moment}", d


class Cards(unittest.TestCase):
    def test_every_card_is_one_that_can_be_drawn(self):
        count = 0
        for what, d in sticks():
            for custom in (False, True):
                view = cards.View()
                view.custom = custom
                made = cards.cards(d, view)
                self.assertTrue(made, what)
                for one in made:
                    count += 1
                    self.assertEqual(set(one) - {"kind"}, NEEDS[one["kind"]], what)
                    if one["kind"] == "tool":
                        self.assertIn(one["icon"], look.ICONS)
                    for control in [*one.get("controls", ()), *(c for row in one.get("rows", ()) for c in row["controls"])]:
                        self.assertEqual(set(control) - {"kind", "on"}, CONTROLS[control["kind"]] - {"on"}, what)
        self.assertGreater(count, 500)

    def test_every_tool_can_be_tried_on_every_firmware(self):
        """What isn't listed for a firmware is under All tools, closed until you open it."""
        for what, d in sticks():
            view = cards.View()
            closed = cards.cards(d, view)
            line = next((one for one in closed if one["kind"] == "all"), None)
            if line and not line["open"]:
                cards.do(None, d, view, line["do"], True)
            here = {one["id"] for one in cards.cards(d, view) if one["kind"] == "tool"}
            self.assertLessEqual({tool.id for tool in tools.switched() if not tool.finished(d.state())}, here, what)

    def test_something_is_sent_on_every_firmware(self):
        path = next(tool.post["turnstile"] for tool in tools.switched() if tool.post)
        for firmware_, own, wanted in (("20N", ["20N"], "20N"), ("102N", ["20N"], "20N"), ("999N", ["20N"], "20N"), ("90N", ["15N"], "15N"), ("532N", (), "15N"), ("505N", (), "20N"), (None, (), "20N")):
            self.assertEqual(configs.for_firmware(path, firmware_, own), path[wanted], firmware_)

    def test_help_that_is_named_exists(self):
        for tool in tools.every():
            for part in (tool.help, tool.failed, tool.about):
                self.assertTrue(not part or pages.helps(part), f"{tool.id}: {part}")

    @unittest.skipUnless(find_spec("PyQt5"), "no window here")
    def test_the_window_shows_what_the_core_says(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication, QLabel, QPushButton
        from openvega.desktop.simple import Simple
        from openvega.desktop.style import dress
        app = QApplication.instance() or QApplication([])
        dress(app)
        page = Simple()
        page.show()
        for what, d in sticks():
            page.show_stick(d)
            app.processEvents()
            seen = {x.text() for kind in (QLabel, QPushButton) for x in page.findChildren(kind) if x.isVisibleTo(page)}
            for one in cards.cards(d, page.view):
                wanted = {one.get("name"), one.get("line"), one.get("text"), *(c.get("words") for c in one.get("controls", ()))} - {None, ""}
                self.assertLessEqual(wanted, seen, what)


if __name__ == "__main__":
    unittest.main()
