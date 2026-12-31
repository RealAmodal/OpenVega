"""The panel on the left: each connection with its Fire Sticks wired to it, then the ones seen before.
At the bottom are Tools, Help, Project Status, the donation buttons and Settings."""

from PyQt5.QtCore import QSize, Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices, QImageReader, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import QApplication, QDialog, QFrame, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from openvega import DATA, VERSION
from openvega.core.names import BOARD, PASSWORD, REPLUG, USES, WIFI
from openvega.core.network import Network
from openvega.desktop.style import AMBER, GREEN, GREY, YELLOW, icon, picture
from openvega.desktop.widgets import Press, Problem, empty, label, row
from openvega.desktop.wiring import board_icon, use

COFFEE, BITCOIN = "https://buymeacoffee.com/amodal", "bc1qtq3d6jtja9sc5ayhmup5p0zhfd3alpgxj5np38"
STATUS, HELP, TOOLS = "Project Status", "Help", "Tools"
ADB = "ADB only"  # sticks that are on no hotspot of ours, so nothing can be sent to them
PICTURES = DATA
SIZE, ROW = .135, 34  # all three pictures are to one scale, and every row is as tall as the largest needs
LONGEST = max((QImageReader(str(p)).size().width() for p in PICTURES.glob("*/stick.png")), default=700)


class Name(QLabel):
    """Text that ends in … when there is no room for all of it."""

    def __init__(self, words, look="head"):
        super().__init__(words)
        self.words = words
        self.setProperty("look", look)

    def say(self, words):
        self.words = words
        self.resizeEvent(None)
        self.setToolTip(words if self.text() != words else "")

    def sizeHint(self):
        self.ensurePolished()
        return QSize(self.fontMetrics().horizontalAdvance(self.words) + 2, super().sizeHint().height())

    def minimumSizeHint(self):
        return QSize(20, super().minimumSizeHint().height())

    def resizeEvent(self, _):
        self.setText(self.fontMetrics().elidedText(self.words, Qt.ElideRight, self.width()))


def stick_picture(model, sharp):
    """The picture of this model, for a screen this sharp. Empty if there is none."""
    whole = QPixmap(str(PICTURES / model / "stick.png"))
    if whole.isNull():
        return whole
    drawn = whole.scaled(round(round(whole.width() * SIZE) * sharp), round(whole.height() * SIZE * sharp), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)  # Qt's own rounding makes it a pixel too tall
    drawn.setDevicePixelRatio(sharp)
    return drawn


class Picture(QWidget):
    """A stick lying along its row, with its name on the left, in grey unless it is online, and its firmware on the right."""

    def __init__(self, model, online, name, firmware):
        super().__init__()
        self.model, image, room = model, stick_picture(model, 1), round(LONGEST * SIZE)
        bare = image.isNull()  # its model is not known yet, or there is no picture of it
        look = ("head" if online else "soft") if bare else "stick" if online else "version"
        inside = row(Name(name, look), None, label(firmware, "small" if bare else "version", objectName="firmware"))
        inside.setContentsMargins(0 if bare else 20, 0, 0 if bare else room - image.width() + 6, 0)  # clear of the plug
        inside.setSpacing(4)
        self.setLayout(inside)
        self.setFixedWidth(room)  # the same for all, so the plugs line up

    def paintEvent(self, _):
        sharp = self.devicePixelRatioF()
        drawn = stick_picture(self.model, sharp)
        if not drawn.isNull():
            QPainter(self).drawPixmap(0, round((self.height() - drawn.height() / sharp) / 2), drawn)


class StickCard(Press):
    """One stick, with the end of the wire that goes into its plug."""

    def __init__(self, d, online, firmware, picked, pick, wired):
        super().__init__(pick, objectName="stick", toolTip=d.title())
        self.stick, self.wired = d, wired
        self.setProperty("picked", picked)
        self.picture = Picture(d.model, online, d.title(), firmware)
        inside = row(None, self.picture, None)
        inside.setContentsMargins(0, 0, 0, 0)
        self.setLayout(inside)
        self.setFixedHeight(ROW)
        self.dot = QLabel(self, objectName="dot", toolTip="Unsent report")  # overlaid, not in the layout, so the row stays aligned with the others
        self.dot.setFixedSize(6, 6)
        self.dot.setVisible(bool(d.waiting()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.dot.move(self.width() - 14, (ROW - 6) // 2)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.wired:
            painter = QPainter(self)
            painter.setPen(self.palette().mid().color())
            painter.drawLine(0, ROW // 2, self.picture.x() - 1, ROW // 2)


class Hanging(Press):
    """The ESP32-S3 on a wire under the stick it is only the keyboard of."""

    def __init__(self, parts, choose):
        super().__init__(lambda: choose(self), objectName="stick")
        inside = row(*parts, None)
        inside.setContentsMargins(44, 0, 0, 0)
        inside.setSpacing(6)
        self.setLayout(inside)
        self.setFixedHeight(26)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter, wire = QPainter(self), QPainterPath()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(self.palette().mid().color())
        wire.moveTo(29.5, 0)
        wire.lineTo(29.5, 7.5)
        wire.quadTo(29.5, 13.5, 35.5, 13.5)
        wire.lineTo(43, 13.5)
        painter.drawPath(wire)


class Rack(QWidget):
    """The sticks of one group. A wire comes down from the group's icon and turns off to each stick. below: what hangs under one of them."""
    LEFT, TURN = 14, 6  # the middle of the icon, and how round the turns are

    def __init__(self, cards, wired, below):
        super().__init__()
        self.cards, self.wired = cards, wired
        inside = QVBoxLayout(self)
        inside.setContentsMargins(self.LEFT + self.TURN, 0, 0, 4)
        inside.setSpacing(1)
        for card in cards:
            inside.addWidget(card)
            if card.stick in below:
                inside.addWidget(below[card.stick])

    def paintEvent(self, _):
        if not self.wired:
            return
        painter, wire = QPainter(self), QPainterPath()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(self.palette().mid().color())
        for card in self.cards:
            x, y = self.LEFT + .5, card.y() + ROW // 2 + .5
            wire.moveTo(x, 0)
            wire.lineTo(x, y - self.TURN)
            wire.quadTo(x, y, x + self.TURN, y)
        painter.drawPath(wire)


class Adb(QDialog):
    """Reach a stick by its IP address. One on a USB cable turns up by itself."""

    def __init__(self, connect_adb, install_adb, parent):
        super().__init__(parent, windowTitle="Connect with ADB")
        self.address = QLineEdit(placeholderText="IP address", returnPressed=lambda: connect_adb(self.address.text()))
        self.join = QPushButton("Connect", autoDefault=False, clicked=lambda: connect_adb(self.address.text()))
        self.get_adb = QPushButton("Install adb", autoDefault=False, clicked=install_adb)
        self.answer = Problem()
        whole = QVBoxLayout(self)
        whole.setContentsMargins(16, 14, 16, 14)
        whole.addLayout(row(self.address, self.join, self.get_adb))
        whole.addWidget(self.answer)
        whole.addStretch()
        self.setFixedWidth(300)

    def show_adb(self, have):
        self.get_adb.setVisible(not have)
        self.address.setVisible(have)
        self.join.setVisible(have)

    def said(self, words):
        """Done when it is connected. Otherwise say why not."""
        done = "connected to" in words
        self.answer.say("" if done or not words else "Not connected", "" if done else words)
        if done:
            self.close()


class Side(QFrame):
    picked, replug = pyqtSignal(object), pyqtSignal(object, int, bool)
    link, remote = pyqtSignal(object), pyqtSignal(str, object)  # the stick the ESP32-S3 is in, and the stick that a Bluetooth connection is with

    def __init__(self, fold, new, adb, tools, help, status, settings):
        super().__init__(objectName="side")
        self.adb, self.closed, self.now, self.folded = adb, set(), None, False  # closed: boxes that show only their title
        self.fold = QToolButton(icon=icon("sidebar", self.palette().windowText().color(), 17), iconSize=QSize(17, 17), toolTip="Hide sidebar", clicked=fold)
        self.fold.setFixedSize(24, 24)  # it is in the bar at the top of the window
        self.boxes = QVBoxLayout()
        self.boxes.setContentsMargins(0, 0, 0, 0)
        self.boxes.setSpacing(0)
        inside = QWidget()
        inside.setLayout(self.boxes)
        self.list = QScrollArea(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
        self.list.setWidget(inside)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 6, 1, 0)
        whole.setSpacing(0)
        self.new = QPushButton(icon("plus", size=13), "New", objectName="add", checkable=True, clicked=new)
        whole.addWidget(self.new)
        whole.addWidget(self.list, 1)
        self.below = QWidget()  # keeps the buttons at the bottom while folded
        self.below.hide()
        whole.addWidget(self.below, 1)
        self.tools = QPushButton(icon("cards", size=13), TOOLS, objectName="add", checkable=True, clicked=tools)
        self.status = QPushButton(icon("status", size=13), STATUS, objectName="add", checkable=True, clicked=status)
        self.help = QPushButton(icon("help", size=13), HELP, objectName="add", checkable=True, clicked=help)
        self.coffee = QPushButton(icon("coffee", YELLOW, 13), "Buy Me a Coffee", objectName="coffee", clicked=lambda: QDesktopServices.openUrl(QUrl(COFFEE)))
        self.settings = QPushButton(icon("settings", size=13), "Settings", objectName="add", clicked=settings)
        bottom = QFrame(objectName="bottom")
        last = QVBoxLayout(bottom)
        last.setContentsMargins(0, 0, 0, 0)
        last.setSpacing(0)
        self.newer, self.version = QPushButton(icon("updates", size=13), "", objectName="add"), ""
        self.newer.hide()
        last.addWidget(self.newer)
        last.addWidget(self.tools)
        last.addWidget(self.help)
        last.addWidget(self.status)
        self.bitcoin = QPushButton(icon("bitcoin", size=14), "", objectName="bitcoin", toolTip="Copy Bitcoin address", clicked=self.copy_bitcoin)
        self.bitcoin.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Ignored)  # as tall as the one beside it
        give = row(self.coffee, self.bitcoin)
        give.setSpacing(0)
        give.setStretch(0, 1)
        last.addLayout(give)
        self.number = label(VERSION, "soft")
        self.number.setContentsMargins(0, 0, 10, 0)
        about = row(self.settings, self.number)
        about.setSpacing(0)
        about.setStretch(0, 1)
        last.addLayout(about)
        whole.addWidget(bottom)

    def copy_bitcoin(self):
        QApplication.clipboard().setText(BITCOIN)
        self.window().statusBar().showMessage("Bitcoin address copied.", 4000)

    def set_folded(self, folded):
        self.folded = folded
        for part in (self.list, self.bitcoin, self.number):
            part.setHidden(folded)
        self.below.setVisible(folded)
        for button, words in ((self.new, "New"), (self.newer, self.version), (self.tools, TOOLS), (self.help, HELP), (self.status, STATUS), (self.coffee, "Buy Me a Coffee"), (self.settings, "Settings")):
            button.setText("" if folded else words)
            button.setToolTip(words if folded else "")
        self.fold.setFocus()  # or the name box would take it
        self.fold.setToolTip("Show sidebar" if folded else "Hide sidebar")

    def show_groups(self, groups, current, board, known=()):
        """Each group is a hotspot, the ESP32-S3 or a title, and its sticks: whether each is online, and its firmware.
        board: the ESP32-S3, its network, what a stick has of it, the stick it hangs under, the ones you can say it is in, and its Bluetooth connections.
        known: every stick you can choose for one of those."""
        one, n, uses, hanging, could_be, remotes = board
        self.known = known
        now = [(who, who.state, who.says()) if isinstance(who, Network) else who for who, _ in groups], [
            [(d, d.title(), bool(d.waiting()), *more) for d, *more in sticks] for _, sticks in groups], current, set(self.closed), [
            (d, d.called()) for d in could_be], one.letter, one.ready, uses, hanging, n and (n.state, n.says()), remotes
        if now == self.now:  # nothing changed, so don't take a button away from under the mouse
            return
        self.now, self.last = now, (groups, current, board)
        self.setUpdatesEnabled(False)
        empty(self.boxes)
        for who, sticks in groups:
            self.boxes.addWidget(self.box(who, sticks, current))
        self.boxes.addStretch()
        self.setUpdatesEnabled(True)

    def open_or_close(self, key):
        self.closed ^= {key}
        self.show_groups(*self.last)

    def box(self, who, sticks, current):
        board, network, uses, hanging, could_be, remotes = self.last[2]
        esp = who is board
        n = network if esp else who if isinstance(who, Network) else None
        key, on = BOARD if esp else n.adapter if n else who, bool(n) and n.state == "on"
        shut = key in self.closed
        box, head = QFrame(objectName="group", sizePolicy=QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)), Press(lambda: self.open_or_close(key), objectName="grouphead")
        sign = ("wifi" if n.kind == WIFI else "ethernet") if n else ""
        top, choose = row(), esp and could_be and not sticks
        if esp:
            head.clicked = lambda: self.open_or_close(key) if sticks else self.show_board(head)
            for part in self.board_parts(*(d for d, *_ in sticks)):
                top.addWidget(part)
            top.addStretch(1)
        else:
            if sign:
                top.addWidget(QLabel(pixmap=picture(sign, GREEN if on else AMBER, 13)))
            top.addWidget(Name(n.label() if n else who, "head" if sign else "soft"), 1)
        if shut and sticks:
            top.addWidget(label(str(len(sticks)), "small"))
        if choose:
            for part in (label("Choose", "soft"), QLabel(pixmap=picture("open", GREY, 11))):
                top.addWidget(part)
        elif esp and (sticks and (n or could_be) or remotes):
            options = QToolButton(icon=icon("dots", self.palette().windowText().color(), 14), toolTip="Options", objectName="options")
            options.clicked.connect(lambda: self.show_board(options))
            top.addWidget(options)
        elif n and not esp:
            options = QToolButton(icon=icon("dots", self.palette().windowText().color(), 14), toolTip="Options", objectName="options")
            options.clicked.connect(lambda: self.show_menu(n, options.mapToGlobal(options.rect().bottomLeft())))
            top.addWidget(options)
        if who == ADB:
            top.addWidget(QToolButton(icon=icon("plus", self.palette().windowText().color(), 12), toolTip="Connect by IP address", objectName="options", clicked=self.adb))
        top.setContentsMargins(0, 3, 0, 3)
        top.setSpacing(4 if choose else 6)  # or it is wider than the rest
        whole = QVBoxLayout(box)
        whole.setContentsMargins(4, 4, 4, 0)
        whole.setSpacing(0)
        whole.addWidget(head)
        rows = QVBoxLayout(head)
        rows.setContentsMargins(8, 0, 4, 5 if n and n.says() else 0)
        rows.setSpacing(4)
        rows.addLayout(top)
        if n and n.says():
            rows.addLayout(row(19, label(n.says(), "small"), None))
        if shut:
            return box
        if not sticks:
            whole.addSpacing(10 if esp else ROW * 3 // 2)  # room for one or two sticks, so it still looks like a group
        wired = esp or bool(sign)
        below = {hanging: Hanging(self.board_parts(hanging), self.show_board)} if hanging else {}
        for d in {owner for _, owner in remotes if owner and owner is not hanging and not esp}:
            below[d] = Hanging([board_icon(board), use("bluetooth")], lambda under, d=d: self.show_remote(under, d))
        rack = Rack([StickCard(d, *more, d is current, lambda d=d: self.picked.emit(d), wired) for d, *more in sticks], wired, below)
        whole.addWidget(rack)
        return box

    def board_parts(self, *sticks):
        """Its icon, and what these sticks have of it. A Bluetooth connection that isn't saved with a stick yet is there too, so you can say which one."""
        board, _, uses, _, _, remotes = self.last[2]
        return [board_icon(board), *(use(name) for name in uses), *[use("bluetooth")] * any(owner is None or owner in sticks for _, owner in remotes)]

    def show_board(self, under):
        """What there is to do with the ESP32-S3: say which stick it is in, and its hotspot."""
        _, n, _, _, could_be, _ = self.last[2]
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        for d in could_be:
            menu.addAction(d.called(), lambda d=d: self.link.emit(d))
        if n:
            if could_be:
                menu.addSeparator()
            self.add_hotspot(menu, n)
        self.add_remotes(menu)
        if menu.actions():
            menu.popup(under.mapToGlobal(under.rect().bottomLeft()))

    def add_remotes(self, menu, all_=True, stick=None):
        """Which stick each Bluetooth connection is with. You choose, the same as for its USB. all_: or only the ones of this stick."""
        for address, owner in self.last[2][5]:
            if not all_ and owner is not stick:
                continue
            menu.addSeparator()
            menu.addAction(USES["bluetooth"]).setEnabled(False)  # a heading
            for d in self.known:
                one = menu.addAction("    " + d.called(), lambda address=address, d=d: self.remote.emit(address, d))
                one.setCheckable(True)
                one.setChecked(d is owner)

    def show_remote(self, under, stick):
        """The same for a stick that has nothing else of the ESP32-S3."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        self.add_remotes(menu, False, stick)
        menu.popup(under.mapToGlobal(under.rect().bottomLeft()))

    def show_menu(self, n, place):
        """Not part of the button, because the button is replaced whenever the panel is drawn again."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        if n.name:
            menu.addAction(f"Password: {PASSWORD}", lambda: QApplication.clipboard().setText(PASSWORD))
            menu.addSeparator()
        self.add_hotspot(menu, n)
        menu.popup(place)

    def add_hotspot(self, menu, n):
        menu.addAction("Restart hotspot").setEnabled(False)  # a heading
        for words, later, new in REPLUG:
            menu.addAction("    " + words, lambda later=later, new=new: n.state == "on" and self.replug.emit(n, later, new)).setEnabled(n.state == "on")
        menu.addSeparator()
        menu.addAction("Stop hotspot", n.stop)
