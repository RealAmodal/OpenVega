"""The configs of one Fire Stick: a list with toggles, and one of them opened."""
import json
from pathlib import Path

from PyQt5.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFontDatabase, QPainter, QPainterPath, QPalette, QPen
from PyQt5.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from openvega.core import configs
from openvega.core import tools
from openvega.core.own_configs import One, every, free
from openvega.desktop.side import stick_picture
from openvega.desktop.style import GREEN, icon, mix, picture
from openvega.desktop.widgets import Press, Problem, Switch, Table, empty, label, row

from openvega.core.https import table
CALLED = {r["id"]: r["name"] for r in table("requests.csv")}  # empty until the notes are checked
ENDING = "OpenVega config (*.openvega)"


class Pill(Press):
    """One config in the list. It fills up with green as the stick asks for what is in it, and stays green when switched off, because the stick still has it."""

    def __init__(self, one, d, page):
        super().__init__(lambda: page.open(one.id), objectName="pill")
        self.setFixedHeight(46)
        have, self.on = d.configs, one.id in d.configs["on"]
        parts, asked = configs.answers(one.data), have["asked"].get(one.id, {})
        self.fits, self.over = configs.fits(one.data, d.model, d.version()), False
        self.part = sum(part in asked for part in parts) / len(parts) if parts else 0
        inside = QHBoxLayout(self)
        inside.setContentsMargins(14, 0, 16, 0)
        inside.setSpacing(10)
        self.name = label(one.name)
        if self.fits:
            self.switch = Switch(self.on, lambda on: page.turned.emit(one, on))
            self.switch.setEnabled(not one.wrong)
            inside.addWidget(self.switch)
        inside.addWidget(self.name)
        inside.addStretch()
        if one.wrong:
            inside.addWidget(QLabel(pixmap=picture("warning", "#ff6b73", 16), toolTip=one.wrong))
        elif not self.fits:
            sticks = list(one.data["fits"].items())
            for n, (model, firmware) in enumerate(sticks):
                inside.addWidget(QLabel(pixmap=stick_picture(model, self.devicePixelRatioF())))
                if firmware != (sticks + [("", "")])[n + 1][1]:  # once for all the sticks it's the same for
                    inside.addWidget(label(" ".join(firmware), "small"))
        else:
            binds, posts = one.data.get("binds", ()), one.data.get("posts", ())
            if binds:
                inside.addWidget(label(f"{len(binds)} bind" + "s" * (len(binds) != 1), "small", enabled=self.on))
            if posts:
                inside.addWidget(label("POST", "small", enabled=self.on))
        self.light(False)

    def light(self, over):
        page, text = self.palette().color(QPalette.Window), self.palette().color(QPalette.WindowText)
        self.over = over
        self.name.setStyleSheet(f"color: {mix(page, text, 1 if self.on else .75 if over else .34)}")
        self.update()

    def enterEvent(self, _):
        self.light(True)

    def leaveEvent(self, _):
        self.light(False)

    def paintEvent(self, _):
        page, text, green = self.palette().color(QPalette.Window), self.palette().color(QPalette.WindowText), QColor(GREEN)
        paint, area, shape = QPainter(self), QRectF(self.rect()).adjusted(.8, .8, -.8, -.8), QPainterPath()
        paint.setRenderHint(QPainter.Antialiasing)
        shape.addRoundedRect(area, area.height() / 2, area.height() / 2)
        if self.over:
            paint.fillPath(shape, QColor(mix(page, text, .04)))
        if self.part:
            paint.setClipRect(QRectF(0, 0, self.width() * self.part, self.height()))
            paint.fillPath(shape, QColor(mix(page, green, .24)))
            paint.setClipping(False)
        paint.setPen(QPen(green if self.on else QColor(mix(page, text, .22 if self.over else .1)), 1.4 if self.on else 1, Qt.SolidLine if self.fits else Qt.DashLine))
        paint.drawPath(shape)


class Fold(QWidget):
    """A part of an opened config. A click on its title closes it."""

    def __init__(self, name, count, part, is_open=True):
        super().__init__()
        self.arrow, self.part = label(), part
        head, whole = Press(lambda: self.turn(self.part.isHidden()), objectName="section"), QVBoxLayout(self)
        words = QHBoxLayout(head)
        words.setContentsMargins(4, 5, 6, 5)
        for one in (label(name, "section"), label(str(count) if count else "", "soft")):
            words.addWidget(one)
        words.addStretch()
        words.addWidget(self.arrow)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(4)
        whole.addWidget(head)
        whole.addWidget(part, 1)
        self.turn(is_open)

    def turn(self, is_open):
        self.part.setVisible(is_open)
        self.arrow.setPixmap(picture("open" if is_open else "closed", self.palette().windowText().color(), 16))


def short(table, rows):
    """As high as what is in it, up to ten lines."""
    table.setFixedHeight(28 + 24 * min(10, max(1, rows)))
    return table


class Configs(QStackedWidget):
    turned, post = pyqtSignal(object, bool), pyqtSignal(object, int)  # a config is switched, or one of its posts is sent
    edited, refused = pyqtSignal(object), pyqtSignal(str, str)         # a config changed, or a file can't be used and why
    picked = pyqtSignal(str)                                           # a bind was clicked: show its button

    def __init__(self):
        super().__init__()
        self.stick, self.opened, self.there, self.seen = None, "", False, None
        self.lines, self.whole = QVBoxLayout(), QVBoxLayout()
        for lines in (self.lines, self.whole):
            inside, page = QWidget(), QScrollArea(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
            inside.setLayout(lines)
            lines.setContentsMargins(0, 10, 4, 0)
            page.setWidget(inside)
            self.addWidget(page)
        self.lines.setSpacing(7)
        self.whole.setSpacing(8)
        self.later = QTimer(self, singleShot=True, interval=600, timeout=self.save)

    def own(self):
        return self.stick.own_configs() if self.stick else None

    def all(self):
        return every(self.own())

    def show_stick(self, d, there):
        """there: it is on a hotspot that is on, so it can be reached."""
        if d is not self.stick:
            self.save()
            self.opened = ""
        self.stick, self.there = d, there
        now = d, there, json.dumps(d.configs), d.model, d.firmware(), self.opened, [(one.id, one.text) for one in self.all()]
        if now != self.seen and not (self.opened and self.later.isActive()):  # not under your hands
            self.seen = now
            self.draw()

    def open(self, name):
        self.save()
        self.opened, self.seen = name, None
        self.show_stick(self.stick, self.there)

    def draw(self):
        one = next((one for one in self.all() if one.id == self.opened), None)
        self.draw_one(one) if one else self.draw_list()
        self.setCurrentIndex(1 if one else 0)

    # the list
    def draw_list(self):
        self.opened = ""
        empty(self.lines)
        d, whole = self.stick, self.all()
        fits = [one for one in whole if one.own or configs.fits(one.data, d.model, d.version())]
        waits = any(set(configs.answers(one.data)) - set(d.configs["asked"].get(one.id, ())) - {"turnstile"} for one in fits if one.id in d.configs["on"])
        self.lines.addLayout(row(label("Default", "section"), None, label("Restarting the hotspot may be needed." if waits else "", "soft")))
        for one in fits:
            if not one.own:
                self.lines.addWidget(Pill(one, d, self))
        self.lines.addSpacing(10)
        new, bring = QPushButton(icon("plus"), "New", clicked=self.new), QPushButton("Import", clicked=self.bring)
        for button in (new, bring):
            button.setEnabled(self.own() is not None)
        self.lines.addLayout(row(label("My configs", "section"), None, bring, new))
        for one in fits:
            if one.own:
                self.lines.addWidget(Pill(one, d, self))
        others = [one for one in whole if one not in fits]
        if others:
            self.lines.addSpacing(10)
            self.lines.addWidget(label("Other Fire Sticks", "section"))
            for one in others:
                self.lines.addWidget(Pill(one, d, self))
        self.lines.addStretch()

    # one of them
    def draw_one(self, one):
        empty(self.whole)
        d, on = self.stick, one.id in self.stick.configs["on"]
        asked, data = d.configs["asked"].get(one.id, {}), one.data
        back = QPushButton(icon("back", size=13), "", toolTip="Back", clicked=lambda: self.open(""))
        back.setProperty("look", "link")
        switch = [Switch(on, lambda on: self.turned.emit(one, on))] if configs.fits(data, d.model, d.version()) and not one.wrong else []
        ways = [QPushButton("Export", clicked=lambda: self.send_out(one))] + ([QPushButton(icon("bin"), "Delete", clicked=lambda: self.remove(one))] if one.own else [
            QPushButton("Duplicate", clicked=lambda: self.copy(one), enabled=self.own() is not None)])
        self.whole.addLayout(row(back, *switch, label(one.name, "title"), None, *ways))
        binds, posts, parts = data.get("binds", ()), data.get("posts", ()), [part for part in configs.answers(data) if part != "binds"]
        if binds:
            table, part = Table(["Button", "Opens", "Address"]), QWidget()
            lines = QVBoxLayout(part)
            lines.setContentsMargins(0, 0, 0, 0)
            if len(binds) > 10:
                lines.addWidget(QLineEdit(placeholderText="Search binds", clearButtonEnabled=True, textChanged=table.view.setFilterFixedString))
            table.stretch(2)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.fill([(bind["key"].replace("_", " ").capitalize(), str(bind.get("name", "")), bind["opens"]) for bind in binds])
            keys = [bind["key"] for bind in binds]
            table.clicked.connect(lambda at: self.picked.emit(keys[table.view.mapToSource(at).row()]))
            lines.addWidget(short(table, len(binds)))
            self.whole.addWidget(Fold("Binds", len(binds), part))
        if parts:
            table = Table(["Response", "Requested"])
            table.stretch(0)
            rows = []
            for part in parts:
                kind, _, which = part.partition(" ")
                answer = data["responses"][int(which)] if kind == "response" else {}
                rows.append(({"arcus": f"{CALLED.get(which, 'Config')} ({which})", "home": f"Home screen ({configs.HOME_HOST})", "turnstile": "Turnstile (an10xxl8)"}.get(kind) or answer["host"] + answer.get("path", ""), asked.get(part, "")))
            table.fill(rows)
            self.whole.addWidget(Fold("Responses", len(parts), short(table, len(parts))))
        if posts:
            part, lines = QWidget(), QVBoxLayout()
            part.setLayout(lines)
            lines.setContentsMargins(0, 2, 0, 2)
            for n, post in enumerate(posts):
                where = configs.for_firmware(post.get("turnstile") or post.get("url"), d.firmware()) or ""
                status = d.configs.get("posted", {}).get(f"{one.id} {n}")
                button = label(post["name"]) if tools.one(one.id) else QPushButton(post["name"], enabled=on and self.there, clicked=lambda _, n=n: self.post.emit(one, n))  # a tool has its button on the stick's page
                said = label("" if status is None else str(status or "No answer"), "" if status and status < 400 else "error")
                address = label(where, "soft", toolTip=where)
                address.setMinimumWidth(40)
                line = row(button, address, said)
                line.setStretch(1, 1)
                lines.addLayout(line)
            self.whole.addWidget(Fold("POSTs", len(posts), part))
        self.wrong = Problem("Not saved" if one.wrong else "", one.wrong)
        self.raw = QPlainTextEdit(one.text, readOnly=not one.own, lineWrapMode=QPlainTextEdit.NoWrap)
        self.raw.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.raw.setMinimumHeight(190)
        self.raw.textChanged.connect(self.later.start)
        part, lines = QWidget(), QVBoxLayout()
        part.setLayout(lines)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.addWidget(self.raw, 1)
        lines.addWidget(self.wrong)
        self.whole.addWidget(Fold("Raw config", 0, part), 1)

    def save(self):
        """What you typed. It only counts once it can be read, until then the stick keeps getting the one before."""
        if not self.later.isActive() and self.sender() is not self.later:
            return
        self.later.stop()
        one = next((one for one in self.all() if one.id == self.opened and one.own), None)
        text = self.raw.toPlainText() if one else ""
        if not one or text == one.text:
            return
        try:
            configs.parse(text)
        except ValueError as wrong:
            return self.wrong.say("Not saved", str(wrong))
        self.wrong.say("")
        draft = one.folder / "config.tmp"
        draft.write_text(text, encoding="utf-8")
        draft.replace(one.folder / configs.FILE)
        self.seen = None
        self.edited.emit(One(one.folder, True))

    # making and sharing them
    def add(self, name, fill):
        folder = free(self.own(), name)
        fill(folder)
        self.open("my/" + folder.name)

    def new(self):
        d = self.stick
        made = {"name": "New config", "fits": {d.model: [d.firmware()]}, "binds": [], "arcus": {}, "responses": [], "posts": []}

        def fill(folder):
            folder.mkdir(parents=True, mode=0o700)
            (folder / configs.FILE).write_text(json.dumps(made, indent=2) + "\n", encoding="utf-8")
        self.add(made["name"], fill)

    def copy(self, one):
        def fill(folder):
            configs.unpack(configs.pack(one.folder), folder)
            data = {**one.data, "name": one.name + " copy"}
            (folder / configs.FILE).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.add(one.name + " copy", fill)

    def bring(self):
        path = QFileDialog.getOpenFileName(self, "Import", str(Path.home()), f"{ENDING};;JSON (*.json)")[0]
        if not path:
            return
        try:
            self.add(Path(path).stem, lambda folder: configs.unpack(Path(path).read_bytes(), folder))
        except (OSError, ValueError) as wrong:
            self.refused.emit("Config not imported", str(wrong))

    def send_out(self, one):
        path = QFileDialog.getSaveFileName(self, "Export", str(Path.home() / f"{one.folder.name}.openvega"), ENDING)[0]
        if path:
            Path(path).write_bytes(configs.pack(one.folder))

    def remove(self, one):
        self.turned.emit(one, False)
        for path in one.folder.iterdir():
            path.unlink()
        one.folder.rmdir()
        self.open("")
