"""Settings fills the window: its sections on the left under a search box, and what is in them on the right."""
import os

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QIcon, QKeySequence
from PyQt5.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QShortcut, QVBoxLayout, QWidget

from openvega import VERSION
from openvega.core import report

from openvega.core.board import PINS
from openvega.core.names import ADAPTER, BOARD, WIFI
from openvega.core.network import port
from openvega.system import here as system
from openvega.desktop.style import GREY, icon, logo, picture
from openvega.core.tools import WORKING
from openvega.desktop.widgets import Choice, Switch, empty, label, row
from openvega.desktop.wiring import Wiring


def plain(words):
    return words.lower().replace("-", "")  # so "wifi" finds Wi-Fi


USB = """The Fire Stick sees the ESP32-S3 as Ethernet + USB keyboard. We can send non-standard HID keys over USB \
to produce the same inputs as a Fire TV remote. Useful if Bluetooth stops working."""


RADIO = """The ESP32-S3 can be a Bluetooth remote for the Fire Stick. To pair it, open a Fire Stick, pick Bluetooth under its remote and press Pair. The app buttons only work over Bluetooth."""
TV = """The ESP32-S3 can press buttons over HDMI (CEC), like a TV's own remote. Connect two wires from the Fire Stick's HDMI: pin 13 to the CEC pin, pin 17 to GND. \
Don't connect pin 18, it has 5 V. CEC has no Play/Pause, Alexa or app buttons, and can't hold two buttons."""
OWN = " Your computer's Bluetooth restarts when OpenVega starts and stops using it."


class Section(QWidget):
    def __init__(self, name, about="", find="", drawing=None):
        super().__init__()
        self.name, self.find, self.rows = name, find, QVBoxLayout()
        self.rows.setSpacing(0)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 22)
        whole.setSpacing(8)
        whole.addWidget(label(name, "title"))
        if about:
            whole.addWidget(label(about, "soft", wordWrap=True))
        if drawing:
            whole.addSpacing(6)
            whole.addWidget(drawing)
        whole.addLayout(self.rows)

    def add(self, words, *right, sign="", look="", find="", facts=()):
        """One line: its words on the left, what to click on the right, and facts about it below. find: other words that should find it."""
        line = QFrame(objectName="setting")
        first = row(*([QLabel(pixmap=picture(sign, GREY, 15))] if sign else []), label(words, look), None, *right)
        first.setContentsMargins(0, 0, 0, 0)
        if facts:
            top, table = QWidget(), QGridLayout()
            top.setLayout(first)
            top.setFixedHeight(42)
            table.setContentsMargins(23, 0, 0, 12)
            table.setHorizontalSpacing(12)
            table.setColumnMinimumWidth(0, 74)
            table.setColumnStretch(1, 1)
            for n, (name, value) in enumerate(facts):
                table.addWidget(label(name, "soft"), n, 0)
                table.addWidget(label(value), n, 1)
            whole = QVBoxLayout(line)
            whole.setContentsMargins(0, 0, 0, 0)
            whole.setSpacing(0)
            whole.addWidget(top)
            whole.addLayout(table)
        else:
            line.setLayout(first)
            line.setFixedHeight(42)
        line.find = plain(" ".join([self.name, self.find, words, find, *(f"{name} {value}" for name, value in facts)]))
        self.rows.addWidget(line)

    def search(self, words):
        """Show only the lines with all of these words. True if there are any."""
        lines = [self.rows.itemAt(n).widget() for n in range(self.rows.count())]
        for line in lines:
            line.setVisible(all(word in line.find for word in words))
        return any(not line.isHidden() for line in lines)


class Settings(QWidget):
    back, install, pin, own, forget = pyqtSignal(), pyqtSignal(), pyqtSignal(int), pyqtSignal(bool), pyqtSignal(object)  # pin: for CEC. own: this computer's Bluetooth

    def __init__(self, now, change):
        super().__init__()
        self.general, self.adapters, self.boards = Section("General"), Section("Network adapters"), Section("USB", USB, "microcontrollers", Wiring())
        self.show_firmware = Switch(now["show_firmware"], lambda on: change("show_firmware", on))
        self.general.add("Display firmware version next to name in sidebar", self.show_firmware)
        self.share = Switch(now.get("share", False), lambda on: change("share", on))
        self.general.add("Anonymous telemetry", self.share, find="usage errors reports")
        self.errors = Section("Errors")
        self.radio, self.tv, self.shown = Section("Bluetooth", RADIO + OWN * bool(system.remote), "microcontrollers remote"), Section("CEC emulator", TV, "microcontrollers hdmi"), None
        self.now = now
        self.picked, self.nothing = self.general, label("Nothing found.", "soft")

        self.search = QLineEdit(placeholderText="Search settings", clearButtonEnabled=True, textChanged=lambda: self.show_found())
        self.search.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.leave = QPushButton(icon("back", size=13), "Back", objectName="add", clicked=self.back.emit)
        self.buttons = {section: QPushButton(icon(sign, size=13) if sign else QIcon(), section.name, objectName="add", checkable=True, clicked=lambda _, s=section: self.open(s))
                        for section, sign in ((self.general, "settings"), (self.adapters, "network"), (self.errors, "warning"), (self.boards, ""), (self.radio, ""), (self.tv, ""))}
        self.boards_title = QPushButton(icon("chip", size=13), "Microcontrollers", objectName="add", clicked=lambda: self.open(self.boards))
        chips = [self.buttons[section] for section in (self.boards, self.radio, self.tv)]
        for button in chips:
            button.setProperty("sub", True)
        side = QFrame(objectName="side")
        side.setFixedWidth(190)
        left = QVBoxLayout(side)
        left.setContentsMargins(0, 6, 1, 0)
        left.setSpacing(0)
        left.addWidget(self.leave)
        box = row(self.search)
        box.setContentsMargins(8, 6, 8, 8)
        left.addLayout(box)
        for button in (self.buttons[self.general], self.buttons[self.adapters], self.buttons[self.errors], self.boards_title, *chips):
            left.addWidget(button)
        left.addStretch()
        name = row(QLabel(pixmap=logo(36)), 6, label("OpenVega", "head"), 6, label(VERSION, "soft"), None)
        name.setContentsMargins(11, 8, 8, 12)
        left.addLayout(name)

        inside = QWidget(maximumWidth=640)
        lines = QVBoxLayout(inside)
        lines.setContentsMargins(24, 14, 24, 14)
        lines.setSpacing(0)
        for section in self.buttons:
            lines.addWidget(section)
        lines.addWidget(self.nothing)
        lines.addStretch()
        middle = QWidget()
        around = QHBoxLayout(middle)
        around.setContentsMargins(0, 0, 0, 0)
        around.addStretch(1)
        around.addWidget(inside, 1000)
        around.addStretch(1)
        page = QScrollArea(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
        page.setWidget(middle)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        whole.addWidget(side)
        whole.addWidget(page, 1)
        QShortcut(QKeySequence("Esc"), self, self.back.emit, context=Qt.WidgetWithChildrenShortcut)
        self.show_errors()

    def show_errors(self, d=None):
        """What went wrong while OpenVega was open, newest first. Each one is reported with Report… where it happened."""
        empty(self.errors.rows)
        for e in reversed(report.ERRORS[-30:]):
            self.errors.add(e["line"], label(e["time"], "soft"))
        if not report.ERRORS:
            self.errors.add("No errors.", look="soft")
        self.show_found()

    def open(self, section):
        self.picked = section
        self.search.clear()
        self.show_found()

    def show_found(self):
        """The picked section, or while searching, everything that matches."""
        words = plain(self.search.text()).split()
        for section, button in self.buttons.items():
            found = section.search(words)
            section.setVisible(found if words else section is self.picked)
            button.setVisible(found or not words)
            button.setChecked(section is self.picked and not words)
        self.boards_title.setVisible(any(not self.buttons[section].isHidden() for section in (self.boards, self.radio, self.tv)))
        self.nothing.setVisible(all(section.isHidden() for section in self.buttons))

    def show_adapters(self, networks):
        """Every adapter, and whether it is free. New starts a hotspot on one."""
        empty(self.adapters.rows)
        known, found = {n.adapter: n for n in networks}, system.adapters()
        for a in sorted(found, key=lambda a: (a["internet"], a["kind"] != WIFI)):
            n = known.get(a["name"])
            used = (n.says() or "In use") if n and n.state != "off" else "In use" if a["internet"] else ""
            self.adapters.add(port(a), label(used, "soft"), sign="wifi" if a["kind"] == WIFI else "ethernet", look="soft" if used else "", find="hotspot", facts=self.about(a, n))
        if not found:
            self.adapters.add("No adapter found.", look="soft")
        self.show_found()

    @staticmethod
    def about(a, n):
        """What there is to know about an adapter. The board's own facts are in its own section."""
        facts = [("Name", a["name"]), ("Hardware", system.made_by(a["name"]))] if a["name"] != ADAPTER else []
        if a["kind"] != WIFI and a["name"] != ADAPTER:
            fast = system.speed(a["name"])
            facts.append(("Cable", ("Connected" + f", {fast} Mb/s" * bool(fast)) if system.cable(a["name"]) else "Unplugged"))
        if n and n.state == "on":
            facts.append(("Hotspot", ", ".join(x for x in (n.name, n.gateway) if x)))
        return [(name, value) for name, value in facts if value]

    def show_boards(self, board, before, stick):
        """The boards plugged in. before: the one used last time. stick: what to call the Fire Stick it is in."""
        empty(self.boards.rows)
        found = system.boards()
        for path in found:
            mine, need = path == board.port or board.working() and path == found[0], board.state()  # while installing, the port is not ours
            firmware = "Not checked yet"
            if mine:
                firmware = f"OpenVega, version {board.version}" if board.known else board.says() or {"allow": "Needs permission", "wait": WORKING, "install": "Not OpenVega's"}[need]
            facts = [("Firmware", firmware), ("Port", os.path.realpath(path))]
            if mine and board.known:
                facts.append(("Fire Stick", stick or "None"))
            click = []
            if path == found[0] and not board.working():
                click = [QPushButton("Install firmware", clicked=self.install.emit)]
            self.boards.add(BOARD, label("Detected", "soft"), *click, sign="usb", find="esp32 board com port", facts=facts)
        if before and before not in [path.name for path in found]:
            self.boards.add(BOARD, label("Not detected", "soft"), sign="usb", look="soft")
        elif not found:
            self.boards.add(f"No {BOARD} found.", look="soft")
        self.show_found()

    def show_remotes(self, board, remote, sticks):
        """The Bluetooth remote and the CEC wire. remote: what the Bluetooth remote is now. sticks: the ones it was paired with."""
        now = self.now.get("own_bluetooth"), board.known, board.version, board.pin, board.cec, remote is board, [(d.called(), bool(remote and d.bluetooth in remote.remotes)) for d in sticks]
        if now == self.shown:  # or an open list would close
            return
        self.shown, old = now, board.known and board.version < 4
        need = f"Needs new {BOARD} firmware. Install it under USB." if old else f"Needs an {BOARD}."
        empty(self.radio.rows)
        if system.remote:
            self.radio.add(f"Use this computer's Bluetooth instead of the {BOARD}", Switch(self.now.get("own_bluetooth", False), self.own.emit))
        if not remote:
            self.radio.add(need, look="soft")
        for d, (name, here) in zip(sticks, now[-1]):
            self.radio.add(name, label("Connected" if here else "Not connected", "soft"), QPushButton("Forget", clicked=lambda _, d=d: self.forget.emit(d)), find="fire stick pair")
        empty(self.tv.rows)
        if board.known and not old:
            pick = Choice()
            for pin in (0, *PINS):
                pick.addItem(f"GPIO {pin}" if pin else "Off", pin)
            pick.setCurrentIndex(max(0, pick.findData(board.pin)))
            pick.activated.connect(lambda _: self.pin.emit(pick.currentData()))
            self.tv.add("CEC pin", pick, find="gpio", facts=[("Fire Stick", "Connected" if board.cec else "Not found")] if board.pin else ())
        else:
            self.tv.add(need, look="soft")
        self.show_found()
