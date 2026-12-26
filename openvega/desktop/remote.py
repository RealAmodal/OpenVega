"""The Fire TV remote on screen, and which way its buttons reach the stick."""
import math

from PyQt5.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap
from PyQt5.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from openvega import DATA
from openvega.core import remote
from openvega.core.names import CEC, USB, WAYS
from openvega.core.presses import COMBOS
from openvega.core.session import UNPAIRED
from openvega.core.remote import BUTTONS as PLACES
from openvega.core.remote import HIGH, RING, TOP, WIDE
from openvega.desktop.style import GREEN, WAY
from openvega.desktop.widgets import label, row

LOOK = "Look at the TV. If it did not reset, try again."
BOUND = "#1d3b2a"
COLUMN = 70  # how wide the combos beside the remote are
PC = {Qt.Key_Up: "UP", Qt.Key_Down: "DOWN", Qt.Key_Left: "LEFT", Qt.Key_Right: "RIGHT", Qt.Key_Return: "SELECT", Qt.Key_Enter: "SELECT", Qt.Key_Escape: "BACK",
      Qt.Key_Backspace: "Backspace"}


def circle(x, y, r):
    path = QPainterPath()
    path.addEllipse(QPointF(x, y), r, r)
    return path


def pill(x, y, w, h):
    path = QPainterPath()
    path.addRoundedRect(QRectF(x, y, w, h), h / 2, h / 2)
    return path


def quarter(angle):
    """One arrow: a quarter of the ring around the middle button."""
    path, (x, y, out, into) = QPainterPath(), RING
    path.arcMoveTo(QRectF(x - out, y - out, 2 * out, 2 * out), angle - 45)
    path.arcTo(QRectF(x - out, y - out, 2 * out, 2 * out), angle - 45, 90)
    path.arcTo(QRectF(x - into, y - into, 2 * into, 2 * into), angle + 45, -90)
    path.closeSubpath()
    return path


def half(top):
    """Volume up or down: half of one long button."""
    box = QPainterPath()
    box.addRect(QRectF(90, 552, 56, 68) if top else QRectF(90, 620, 56, 69))
    return pill_tall().intersected(box)


def pill_tall():
    path = QPainterPath()
    path.addRoundedRect(QRectF(90, 552, 56, 137), 28, 28)
    return path


SHAPES = {"circle": circle, "pill": pill, "quarter": quarter, "half": half}
BUTTONS = {key: (name, SHAPES[shape](*at)) for key, (name, shape, *at) in PLACES.items()}


class Picture(QWidget):
    """The remote. Its buttons light up under the mouse, and show whether the stick took them."""
    pressed = pyqtSignal(str)

    def __init__(self):
        super().__init__(mouseTracking=True)
        self.image = QPixmap(str(DATA / "remote.png"))
        self.covers, seen = {}, self.image.toImage()  # what hides a button that does not work now: its shape, and the remote's own colour beside it
        for key, (_, path) in BUTTONS.items():
            edge = QPainterPathStroker()
            edge.setWidth(9)
            colour = seen.pixelColor(*((117, 766) if key.startswith("APP") else (75, 620 if key.startswith("VOLUME") else int(path.boundingRect().center().y()))))
            colour.setAlphaF(.88)
            self.covers[key] = path.united(edge.createStroke(path)), colour
        self.can = self.over = self.down = self.sending = self.result = self.pointed = None
        self.bound = {}  # what the binds on this stick changed: the button, and what it opens now
        self.unpoint = QTimer(self, singleShot=True, interval=1600, timeout=lambda: self.light(pointed=None))
        self.colour = QColor("#ffffff")
        self.again = QTimer(self, timeout=self.repeat)
        self.fade = QTimer(self, singleShot=True, interval=520, timeout=lambda: self.light(result=None))
        self.fit(0)

    def fit(self, high, least=80, most=WIDE):
        """As big as fits, but never too small to press."""
        wide = max(least, min(most, int(high * WIDE / HIGH)))
        self.setFixedSize(wide, math.ceil(wide * HIGH / WIDE))

    def light(self, **what):
        self.__dict__.update(what)
        self.update()

    def allow(self, can, colour=None):
        """Which buttons work, and the colour of the way they are sent. None while there is no way to reach the stick."""
        self.can, self.colour = can, QColor(colour or "#ffffff")
        self.update()

    def see_through(self, part):
        colour = QColor(self.colour)
        colour.setAlphaF(part)
        return colour

    def show_result(self, key, ok):
        self.light(sending=None, result=(key, ok))
        self.fade.start()

    def at(self, place):
        point = QPointF(place) * (WIDE / self.width()) + QPointF(0, TOP)
        return next((k for k, (_, path) in BUTTONS.items() if self.can and k in self.can and path.contains(point)), None)

    def mouseMoveEvent(self, event):
        point = QPointF(event.pos()) * (WIDE / self.width()) + QPointF(0, TOP)
        on = next((key for key, (_, path) in BUTTONS.items() if path.contains(point)), None)
        self.setToolTip(f"{BUTTONS[on][0]}: {self.bound[on]}" if on in self.bound else "")
        over = self.at(event.pos())
        if over != self.over:
            self.light(over=over)
            self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)

    def leaveEvent(self, _):
        self.light(over=None)

    def mousePressEvent(self, event):
        key = self.at(event.pos()) if event.button() == Qt.LeftButton else None
        self.light(down=key)
        if key:
            self.pressed.emit(key)
            if key in ("UP", "DOWN", "LEFT", "RIGHT"):  # keeps going while it is held
                self.again.start(350)

    def mouseReleaseEvent(self, _):
        self.again.stop()
        self.light(down=None)

    def repeat(self):
        self.again.setInterval(120)
        if not self.sending:
            self.pressed.emit(self.down)

    def paintEvent(self, _):
        paint = QPainter(self)
        paint.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        paint.scale(self.width() / WIDE, self.width() / WIDE)
        paint.translate(0, -TOP)
        paint.setOpacity(1 if self.can else .15)
        paint.drawPixmap(0, 0, self.image)
        font = QFont(self.font())
        font.setPixelSize(17)
        font.setBold(True)
        for key, (name, path) in BUTTONS.items():
            lit = self.over == key and self.down != key
            paint.save()
            if self.down == key:  # pushed in
                middle = path.boundingRect().center()
                paint.translate(middle)
                paint.scale(.93, .93)
                paint.translate(-middle)
            if lit or self.down == key:
                paint.setClipPath(path)
                if lit:
                    paint.setCompositionMode(QPainter.CompositionMode_Plus)
                    paint.setOpacity(.45)
                paint.drawPixmap(0, 0, self.image)
                paint.setCompositionMode(QPainter.CompositionMode_SourceOver)
                paint.setOpacity(1)
                paint.setClipping(False)
            if key.startswith("APP"):
                paint.setFont(font)
                paint.setPen(Qt.white)
                paint.drawText(path.boundingRect(), Qt.AlignCenter, name)
            if self.can and key not in self.can:  # this way can't press it
                paint.fillPath(*self.covers[key])
            elif self.can:
                paint.fillPath(path, self.see_through(.1))
            fill = line = None
            if lit:
                fill, line = self.see_through(.2), self.colour
            if self.down == key:
                fill, line = self.see_through(.4), self.colour.lighter(130)
            if self.sending == key:
                line = QColor(255, 189, 91)
            if self.result and self.result[0] == key:
                fill, line = (QColor(98, 218, 140, 115), QColor("#62da8c")) if self.result[1] else (QColor(255, 107, 115, 115), QColor("#ff6b73"))
            if key in self.bound:  # also on the real remote
                paint.setOpacity(1)
                spot = path.boundingRect().topRight() + QPointF(-7, 7)
                paint.setPen(QPen(QColor(GREEN), 2))
                paint.setBrush(QColor(BOUND))
                paint.drawEllipse(spot, 7, 7)
            if self.pointed == key:
                line = QColor("#ffffff")
            if line:
                paint.setPen(QPen(line, 3, Qt.DashLine if self.sending == key else Qt.SolidLine))
                paint.setBrush(fill or Qt.NoBrush)
                paint.drawPath(path)
            paint.restore()


class Remote(QWidget):
    """The remote, with everything else packed around it. Presses wait their turn, and go out one at a time."""
    send = pyqtSignal(str, str)  # way, button, combo or character
    look = pyqtSignal()          # see what can reach the stick now
    chosen = pyqtSignal(str)     # a way is used now
    picked = pyqtSignal(str)     # you clicked it
    pair = pyqtSignal()          # over Bluetooth
    combo = pyqtSignal(str)      # one of data/combos.csv was clicked

    def __init__(self, full):
        super().__init__()
        self.stick, self.way, self.there, self.ready, self.about, self.now, self.waiting, self.only, self.by_hand = None, "", (), (), "", None, [], None, ""
        self.ways, group = {}, QButtonGroup(self)
        for way in WAYS:
            button = QPushButton(way, objectName="way", checkable=True, clicked=lambda _, way=way: self.pick(way))
            button.setProperty("end", {USB: "left", CEC: "right"}.get(way, ""))
            button.setProperty("way", way)
            group.addButton(button)
            self.ways[way] = button
        self.typing = QPushButton("Use keyboard", objectName="typing", checkable=True, toolTip="This PC's keyboard presses the stick's buttons", clicked=lambda: self.setFocus())
        self.full = QPushButton("On-screen keyboard", objectName="typing", checkable=True, clicked=full)
        self.said = label(look="soft", wordWrap=True)
        self.said.linkActivated.connect(lambda _: self.pair.emit())
        self.picture = Picture()
        self.picture.pressed.connect(self.press)
        self.combos, self.columns, self.beside = {}, 0, QWidget()
        self.grid = QGridLayout(self.beside)
        self.grid.setContentsMargins(0, 0, 0, 0)
        for name, c in COMBOS.items():
            held = c["hold"].replace("SELECT", "OK").replace("FASTFORWARD", "Fast forward").replace("PLAYPAUSE", "Play").split("+")
            c["held"] = " + ".join(k if k == "OK" else k.capitalize() for k in held)
            button = QPushButton(name, objectName="combo", toolTip=f"{c['name']}: {c['held']}, {int(c['ms']) / 1000:g} s" + f", then {c['then'].capitalize()}" * bool(c["then"]),
                                 focusPolicy=Qt.NoFocus, clicked=lambda _, name=name: self.combo.emit(name))
            button.setProperty("ask", bool(c["ask"]))
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            self.combos[name] = button
        self.around, ways, more, whole = QHBoxLayout(), row(*self.ways.values()), row(self.typing, self.full), QVBoxLayout(self)
        self.around.setSpacing(6)
        self.around.addWidget(self.picture)
        self.around.addWidget(self.beside, 1)
        ways.setSpacing(0)
        for n, way in enumerate(self.ways):
            ways.setStretch(n, 2 + len(way))
        more.setSpacing(6)
        more.setStretch(0, 5)
        more.setStretch(1, 7)
        whole.setContentsMargins(8, 2, 6, 0)
        whole.setSpacing(6)
        for part in (self.around, ways, more):
            whole.addLayout(part)
        whole.addWidget(self.said)
        keep = self.said.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # so nothing moves when it has something to say
        self.said.setSizePolicy(keep)
        self.said.setMinimumHeight(2 * self.said.fontMetrics().lineSpacing())
        self.said.hide()
        self.arrange(1)
        self.setFocusPolicy(Qt.ClickFocus)
        self.timer = QTimer(self, interval=3000, timeout=self.look.emit)
        self.typing.toggled.connect(self.listen)

    def show_binds(self, bound):
        """bound: {button: what it opens now}."""
        if bound != self.picture.bound:
            self.picture.light(bound=bound)

    def point(self, key):
        """Show where this button is."""
        self.picture.light(pointed=key)
        self.picture.unpoint.start()

    def show_stick(self, stick, there, ready=None, only=None, about=lambda way: ""):
        """there: the ways that reach this stick now. ready: those that need nothing first. about: what a way still needs. only: the buttons a custom OS takes, while that is what runs on it."""
        if stick is not self.stick:
            self.stick, self.way, self.now, self.by_hand = stick, "", None, ""
            self.typing.setChecked(False)
            self.say("")
        ready = there if ready is None else ready
        changed = (self.only, self.way in self.ready) != (only, self.way in ready)
        self.there, self.ready, self.only, self.needs = there, ready, only, about
        for way, button in self.ways.items():
            button.setEnabled(way in there)
        way = remote.way_to_use(self.way, self.by_hand, there, ready)
        if way != self.way or changed or not way:
            self.choose(way)
        elif self.now is None and self.about != self.needs(self.way):
            self.say("")

    def arrange(self, columns):
        """The combos: one column beside the remote, or three while the remote is in the on-screen keyboard."""
        if columns != self.columns:
            self.columns = columns
            self.grid.setSpacing(2)
            for n, button in enumerate(self.combos.values()):
                self.grid.addWidget(button, n // columns, n % columns)

    def fit(self, high, wide):
        """Fill the room there is for the remote and its combos, or only for the combos."""
        if self.columns == 1:
            self.picture.fit(high, most=min(WIDE, wide - self.around.spacing() - COLUMN))
            self.beside.setFixedHeight(self.picture.height())
        else:
            self.beside.setFixedHeight(max(130, min(186, high)))

    def pick(self, way):
        self.by_hand = way
        self.choose(way)
        self.picked.emit(way)

    def choose(self, way):
        reset = self.now == "Reset"  # the stick goes away while it restarts
        self.way, self.now, self.waiting = way, None, []
        group = self.ways[USB].group()
        group.setExclusive(False)  # so none can be on
        for name, button in self.ways.items():
            button.setChecked(name == way)
        group.setExclusive(True)
        self.typing.setEnabled(bool(way))
        for name, button in self.combos.items():
            button.setEnabled(self.can(name))
            button.setProperty("way", way)
            self.mark(name, "", True)
        self.typing.setChecked(self.typing.isChecked() and bool(way))
        self.picture.light(sending=None)
        self.picture.allow({k for k in BUTTONS if self.can(k)} if way else None, WAY.get(way))
        self.say(LOOK if reset else "")
        self.chosen.emit(way)

    def can(self, key):
        if self.only is not None:
            return key in self.only
        return remote.can(self.way, key) and (self.way in self.ready or self.way == USB)  # a board that needs your permission asks for it

    def press(self, key):
        if self.can(key) and self.now not in COMBOS:  # other buttons do nothing while a combo is held
            self.waiting.append(key)
            self.go()

    def go(self):
        if self.waiting and self.now is None:
            self.now = self.waiting.pop(0)
            self.picture.light(sending=self.now)
            if self.now in COMBOS:
                self.mark(self.now, "held")
                self.say(f"Holding {COMBOS[self.now]['held']}…")
            self.send.emit(self.way, self.now)

    def mark(self, name, now, always=False):
        """How a combo is doing: held, ok, failed or nothing."""
        button = self.combos[name]
        if always or button.property("now") != now:
            button.setProperty("now", now)
            button.style().unpolish(button)
            button.style().polish(button)

    def done(self, ok):
        """The stick took the last press, or it did not."""
        if self.now is not None:
            key, self.now = self.now, None
            if key == "Reset":
                self.mark(key, "")
                return self.say(LOOK)  # the stick can restart before it is let go, so ok says nothing
            if key in COMBOS:
                self.mark(key, "ok" if ok else "failed")
                QTimer.singleShot(520, lambda: self.now != key and self.mark(key, ""))
            self.picture.show_result(key, ok)
            self.say("")
            if not ok:
                self.waiting.clear()
            self.go()

    def take_back(self):
        """The picture, from the on-screen keyboard."""
        if self.picture.parent() is not self:
            self.around.insertWidget(0, self.picture)
            self.picture.show()
            self.arrange(1)

    def lend(self):
        """The picture, to the on-screen keyboard."""
        self.arrange(3)
        return self.picture

    def needs(self, way):
        return ""

    def say(self, words):
        self.about = self.needs(self.way)
        words = words or self.about
        self.said.setText(f'{words} <a href="pair">Pair</a>' if words in UNPAIRED else words)
        self.said.setVisible(bool(words))

    def showEvent(self, event):
        super().showEvent(event)
        self.look.emit()
        self.timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.timer.stop()
        self.typing.setChecked(False)

    def listen(self, on):
        """Only while it is on: a listener that is still there when OpenVega closes can crash it."""
        app = QApplication.instance()
        app.installEventFilter(self) if on else app.removeEventFilter(self)

    def eventFilter(self, thing, event):
        """While "Use keyboard" is on, keys go to the stick, unless something is being typed in OpenVega."""
        if event.type() != QEvent.KeyPress or not self.typing.isChecked() or QApplication.activeModalWidget() or QApplication.activePopupWidget():
            return False
        typed = QApplication.focusWidget()
        if isinstance(typed, (QLineEdit, QComboBox)) or isinstance(typed, QPlainTextEdit) and not typed.isReadOnly() or event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return False
        key = PC.get(event.key()) or (event.text() if event.text().isprintable() else "")
        if not key or not self.can(key):
            return False
        if not (event.isAutoRepeat() and self.now):
            self.press(key)
        return True
