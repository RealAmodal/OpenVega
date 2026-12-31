"""The window. What it shows of the sticks and what its buttons do to them is in core/session.py; this is only how it looks."""
import os
import sys
import time

from PyQt5.QtCore import QLockFile, QPoint, QProcess, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFontDatabase, QIcon, QPalette, QTextCursor
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import (
    QApplication, QFrame, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QStackedWidget, QTabWidget, QToolButton, QVBoxLayout)

from openvega import HOME
from openvega.core import adb, cards, custom_os, log, report, tools, update
from openvega.core.device import USER, pretty_action, pretty_key, saved
from openvega.core.names import ADAPTER, BLUETOOTH, BOARD, TURNSTILE, USB
from openvega.core.pages import facts
from openvega.core.presses import COMBOS
from openvega.core.session import REFUSED, Session, read_csv
from openvega.core.tools import FAILED, WORKING
from openvega.core.work import Ask
from openvega.desktop.configs_view import Configs
from openvega.desktop.guide import Guide
from openvega.desktop.https_view import HttpsPage
from openvega.desktop.keyboard import Above, Keyboard
from openvega.desktop.log import LogBar
from openvega.desktop.loop import Loop
from openvega.desktop.pages import Facts, History, Scrolls, Tools
from openvega.desktop.remote import Remote
from openvega.desktop.settings import Settings
from openvega.desktop.side import ADB, HELP, STATUS, Adb, Side
from openvega.desktop.simple import Simple
from openvega.desktop.status import Help, Status, helps
from openvega.desktop.style import AMBER, dress, icon, picture
from openvega.desktop.topbar import TopBar, edges
from openvega.desktop.widgets import Choice, NameBox, Problem, ReportView, Table, card, column, label, row
from openvega.system import here as system

LOGO = HOME / "logo/OpenVega-Rounded.svg"
STRIP = 38  # how wide the folded sidebar is


class Window(QMainWindow, Session):
    errored = pyqtSignal()  # OpenVega itself went wrong, maybe in another thread

    def __init__(self, devices, watch=True, save=True):
        super().__init__(windowTitle="OpenVega")
        self.setWindowFlag(Qt.FramelessWindowHint)  # its bar at the top is ours, see topbar.py
        self.shell, self.updated, self.updates, self.getting = None, False, [], False
        self.begin(Loop(self), devices, save)

        # left: each hotspot that is on with its Fire Sticks inside, then the other Fire Sticks
        self.options = Settings(self.settings, self.change_setting)
        self.options.install.connect(self.install_board)
        self.options.pin.connect(self.board.use_pin)
        self.options.own.connect(self.use_own_bluetooth)
        self.options.forget.connect(self.unpair)
        self.options.back.connect(lambda: self.show_settings(False))
        self.side = Side(
            self.fold_side, self.show_new, self.open_adb, lambda: self.show_page(self.side.tools), self.show_help, self.show_status, lambda: self.show_settings(True))
        self.adb = Adb(self.connect_adb, self.install_adb, self)
        self.side.picked.connect(self.open_stick)
        self.side.replug.connect(self.replug)
        self.side.link.connect(self.link)
        self.side.remote.connect(self.choose_remote)

        self.told = ""  # the last problem with the ESP32-S3 that was shown
        self.remote_open = None  # the stick, and whether buttons could be sent to it, when the remote was last opened or closed by itself
        self.came = None  # the last stick that New found
        self.had = []  # the ones that were there before New was clicked

        # right: the picked stick, or nothing
        self.name = NameBox(objectName="name", placeholderText="Name", editingFinished=self.rename_open)
        plain = self.name.palette()
        plain.setColor(QPalette.PlaceholderText, plain.color(QPalette.Text))  # until it is named, its letter is its name
        self.name.setPalette(plain)
        self.name.textChanged.connect(self.fit_name)
        self.header = QFrame(objectName="header")
        self.views = [QPushButton(words, objectName="way", checkable=True, clicked=lambda _, on=on: self.show_advanced(on)) for on, words in ((False, "Simple"), (True, "Advanced"))]
        for button, end in zip(self.views, ("left", "right")):
            button.setProperty("end", end)
            button.setMinimumWidth(84)
        ways = row(*self.views)
        ways.setSpacing(0)
        line = row(self.name, None)
        line.addLayout(ways)
        self.header.setLayout(line)
        self.header.layout().setContentsMargins(0, 5, 0, 5)

        self.lost_text = label()
        self.lost_bar = card(row(
            QLabel(pixmap=picture("warning", AMBER, 16)), self.lost_text, None,
            QPushButton("It rebooted", clicked=lambda: self.answer("Marked rebooted")),
            QPushButton("I unplugged it", clicked=lambda: self.answer("Marked unplugged")),
            QToolButton(text="✕", toolTip="Dismiss", clicked=lambda: self.answer(None))), look="ask", margin=6)
        self.lost_bar.hide()

        self.search = QLineEdit(placeholderText="Search buttons and actions", clearButtonEnabled=True)
        self.inputs, self.count = Choice(), label(look="soft")
        self.bindings = Table(["Button", "Hold", "Does", "From", "Status"])
        self.bindings.stretch(2)
        self.search.textChanged.connect(self.bindings.view.setFilterFixedString)
        self.search.textChanged.connect(lambda: self.show_count())
        self.inputs.currentTextChanged.connect(lambda: self.show_bindings())

        self.output = QPlainTextEdit(readOnly=True)
        self.output.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.who = Choice()
        self.who.addItems(["VDA shell", "Root shell"])
        self.who.currentTextChanged.connect(lambda: self.close_shell())
        self.command = QLineEdit(returnPressed=self.send)
        self.command.setFont(self.output.font())
        self.https = HttpsPage()
        self.configs = Configs()
        self.configs.turned.connect(self.turn_config)
        self.configs.edited.connect(self.config_edited)
        self.configs.post.connect(self.send_post)
        self.configs.refused.connect(self.problem)
        self.history, self.simple = History(*self.about_history()), Simple()
        self.first = column(self.simple, self.history, margin=0)  # the tools, and under them what happened
        self.first.layout().setSpacing(0)
        self.first.layout().addStretch(1)
        self.simple.asked.connect(self.do)
        self.simple.reported.connect(self.show_reports)
        self.history.asked.connect(self.report_line)
        self.errored.connect(self.offer_error)
        report.listeners.append(self.errored.emit)  # from any thread: the signal brings it here
        self.remote = Remote(self.show_panels)
        self.configs.picked.connect(self.remote.point)
        self.facts = Facts(self.fold_facts, self.remote, self.show_panels)
        self.keyboard = Keyboard(self.remote.can, lambda: self.remote.way, lambda: self.remote.picture.bound)
        self.keyboard.pressed.connect(self.remote.press)
        self.remote.look.connect(self.look_for_ways)
        self.remote.send.connect(self.press_button)
        self.remote.chosen.connect(lambda way: self.keyboard.update())
        self.remote.picked.connect(self.way_picked)
        self.remote.pair.connect(self.pair)
        self.board.done.connect(self.remote.done)
        if self.radio:
            self.radio.done.connect(self.remote.done)
        self.remote.combo.connect(self.combo)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.document().setDocumentMargin(0)
        self.tabs = QTabWidget(documentMode=True, iconSize=QSize(14, 14))
        self.tabs.tabBar().setDrawBase(False)
        self.tab = 0  # the first one the stick has, until another is chosen
        self.tabs.currentChanged.connect(lambda n: setattr(self, "tab", n))
        for sign, name, page in (
                ("cards", "Configs", self.configs),
                ("https", "HTTPS", self.https),
                ("history", "History", column(row(None, *self.about_history()), self.log, margin=0)),
                ("buttons", "Key bindings", column(row(self.search, self.inputs, self.count), self.bindings, margin=0)),
                ("shell", "Shell", column(self.output, row(self.who, self.command), margin=0))):
            page.layout().setContentsMargins(0, 14, 0, 8)
            self.tabs.addTab(page, icon(sign), name)

        self.pages = QStackedWidget()
        self.help = Help(HELP)
        self.pages.addWidget(self.help)  # also there while nothing is open, so it is the first thing people see
        self.pages.addWidget(Scrolls(column(self.header, self.first, self.tabs, margin=0)))
        self.status = Status(STATUS)
        self.pages.addWidget(self.status)
        self.guide = Guide(self.board)
        self.guide.prepare.connect(self.prepare_board)
        self.guide.start.connect(self.start_network)
        self.guide.chosen.connect(self.open_stick)
        self.pages.addWidget(self.guide)
        self.pages.addWidget(Tools())
        self.split = QSplitter(childrenCollapsible=False, handleWidth=1)
        self.split.addWidget(self.side)
        right = column(self.lost_bar, self.pages, margin=0)
        right.layout().setContentsMargins(16, 7, 16, 0)
        self.live = LogBar()
        self.live.moved.connect(self.place_card)
        middle = column(right, self.live, margin=0)
        middle.layout().setSpacing(0)
        middle.layout().setStretch(0, 1)
        self.beside = QSplitter(childrenCollapsible=False, handleWidth=1)  # the page, and the details with the remote
        self.beside.addWidget(middle)
        self.beside.addWidget(self.facts)
        self.split.addWidget(Above(self.beside, self.keyboard))
        self.split.setSizes([150, 970])
        self.beside.setSizes([730, 240])
        self.beside.setStretchFactor(0, 1)
        self.side.setMinimumWidth(140)
        self.facts.setMinimumWidth(215)
        self.beside.splitterMoved.connect(self.facts.drag)
        for part in (self.facts, self.keyboard):
            part.hide()
        self.split.setStretchFactor(1, 1)
        self.main = QStackedWidget()  # everything, or Settings instead
        self.main.addWidget(self.split)
        self.main.addWidget(self.options)
        whole = QFrame(objectName="window")
        inside = QVBoxLayout(whole)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(0)
        inside.addWidget(TopBar(self, self.side.fold, self.facts.fold))
        inside.addWidget(self.main, 1)
        self.card = Problem(turned=self.keep_card)  # what went wrong that isn't about one tool. It lies over the bottom of every page, so nothing moves for it
        self.card.setParent(whole)
        self.card.moving.valueChanged.connect(self.place_card)  # it opens upwards
        self.card.hide()
        self.setCentralWidget(whole)
        self.edges = edges(self)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().messageChanged.connect(lambda text: self.statusBar().setVisible(bool(text)))  # only there while it says something
        self.statusBar().hide()
        self.resize(1120, 640 + self.live.sizeHint().height())
        self.show_list(self.devices[0] if self.devices else None)
        self.show_networks()

        if watch:
            self.watch()

    # what goes on with the sticks: each of these is asked for by core/session.py
    # what the user does
    def rename_open(self):
        if self.current:
            self.rename(self.current, self.name.text())

    def do(self, d, what, value=None, password=None):
        """A control on the stick's page. What it does: core/cards.py."""
        need = cards.do(self, d, self.simple.view, what, value, password)
        if need:
            self.simple.needs(d, what, need)
        if d is self.current:
            self.simple.again(d)

    def show_lost(self, device):
        """One stopped responding. None: it is over."""
        self.lost_text.setText(f"<b>{device.called()}</b> stopped responding. What happened?" if device else "")
        self.lost_bar.setVisible(bool(device))

    def show_found(self, device):
        """A stick said who it is. Under New it opens, unless it was there before New was clicked."""
        new = self.side.new.isChecked()
        found = device.model and (self.waiting or self.idle()) and not (new and device in self.had)
        if found and new:
            self.came = device
        self.show_list(device if found else self.current)

    def show_started(self):
        self.show_settings(False)

    def show_https(self, d):
        self.https.show_stick(d.https, d.serial)
        self.show_tabs()

    def pressed(self, d, status):
        if self.remote.way == TURNSTILE:
            self.remote.done(status == 200)
            if status in REFUSED:  # Turnstile has a key from before, so it doesn't take ours
                self.problem("Remote failed", more=helps(next(tool.failed for tool in tools.switched() if tool.failed)))

    def confirm(self, question, yes, then):
        if self.ask_first(question, yes):
            then()

    def about_history(self):
        """The buttons beside History, wherever it is."""
        return QPushButton(icon("reset"), "Mark as factory reset", clicked=self.reset), QPushButton(icon("bin"), "Delete", clicked=lambda: self.delete(self.current))

    def install(self, names, done):
        if not system.can_install():
            self.problem(f"{names} is missing", "Install it with your package manager.")
            return done(False)
        before = system.packages()

        def ended(child):
            system.remember(system.packages() - before)
            self.statusBar().showMessage(f"Installed {names}." if child.code == 0 else "", 8000)
            if child.code:
                self.problem(f"{names} was not installed", system.REFUSED.get(child.code, ""))
            done(child.code == 0)
        self.statusBar().showMessage(f"Installing {names}…")
        self.loop.run(system.install_command(names), lambda line: None, ended)

    def install_adb(self):
        self.adb.get_adb.setEnabled(False)
        self.install("adb", self.adb_done)

    def adb_done(self, _):
        self.adb.get_adb.setEnabled(True)
        self.show_adb()

    def load_log(self, path):
        device, new = self.open_log(path)
        if device is None:
            return
        self.show_list(device)
        self.show_device()
        self.tabs.setCurrentWidget(self.https)
        self.statusBar().showMessage(f"{new} new requests added to {device.called()}.", 8000)

    # hotspots, and the sticks on them
    def draw_networks(self):
        self.fill_list()
        self.options.show_adapters(self.networks)
        d = self.board_stick()
        inside = d.called() if d and d.known_again() else "Connected" if self.board.ready else ""
        self.options.show_boards(self.board, self.settings.get("board"), inside)
        if self.current:
            self.show_header()
            self.show_overview()
        self.show_guide()

    def start_network(self, adapter):
        if adapter["name"] == ADAPTER and not self.board.known:  # the guide says what it needs first
            return self.guide.again(adapter=ADAPTER, now=None)
        need = system.missing(adapter["kind"])
        if need:
            if self.ask_first(f"{adapter['kind']} hotspot requires {', '.join(need)}.", "Install"):
                self.install(" ".join(need), lambda ok: ok and self.start_network(adapter))
            return
        super().start_network(adapter)

    # an ESP32-S3
    def show_board(self):
        """It was plugged in or pulled out, on this side or the stick's."""
        self.board_changed()
        wrong = self.board.doing.why("firmware") if self.board.doing.state("firmware") == FAILED else ""
        if wrong != self.told:
            self.told = wrong
            self.problem(f"{BOARD} firmware failed" if wrong else "", wrong)
        self.show_remotes()
        self.show_networks()

    def install_board(self):
        """Put OpenVega's firmware on it, whatever is on it now. That takes esptool."""
        self.board.look()
        if self.board.locked or not self.board.port or system.program("esptool"):
            super().install_board()
        elif self.ask_first(f"Installing the {BOARD} firmware requires esptool.", "Install"):
            self.install("esptool", lambda ok: ok and self.board.install())

    def combo(self, name):
        """Buttons held together. Some ask first."""
        d, question = self.current, COMBOS[name]["ask"]
        if question and not self.ask_first(question, name) or d is not self.current:
            return
        self.remote.press(name)
        if name == "Reset" and self.remote.now == name:
            self.reset_was_sent(d)

    def ask_first(self, question, yes):
        box = QMessageBox(QMessageBox.Question, "OpenVega", question, parent=self)
        go = box.addButton(yes, QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec_()
        return box.clickedButton() is go

    # updates
    def offer(self, release, quiet):
        if release:
            self.side.version = f"Update to {release['tag_name'][1:]}"
            self.side.newer.setText("" if self.side.folded else self.side.version)
            self.side.newer.clicked.connect(lambda: self.update_to(release))
            self.updates.append(self.side.newer)
            self.side.newer.show()
        if quiet:
            self.updates.append(QPushButton("Install", clicked=lambda: self.update_to(quiet)))
            self.options.general.add(f"Pre-release {quiet['tag_name'][1:]}", self.updates[-1])
        self.fill_list()

    def update_to(self, release):
        changed = update.changed()
        more = f"\nand {len(changed) - 8} more" if len(changed) > 8 else ""
        if changed and not self.ask_first("Your current version has custom changes:\n\n" + "\n".join(changed[:8]) + more + f"\n\nThe update replaces them. A backup of your current version is kept in {update.BACKUP.name}.", "Update"):
            return
        self.getting = True
        self.fill_list()

        def ended(wrong):
            self.getting = False
            self.fill_list()
            if wrong:
                self.problem("Update failed", wrong)
            else:
                self.updated = self.close()
        update.get(self.loop, release, ended)

    # the configs of a stick
    def problem(self, title, why="", report=None, more=""):
        """Anything that went wrong and isn't about one tool, on every page in the same place. Without a title it goes."""
        if title:
            log.write("openvega", f"{title}. {why}".strip(". "))
        self.card.say(title, why, report, more)
        self.keep_card()

    def keep_card(self, *_):
        """In its place, for another 30 seconds."""
        self.place_card()
        self.shown = mine = object()  # a newer one has its own time
        QTimer.singleShot(30000, lambda: self.shown is mine and self.card.hide())

    def place_card(self, *_):
        wide = min(620, self.width() - 32)
        self.card.resize(wide, self.card.layout().totalHeightForWidth(wide) if self.card.layout().hasHeightForWidth() else self.card.sizeHint().height())
        floor = self.height() if self.main.currentWidget() is self.options else self.live.mapTo(self, QPoint()).y()  # above the log, which Settings doesn't have
        self.card.move((self.width() - wide) // 2, floor - self.card.height() - 16)
        self.card.raise_()

    def preview_error(self):
        """Report… on OpenVega's own error: the newest one, shown first."""
        made = ReportView.ask(self, report.crash(report.ERRORS[-1]))
        if not made:
            return False
        report.deliver(made)
        QTimer.singleShot(3000, self.card.hide)
        return True

    def report_line(self, what, event):
        """Handle Report... or Dismiss on a history entry: send its stored report, or discard it."""
        made = what == "report" and ReportView.ask(self, event["report"], later=True)
        if made:
            report.deliver(made)
        if made or what == "dismiss":
            self.current.settle(event, bool(made))
            self.show_reports()
            self.simple.show_stick(self.current)

    def show_reports(self):
        """Refresh the history entry and the sidebar dot after a report was sent or dismissed."""
        self.fill_list()
        self.history.show_stick(self.current)

    def offer_error(self):
        """OpenVega itself went wrong, with Report… while telemetry is off."""
        if not self.card.isVisible():
            self.problem("Something went wrong", report=None if report.sharing else self.preview_error)

    def show_configs(self):
        d = self.current
        if d:
            self.configs.show_stick(d, bool(d.network and d.network.state == "on"))
            self.remote.show_binds({key: does[0] for key, does in ((k[4:], v) for k, v in d.state().items() if k.startswith("key:")) if does[0] != "Stock"})
            self.keyboard.update()

    # the remote
    def show_ways(self):
        d = self.current
        self.options.show_remotes(self.board, self.bluetooth(), [one for one in self.devices if one.bluetooth])
        if d:
            there, ready, is_custom = self.ways(d)
            usable = bool(ready)
            self.remote.show_stick(d, there, ready, set(custom_os.KEYS) if is_custom else None, lambda way: self.about_way(d, way))
            if (d, usable) != self.remote_open:  # only when that changes, so opening or closing it by hand still counts
                self.remote_open = (d, usable)
                self.facts.show_part(self.remote, usable)
            self.keyboard.update()

    def way_picked(self, way):
        """By hand, so a password window is expected."""
        if way == USB and self.board.locked:
            self.prepare_board()

    def pair(self):
        """This computer can need something for it first."""
        need = system.missing(BLUETOOTH) if self.bluetooth() is self.radio and not self.radio.on() else []
        if not need:
            super().pair()
        elif self.ask_first(f"Bluetooth on this computer requires {', '.join(need)}.", "Install"):
            self.install(" ".join(need), lambda ok: ok and self.pair())

    def press_button(self, way, key):
        sent = self.press(way, key)
        if sent is not None:  # otherwise the answer is still coming
            self.remote.done(sent)

    def show_overview(self):
        d = self.current
        known, serial = facts(d)
        self.facts.fill(known, d.serial, serial)
        self.history.show_stick(d)
        self.simple.show_stick(d)
        self.show_configs()
        log = d.log()
        if log != self.log.toPlainText():  # don't scroll away from what is being read
            self.log.setPlainText(log)
            self.log.moveCursor(QTextCursor.End)
            self.log.moveCursor(QTextCursor.StartOfLine)
        self.show_tabs()
        self.show_guide()

    def connect_adb(self, address):
        address = address.strip()
        if address:
            answer = adb.adb("connect", address if ":" in address else address + ":5555") or "adb did not answer."
            self.adb.said(answer.strip())

    # what is on screen
    def show_adb(self):
        """adb itself and connecting are both in the window behind the + beside ADB only."""
        online = bool(self.current and self.current.endpoint)
        self.adb.show_adb(bool(system.program("adb")))
        way = bool(self.current and not online and self.helper_way(self.current))
        self.command.setEnabled((online or way) and not self.asking)
        self.command.setPlaceholderText("Root shell through the root helper" if way else "" if online else f"Not connected. Use + beside {ADB}.")
        self.who.setVisible(bool(online and self.current.root_helper))

    def open_adb(self):
        self.adb.said("")
        self.show_adb()
        self.adb.open()

    def fold_side(self):
        """Shrink the sidebar to its icons, or bring it back. The page in the middle gets the space."""
        side, sizes, hide = self.side, self.split.sizes(), not self.side.folded
        if hide:
            side.wide = sizes[0]
        side.set_folded(hide)
        side.setFixedWidth(STRIP) if hide else (side.setMinimumWidth(140), side.setMaximumWidth(16777215))
        now = STRIP if hide else side.wide
        self.split.setSizes([now, sizes[1] + sizes[0] - now])

    def fold_facts(self):
        self.facts.set_folded(not self.facts.folded)
        self.show_panels()

    def show_panels(self):
        """The sidebar on the right, the keyboard under it, and the buttons in the bar at the top. Only where they are of use."""
        main = self.main.currentWidget() is self.split
        show, sizes = bool(self.current) and not self.facts.folded, self.beside.sizes()
        if show == self.facts.isHidden():
            if not show and self.isVisible():
                self.facts.wide = sizes[1]
            self.facts.setVisible(show)
            if show and self.isVisible():  # as wide as it was before
                self.beside.setSizes([sizes[0] - self.facts.wide, self.facts.wide])
        full = show and not self.remote.isHidden() and self.remote.full.isChecked()
        self.keyboard.hold(self.remote.lend()) if full else self.remote.take_back()
        self.keyboard.setVisible(full)
        self.facts.fit()
        self.side.fold.setVisible(main)
        self.facts.fold.setVisible(main and bool(self.current))

    def show_settings(self, on):
        self.main.setCurrentWidget(self.options if on else self.split)
        self.show_panels()
        self.place_card()
        if on:
            self.options.show_errors(self.current)
            self.options.setFocus()

    # New: connect a stick, see what works on it, and be led through it
    def show_new(self):
        self.had = [d for d in self.devices if d.network and d.model]
        self.show_page(self.side.new)

    def open_stick(self, device):
        self.show_list(device)

    def show_guide(self):
        if self.side.new.isChecked():
            self.guide.refresh(self.networks, [d for d in self.devices if d.network])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place_card()
        for edge in self.edges:
            edge.place(self.width(), self.height(), self.isMaximized() or self.isFullScreen())

    def show_list(self, select=None):
        """Fill the panel again, then show this stick, or else nothing."""
        if select in self.devices:
            if select is not self.current:
                self.close_shell()
            self.current, self.waiting = select, False
            for button in (self.side.new, self.side.tools, self.side.help, self.side.status):
                button.setChecked(False)
        else:
            self.side.new.setChecked(self.side.new.isChecked() or bool(select and select is self.came))  # the one New found is gone: connect it again
            self.current = None
        self.fill_list()
        self.show_panels()
        self.show_device() if self.current else self.pages.setCurrentIndex(3 if self.side.new.isChecked() else 4 if self.side.tools.isChecked() else 2 if self.side.status.isChecked() else 0)
        self.show_guide()

    def show_page(self, button):
        self.close_shell()
        for other in (self.side.new, self.side.tools, self.side.help, self.side.status):
            other.setChecked(other is button)
        self.show_list(None)

    def show_help(self):
        self.show_page(self.side.help)
        self.help.look()

    def show_status(self):
        self.show_page(self.side.status)
        self.status.look()

    def idle(self):
        """Nothing is open, so a stick that turns up can be shown."""
        return not (self.current or self.side.tools.isChecked() or self.side.help.isChecked() or self.side.status.isChecked())

    def fill_list(self):
        self.side.show_groups([(who, [(d, *self.in_list(d)) for d in sticks]) for who, sticks in self.groups()], self.current,
                              (self.board, self.board_network(), self.uses(), self.hanging(), self.could_be(), self.connections()), [d for d in self.devices if d.known_again()])
        for button in self.updates:  # updating is disabled while a job is running, like the other actions
            button.setEnabled(not (self.getting or self.board.working() or any(d.doing.which(WORKING) for d in self.devices)))

    def change_setting(self, name, value):
        super().change_setting(name, value)
        self.fill_list()

    def show_device(self):
        d, state = self.current, self.current.state()
        self.pages.setCurrentIndex(1)
        self.show_header()
        self.show_ways()
        self.https.show_stick(d.https, d.serial)
        short = state["Firmware"][0].split()[0]
        self.rows = [r for r in read_csv(d.model, "bindings.csv") if short in r["firmware"].split()]
        self.inputs.blockSignals(True)
        chosen = self.inputs.currentText()
        self.inputs.clear()
        self.inputs.addItems(["All inputs", *sorted({r["input"] for r in self.rows})])
        self.inputs.setCurrentIndex(max(0, self.inputs.findText(chosen)))
        self.inputs.blockSignals(False)
        self.show_bindings()
        self.show_overview()
        self.show_adb()

    def show_tabs(self):
        """Only the tabs that have something in them for this stick. The one you chose stays open, or else the first."""
        d, chosen = self.current, self.tab
        there = (bool(d.model and d.network), bool(d.https or d.network), True, bool(self.rows),  # configs need a hotspot. An old HTTPS log stays readable
                 bool(d.endpoint) or d.state()["Developer Mode"][0] == "On")
        for n, has in enumerate(there):
            self.tabs.setTabVisible(n, has)
        self.tabs.setCurrentIndex(chosen if there[chosen] else there.index(True))
        self.tab = chosen
        self.tabs.tabBar().setVisible(sum(there) > 1)
        self.tabs.setVisible(self.settings["advanced"])
        self.first.setVisible(not self.settings["advanced"])
        for button, on in zip(self.views, (False, True)):
            button.setChecked(self.settings["advanced"] is on)

    def fit_name(self):
        """As wide as the name, so the pencil sits right beside it."""
        self.name.ensurePolished()
        self.name.setFixedWidth(min(430, self.name.fontMetrics().horizontalAdvance(self.name.text() or self.name.placeholderText()) + 52))

    def show_header(self):
        d = self.current
        if not self.name.hasFocus():  # never wipe a name being typed
            self.name.setText(d.name)
            self.name.setPlaceholderText(d.title())
            self.fit_name()

    def show_bindings(self):
        state, only, rows = self.current.state(), self.inputs.currentText(), []
        for r in self.rows:
            if only not in ("All inputs", r["input"]):
                continue
            now, known = state.get("key:" + r["key"], ["Stock", ""])
            changed = now != "Stock" and not r["action"]
            hold = int(r["hold_ms"])
            rows.append((pretty_key(r["key"]), (f"{hold / 1000:g} s" if hold else "", hold),
                         now if changed else pretty_action(r["action"]), r["input"], "Overridden" if changed else "Stock"))
        rows.sort(key=lambda r: (r[4], r[2] == pretty_action("")))  # changed first, then buttons that do something
        bold = {n for n, r in enumerate(rows) if r[4] == "Overridden"}
        self.bindings.fill(rows, bold)
        self.show_count()

    def show_count(self):
        self.count.setText(f"{self.bindings.view.rowCount()} bindings")

    def show_advanced(self, on):
        self.change_setting("advanced", on)
        self.show_tabs()

    # root and the patches
    def show_work(self, d):
        if d is self.current:
            self.show_overview()
            self.show_adb()

    # a custom OS
    # shell
    def send_helper(self, d, way, text):
        if way == "network":
            if d.serial not in self.keys:
                words, ok = QInputDialog.getText(self, "Root helper", "Password", QLineEdit.Password)
                if not ok:
                    return
                self.keys[d.serial] = words
            way = self.helper_at(d, self.keys[d.serial])
        self.output.appendPlainText("# " + text)
        self.command.clear()
        ask = Ask(self.loop, way, text, lambda: (self.asking.remove(ask), self.show_adb()))
        ask.heard.connect(lambda line: d is self.current and self.output.appendPlainText(line))
        ask.said.connect(lambda words, wrong: self.helper_said(d, words, wrong))
        self.asking.append(ask)
        ask.start()
        self.show_adb()

    def helper_said(self, d, words, wrong):
        if wrong:
            self.keys.pop(d.serial, None)  # it asks again next time
        if d is self.current and words:
            self.output.appendPlainText(words)

    def send(self):
        text, root = self.command.text(), self.who.currentText() == "Root shell"
        d = self.current
        way = self.helper_way(d) if text.strip() and not self.asking else None
        if way:
            return self.send_helper(d, way, text)
        if not d.endpoint or (root and not d.root_helper):
            return
        if self.shell is None:
            self.shell = QProcess(self)
            self.shell.setProcessChannelMode(QProcess.MergedChannels)
            self.shell.readyRead.connect(lambda p=self.shell: self.output.appendPlainText(bytes(p.readAll()).decode(errors="replace").rstrip("\n")))
            self.shell.start(adb.where(), ["-s", d.endpoint, "shell", *([d.root_helper, "/bin/sh"] if root else [])])
        self.output.appendPlainText(("# " if root else "$ ") + text)
        self.shell.write((text + "\n").encode())
        self.command.clear()

    def close_shell(self):
        for ask in self.asking:  # the command keeps running on the stick
            ask.stop()
        if self.shell:
            shell, self.shell = self.shell, None
            shell.blockSignals(True)
            shell.kill()
            shell.waitForFinished(1000)
        self.output.clear()

    def come_forward(self):
        """OpenVega was started again, so show this window instead."""
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        count = sum(len(n.sticks) for n in self.networks)
        if count and not self.ask_first(f"{count} connected. Closing stops the hotspot.", "Close"):
            return event.ignore()
        self.close_shell()
        self.end()
        event.accept()


def already_open(lock, door):
    """Only one OpenVega at a time. If there is one, it is told to come forward."""
    lock.setStaleLockTime(0)  # left over from a crash: free again
    if lock.tryLock(0) or lock.error() != QLockFile.LockFailedError:
        return False
    for _ in range(30):  # it may still be starting
        other = QLocalSocket()
        other.connectToServer(door)
        if other.waitForConnected(100):
            break
        time.sleep(.1)
    return True


def main():
    app = QApplication(sys.argv)
    report.catch()
    USER.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock, door = QLockFile(str(USER.parent / "open.lock")), system.door()
    if already_open(lock, door):
        return 0
    app.setDesktopFileName("openvega")
    app.setWindowIcon(QIcon(str(LOGO)))
    dress(app)
    window = Window(saved())
    window.show()
    window.help.look()  # the newest Help, since it is the first page people see
    QLocalServer.removeServer(door)
    again = QLocalServer()
    again.setSocketOptions(QLocalServer.UserAccessOption)
    again.newConnection.connect(lambda: (again.nextPendingConnection().deleteLater(), window.come_forward()))
    again.listen(door)
    if system.NAME == "Linux":
        update.look(window.loop, window.offer)
    code = app.exec_()
    if window.updated:
        try:
            update.put()
        except OSError:
            log.error("openvega")
        lock.unlock()
        os.execv(sys.executable, [sys.executable, str(HOME.parent / "openvega_gui.py")])
    return code


if __name__ == "__main__":
    sys.exit(main())
