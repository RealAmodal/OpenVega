"""Parts of a Fire Stick's page: what happened to it, and the panel with what is known about it."""
from PyQt5.QtCore import QEvent, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget

from openvega.core.pages import every_tool, history, recent
from openvega.desktop.side import Name
from openvega.desktop.status import written
from openvega.desktop.style import GREY, icon, picture
from openvega.desktop.widgets import Card, Press, Toggle, empty, glyph, label, link, row

class Scrolls(QScrollArea):
    """A stick's page. It only scrolls when there is too little height for it, such as above the on-screen keyboard."""

    def __init__(self, page):
        super().__init__(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
        self.setWidget(page)

    def minimumSizeHint(self):
        return QSize(self.widget().minimumSizeHint().width(), 180)

    def eventFilter(self, what, event):
        if event.type() == QEvent.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(what, event)


class History(QWidget):
    """What happened to this stick, newest first: the line on top is what is going on now, the ones under it are past. Always as tall, and under the tools, so nothing moves for it.
    The buttons are the ones that are about its history. The whole of it is under Advanced.
    A failed entry has Report... and Dismiss until its report is sent or dismissed."""
    LINES = 4
    asked = pyqtSignal(str, object)  # action ("report" or "dismiss") and the history entry

    def __init__(self, *buttons):
        super().__init__()
        page, whole = QWidget(maximumWidth=620), QHBoxLayout(self)  # as wide as the tools
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(page, 1000)
        whole.addStretch(1)
        inside = QVBoxLayout(page)
        inside.setContentsMargins(0, 8, 0, 14)
        inside.setSpacing(4)
        head, self.arrow, self.below = QWidget(cursor=Qt.PointingHandCursor), Toggle(), QWidget()
        title = row(label("History", "title"), 8, self.arrow)
        title.setContentsMargins(0, 0, 0, 0)
        head.setLayout(title)
        head.mousePressEvent = lambda _: self.show_open(self.below.isHidden())
        inside.addLayout(row(head, None, *buttons))
        inside.addWidget(self.below)
        inside = QVBoxLayout(self.below)
        inside.setContentsMargins(0, 2, 0, 0)
        inside.setSpacing(4)
        self.arrow.show_at(1)
        self.now, self.lines, self.marks, self.events = None, [], [], []
        for n in range(self.LINES):
            when, what = label(look="soft"), Name("", "" if n == 0 else "soft")
            send, drop = (link(words, lambda n=n, what=what_: self.asked.emit(what, self.events[n])) for words, what_ in (("Report\u2026", "report"), ("Dismiss", "dismiss")))
            done = label("Reported", "soft")
            line = row(when, 14, what, 14, send, 12, drop, done)
            line.setSpacing(0)
            line.setStretch(2, 1)
            inside.addLayout(line)
            self.lines.append((when, what))
            self.marks.append((send, drop, done))

    def show_open(self, is_open):
        self.below.setVisible(is_open)
        self.arrow.show_at(float(is_open))

    def show_stick(self, d):
        now = history(d, self.LINES)
        now += [("", "")] * (self.LINES - len(now))
        self.events = recent(d, self.LINES)
        for (send, drop, done), event in zip(self.marks, self.events + [{}] * self.LINES):
            send.setVisible(bool(event.get("report")))
            drop.setVisible(bool(event.get("report")))
            done.setVisible(event.get("reported") is True)
        if now != self.now:
            self.now = now
            self.lines[0][0].ensurePolished()
            wide = max(self.lines[0][0].fontMetrics().horizontalAdvance(at) for at, _ in now) + 2
            for (time_, what), (at, words) in zip(self.lines, now):
                time_.setText(at)
                time_.setFixedWidth(wide)
                what.say(words)


class Tools(QScrollArea):
    """Every tool there is, without a Fire Stick: the same cards as on a stick's page, with nothing to switch. Opened, they say which firmware they work on."""

    def __init__(self):
        super().__init__(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
        inside, page = QWidget(), QWidget(maximumWidth=620)
        whole = QHBoxLayout(inside)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(page, 1000)
        whole.addStretch(1)
        lines = QVBoxLayout(page)
        lines.setContentsMargins(0, 7, 0, 12)
        lines.setSpacing(10)
        lines.addWidget(label("Tools", "title"))
        for tool in every_tool():
            lines.addWidget(Card(glyph(tool["icon"]), tool["name"], more=self.about(tool)))
        lines.addStretch()
        self.setWidget(inside)

    @staticmethod
    def about(tool):
        """What it is for, then where it works, then how."""
        first, rows = written(tool["first"]), "".join(f"<tr><td width=100 style='padding: 2px 0; color: {GREY}'>{model}</td><td style='padding: 2px 0'>{names}</td></tr>" for model, names in tool["rows"])
        rest = "<br>".join(words for _, words in tool["rest"]) if tool["id"] == "root" else written(tool["rest"])
        return first + "<br>".join(x for x in (rows and f"<table cellspacing=0 style='margin-top: {10 if first else 0}px'>{rows}</table>", rest) if x)


class Facts(QFrame):
    """The sidebar on the right: what is known about this stick, and its remote. Each folds away with a click on its title."""

    def __init__(self, fold, remote, changed):
        super().__init__(objectName="facts")
        self.folded, self.wide, self.remote, self.changed = False, 240, remote, changed
        self.fold = QToolButton(icon=icon("sidebar-right", self.palette().windowText().color(), 17), iconSize=QSize(17, 17), toolTip="Hide sidebar", clicked=fold)
        self.fold.setFixedSize(24, 24)  # it is in the bar at the top of the window
        self.overview = QWidget()
        self.grid = QGridLayout(self.overview)
        self.grid.setContentsMargins(8, 2, 0, 6)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        self.about, self.serial, self.open, self.dragged = [], "", False, False  # open: the serial number is shown. dragged: you chose how wide this is
        self.inside = QWidget()
        self.parts = QVBoxLayout(self.inside)
        self.parts.setContentsMargins(4, 4, 4, 2)
        self.parts.setSpacing(2)
        self.heads, self.arrows = {}, {}
        for name, part in (("Overview", self.overview), ("Remote", self.remote)):
            if self.heads:
                self.parts.addWidget(QFrame(objectName="line"))
            self.heads[name] = head = Press(lambda part=part: self.open_or_close(part), objectName="section")
            self.arrows[part] = arrow = label()
            words = QHBoxLayout(head)
            words.setContentsMargins(8, 4, 6, 4)
            words.addWidget(label(name, "section"), 1)
            words.addWidget(arrow)
            self.parts.addWidget(head)
            self.parts.addWidget(part)
            self.point(part, True)
        self.parts.addStretch()
        self.list = QScrollArea(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
        self.list.setWidget(self.inside)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(self.list)

    def set_folded(self, folded):
        self.folded = folded
        self.fold.setToolTip("Show sidebar" if folded else "Hide sidebar")

    def show_part(self, part, is_open):
        if part.isHidden() == is_open:
            self.open_or_close(part)

    def open_or_close(self, part):
        part.setHidden(not part.isHidden())
        self.point(part, not part.isHidden())
        QTimer.singleShot(0, self.fit)  # once it is there
        self.changed()

    def point(self, part, is_open):
        """The arrow beside a title: down while its part is open."""
        self.arrows[part].setPixmap(picture("open" if is_open else "closed", self.palette().windowText().color(), 16))

    def fit(self):
        """The remote is as big as there is room for under the overview. Once you drag this wider, as big as fits on its own."""
        room = self.list.viewport()
        others = self.remote.sizeHint().height() + 8 if self.dragged and self.remote.columns == 1 else self.parts.totalHeightForWidth(room.width())
        self.remote.fit(room.height() - others + self.remote.beside.height(), room.width() - 22)

    def drag(self, *_):
        self.dragged = True
        self.fit()
        QTimer.singleShot(0, lambda: self.remote.isVisible() and self.list.ensureWidgetVisible(self.remote, 0, 4))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fill(self, rows, serial="", about=()):
        """Only what is known. A grey value is expected but not checked. The serial number and what it says (about) are hidden until you click."""
        if serial != self.serial:
            self.open = False
        self.rows, self.serial, self.about = rows, serial, about
        if serial:
            rows = [*rows, ("Serial", serial if self.open else "Hidden", "Confirmed"), *(about if self.open else ())]
        empty(self.grid)
        for n, (name, value, sure) in enumerate(r for r in rows if r[1] and r[2] != "Unknown"):
            words = label(value, "soft" if sure == "Assumed" else "", wordWrap=True, textInteractionFlags=Qt.TextSelectableByMouse, toolTip="Expected, not checked" if sure == "Assumed" else "")
            title = label(name, "soft")
            if name == "Serial":
                title = self.link(name)
                words = words if self.open else self.link(value)
            self.grid.addWidget(title, n, 0, Qt.AlignTop)
            self.grid.addWidget(words, n, 1)
        QTimer.singleShot(0, self.fit)

    def link(self, words):
        made = QPushButton(words, cursor=Qt.PointingHandCursor, toolTip="Hide" if self.open else "Show", clicked=self.show_serial)
        made.setProperty("look", "link")
        return made

    def show_serial(self):
        self.open = not self.open
        self.fill(self.rows, self.serial, self.about)
