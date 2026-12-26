"""The page behind New: connect a Fire Stick. What is on it comes from core/pages.py."""
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from openvega.core.names import ADAPTER
from openvega.core.pages import called, connect
from openvega.desktop.side import stick_picture
from openvega.desktop.widgets import card, empty, label, row
from openvega.desktop.wiring import Wiring


class Guide(QWidget):
    start, prepare, chosen = pyqtSignal(dict), pyqtSignal(), pyqtSignal(object)  # chosen: go to this stick's page

    def __init__(self, board):
        super().__init__()
        self.board, self.networks, self.sticks, self.adapter, self.now = board, [], [], "", None
        inside = QWidget(maximumWidth=600)
        self.lines = QVBoxLayout(inside)
        self.lines.setContentsMargins(0, 7, 0, 12)
        self.lines.setSpacing(0)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(inside, 1000)
        whole.addStretch(1)

    def refresh(self, networks, sticks):
        """sticks: the ones on a hotspot."""
        self.networks, self.sticks = networks, sticks
        self.show_connect()

    def again(self, **what):
        self.__dict__.update(what)
        self.refresh(self.networks, self.sticks)

    def show_connect(self):
        """Only drawn again when something changed, or a button could go away from under the mouse."""
        page = connect(self.networks, self.sticks, self.board, self.adapter)
        if page["look"]:
            QTimer.singleShot(0, self.board.look)
        now = {**page, "sticks": [(d, called(d), d.known()) for d in page["sticks"]]}
        if now == self.now:
            return
        self.now = now
        empty(self.lines)
        self.lines.addWidget(label("Connect your Fire Stick", "title"))
        self.lines.addSpacing(14)
        ways, last = row(), len(page["ways"]) - 1
        ways.setSpacing(0)
        for k, (adapter, words, chosen) in enumerate(page["ways"]):
            way = QPushButton(words, objectName="way", checkable=True, checked=chosen, clicked=lambda _, name=adapter["name"]: self.again(adapter=name, now=None))
            way.setProperty("end", "only" if not last else {0: "left", last: "right"}.get(k, ""))
            ways.addWidget(way)
        self.lines.addLayout(ways)
        self.lines.addSpacing(18)
        for words, answer in page["lines"]:
            self.lines.addWidget(label(words, "soft"))
            if answer:
                self.lines.addWidget(label(answer, "big", textInteractionFlags=Qt.TextSelectableByMouse))
            self.lines.addSpacing(10)
        if page["button"]:
            words, what = page["button"]
            go = QPushButton(words, clicked=self.prepare.emit if what == "prepare" else lambda: self.start.emit(page["adapter"]))
            go.setProperty("look", "main")
            self.lines.addLayout(row(go, None))
        self.lines.addSpacing(6)
        for d in page["sticks"]:
            self.lines.addLayout(self.found(d))
            self.lines.addSpacing(6)
        if page["waiting"]:
            self.lines.addWidget(label(page["waiting"], "soft"))
        if page["adapter"] and page["adapter"]["name"] == ADAPTER:  # how to connect it
            self.lines.addSpacing(14)
            self.lines.addWidget(card(row(None, Wiring(), None), look="tile", margin=18))
        self.lines.addStretch()

    def found(self, d):
        if not d.model:
            return row(label("Fire Stick"), 10, label(d.known(), "soft"), None)
        image = stick_picture(d.model, self.devicePixelRatioF())
        return row(*([] if image.isNull() else [QLabel(pixmap=image), 6]), label(called(d)), None, QPushButton("Open", clicked=lambda: self.chosen.emit(d)))
