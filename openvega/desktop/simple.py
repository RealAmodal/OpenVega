"""A stick's page for most people: what it is, then the tools that work on it. Everything else is behind Advanced. What is on it comes from core/cards.py."""
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from openvega.core import report
from openvega.core.cards import View, cards, to_report
from openvega.desktop.status import helps
from openvega.desktop.style import AMBER, RED
from openvega.desktop.widgets import Card, Choice, Problem, ReportView, Switch, Toggle, Turning, card, empty, glyph, label, row


def without_lines(made):
    return [{**one, "line": ""} for one in made]


class Simple(QWidget):
    """Most people know nothing about Vega OS, so this is only what the stick is, then the tools that work on it, each with one button, like Magisk's home."""
    asked = pyqtSignal(object, object, object, object)  # stick, what a control does, its new value, and a password: see core/cards.py, do()
    reported = pyqtSignal()  # emitted after a report was uploaded

    def __init__(self):
        super().__init__()
        self.view, self.stick, self.now, self.opened, self.drawn = View(), None, None, set(), []  # opened: which cards are open. drawn: each card, as it is on the page
        inside = QWidget(maximumWidth=620)
        self.lines = QVBoxLayout(inside)
        self.lines.setContentsMargins(0, 14, 0, 12)
        self.lines.setSpacing(0)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(inside, 1000)
        whole.addStretch(1)

    def show_stick(self, d):
        """Only drawn again when something changed, or a button could go away from under the mouse. When only the lines under the names did, only those change."""
        if self.stick is not d:  # another stick: start again
            self.view.start()
            self.stick, self.opened = d, set()
        now = d, bool(d.model), cards(d, self.view)
        if now == self.now:
            return
        if self.now and self.now[:2] == now[:2] and without_lines(self.now[2]) == without_lines(now[2]) and all(bool(a.get("line")) == bool(b.get("line")) for a, b in zip(self.now[2], now[2])):
            for one, made in zip(now[2], self.drawn):
                if one.get("line"):
                    made.why.setText(one["line"])
            self.now = now
            return
        self.now, self.drawn = now, []
        empty(self.lines)
        if d.model:
            self.lines.addWidget(label("Available tools", "title"))
            self.lines.addSpacing(10)
        for one in now[2]:
            made = {"tool": self.tool, "problem": self.problem, "patches": self.patches, "note": self.note, "all": self.all_tools}[one["kind"]](d, one)
            self.drawn.append(made)
            self.lines.addWidget(made)
            if one["kind"] != "patches" and d.model:
                self.lines.addSpacing(10)

    def tool(self, d, one):
        parts = []
        for control in one["controls"]:
            parts += [10, self.control(d, control)]
        return Card(Turning(one["icon"]) if one["waiting"] else glyph(one["icon"]), one["name"], one["line"], *parts, **self.more(one["id"], one["help"]))

    def problem(self, d, one):
        return Problem(one["name"], one["line"], one["report"] and (lambda: self.preview(d, one["report"])), colour=AMBER if one["colour"] == "amber" else RED, **self.more(one["id"], one["help"]))

    @staticmethod
    def note(d, one):
        return label(one["text"], "soft") if one["look"] == "soft" else card(label(one["text"], wordWrap=True), look=one["look"], margin=6)

    def all_tools(self, d, one):
        """The rest of the tools, closed until you open it. A click anywhere on the line does that, as on a card."""
        box, arrow = QWidget(cursor=Qt.PointingHandCursor), Toggle()
        arrow.show_at(float(one["open"]))
        line = row(label(one["text"], "title"), 8, arrow, None)
        line.setContentsMargins(0, 10, 0, 0)
        box.setLayout(line)
        box.mousePressEvent = lambda _: self.do(d, one["do"], not one["open"])
        return box

    def patches(self, d, one):
        """Pick what goes on. What is already on can come off."""
        box = QWidget(objectName="custom")
        lines = QVBoxLayout(box)
        lines.setContentsMargins(22, 2, 20, 14)
        lines.setSpacing(8)
        for line in one["rows"]:
            pick = label(line["name"]) if line["pick"] is None else QCheckBox(line["name"], checked=line["pick"], enabled=line["enabled"], toggled=lambda yes, line=line: self.do(d, line["do"], yes))
            lines.addLayout(row(pick, None, *sum(([self.control(d, x), 8] for x in line["controls"]), [])[:-1]))
        return box

    def control(self, d, one):
        kind = one["kind"]
        if kind == "words":
            return label(one["words"], "soft")
        if kind == "switch":
            made = Switch(one["on"], lambda on: self.do(d, one["do"], on))
            made.setEnabled(one["enabled"])
        elif kind == "choice":
            made = Choice()
            made.addItems(one["items"])
            made.setCurrentIndex(one["now"])
            made.setEnabled(one["enabled"])
            if one["do"] == ["image"]:
                made.setFixedWidth(134)
            made.activated.connect(lambda at: self.do(d, one["do"], at))
        elif kind == "pair":
            made = QHBoxLayout()
            made.setSpacing(0)
            for (value, words), end in zip(one["items"], ("left", "right")):
                way = QPushButton(words, objectName="way", checkable=True, checked=value == one["now"], clicked=lambda _, value=value: self.do(d, one["do"], value))
                way.setProperty("end", end)
                made.addWidget(way)
        else:
            made = QPushButton(one["words"], enabled=one["enabled"], clicked=lambda: self.do(d, one["do"]))
            if "on" in one:
                made.setCheckable(True)
                made.setChecked(one["on"])
            if one["main"]:
                made.setProperty("look", "main")
        return made

    def more(self, what, part):
        """What a card has to open: this part of the Help page. What you opened stays open when the page is drawn again."""
        return {"more": helps(part), "is_open": what in self.opened, "turned": lambda is_open: (self.opened.add if is_open else self.opened.discard)(what)}

    def do(self, d, what, value=None):
        self.asked.emit(d, what, value, None)

    def needs(self, d, what, need):
        """What a control still needs before it can do its work."""
        if need == "password":
            asked = Password(self)
            if asked.exec_():
                self.asked.emit(d, what, None, asked.words.text())
        elif need == "file":
            path = QFileDialog.getOpenFileName(self, "Custom OS", str(Path.home()), "Custom OS (*.zip)")[0]
            if path:
                self.asked.emit(d, ["image file"], path, None)

    def again(self, d):
        """After a click: also when nothing came of it, so that a list shows what is really picked."""
        self.now = None
        self.show_stick(d)

    def preview(self, d, what):
        """Report... shows the report first. True once it is uploaded."""
        waiting = [event for event in d.waiting() if event["report"]["what"] == what]  # history entries for the same failure
        made = ReportView.ask(self, to_report(d, what), later=bool(waiting))
        if not made:
            return False
        report.deliver(made)
        d.reported.add(what)
        for event in waiting:
            d.settle(event, True)
        self.reported.emit()
        return True


class Password(QDialog):
    def __init__(self, parent):
        super().__init__(parent, windowTitle="Network password")
        self.words, self.again = (QLineEdit(placeholderText=words, echoMode=QLineEdit.Password, textChanged=self.check) for words in ("Password", "Password again"))
        self.yes = QPushButton("Install", enabled=False, clicked=self.accept)
        self.yes.setProperty("look", "main")
        whole = QVBoxLayout(self)
        whole.setContentsMargins(16, 14, 16, 14)
        whole.setSpacing(8)
        whole.addWidget(label("Set a network password for the root helper.", wordWrap=True))
        whole.addWidget(self.words)
        whole.addWidget(self.again)
        whole.addSpacing(4)
        whole.addLayout(row(QPushButton("Cancel", autoDefault=False, clicked=self.reject), None, QPushButton("No password", autoDefault=False, clicked=self.without), 8, self.yes))
        self.setFixedWidth(320)

    def without(self):
        self.words.clear()
        self.accept()

    def check(self):
        self.yes.setEnabled(bool(self.words.text()) and self.words.text() == self.again.text())
