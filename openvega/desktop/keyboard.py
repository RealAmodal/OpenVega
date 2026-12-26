"""Everything the stick understands, on screen: the remote in the middle, and all other buttons around it. Letters and numbers are hidden until you want them."""
from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPalette, QPen
from PyQt5.QtWidgets import QPushButton, QVBoxLayout, QWidget

from openvega.core.presses import MARKS, MORE, PLAIN, SHIFTED, SHIFTED_MARKS, SHIFTED_MORE
from openvega.desktop.style import WAY, mix

SHIFT = dict(zip(PLAIN + MARKS + MORE, SHIFTED + SHIFTED_MARKS + SHIFTED_MORE))
SPACE, HOLD = " ", ("Shift", "Caps")  # these two only change what the others type
ROWS, EDGE, GAP = 13, 10, 14
LEFT = (  # columns of buttons, the most used ones next to the remote
    ("Print", "Properties", "Front", "Exit", "Cancel", "Go to", "Keyboard", "Memo", "Next item", "Previous item"),
    ("Copy", "Cut", "Paste", "Undo", "Redo", "Again", "Find", "Open", "Close", "New", "File", "Edit"),
    ("Yen", "Ro", "Katakana", "Hiragana", "Kata/Hira", "Henkan", "Muhenkan", "Zenkaku", "Hangul", "Hanja"),
    tuple(f"F{n}" for n in range(13, 25)),
    tuple(f"F{n}" for n in range(1, 13)))
RIGHT = (  # the first column only exists on some Fire TV remotes, and USB has no code for it
    ("App 5", "App 6", "App 7", "App 8", "App 9", "App 10", "App 11", "App 12", "Settings", "Quick action", "Pro button 2", "Headphones", "Teletext"),
    ("Pro button 1", "Voice", "App switch", "TV", "TV 2", "Channel +", "Channel −", "Last channel", "DVR", "Captions", "Info"),
    ("Red", "Green", "Yellow", "Blue", "Satellite", "TV data", "Zoom", "Zoom in", "Zoom out", "Screen shape", "Tuner", "PC"),
    ("Previous", "Next", "Stop", "Record", "Eject", "Slow", "Shuffle", "Restart", "Audio", "Video", "Player", "Bass boost"),
    ("CD", "DVD", "Tape", "VCR", "VCR 2", "Sleep", "Brightness −", "Brightness +", "Backlight", "Backlight −", "Backlight +", "Help"),
    ("Browser", "Forward", "Refresh", "Bookmarks", "Mail", "Contacts", "Calendar", "Calculator", "Camera", "Call", "Chat", "Finance"))
LETTERS = (  # each row is 15 wide
    [(k, 1.875) for k in ("Esc", "PrtSc", "Scroll lock", "Pause", "Line start", "Line end", "Page up", "Page down")],
    [*((k, 1) for k in "`1234567890-="), ("Backspace", 2)],
    [("Tab", 1.5), *((k, 1) for k in "qwertyuiop[]"), ("\\", 1.5)],
    [("Caps", 1.75), *((k, 1) for k in "asdfghjkl;'"), ("Enter", 2.25)],
    [("Shift", 2.5), *((k, 1) for k in "zxcvbnm,./"), ("Insert", 1.25), ("Delete", 1.25)],
    [("Ctrl", 1.25), ("Win", 1.25), ("Alt", 1.25), (SPACE, 7.5), ("Right Alt", 1.25), ("Right Win", 1.25), ("Right Ctrl", 1.25)])
PAD = (  # each row is 4 wide
    [("Num lock", 1), ("Num (", 1), ("Num )", 1), ("Num ,", 1)], [("Num =", 1), ("Num /", 1), ("Num *", 1), ("Num −", 1)],
    [("Num 7", 1), ("Num 8", 1), ("Num 9", 1), ("Num +", 1)], [("Num 4", 4 / 3), ("Num 5", 4 / 3), ("Num 6", 4 / 3)],
    [("Num 1", 1), ("Num 2", 1), ("Num 3", 1), ("Num Enter", 1)], [("Num 0", 2), ("Num .", 2)])


def columns(names, side):
    """Every button: its name, its side of the remote, and its place there, in parts of that side."""
    return [(name, side, QRectF(n / len(names), line / ROWS, 1 / len(names), 1 / ROWS)) for n, column in enumerate(names) for line, name in enumerate(column)]


def rows(names, wide, start, end):
    """The same for keys in rows, on the left between start and end. The last line stays free for the button that shows them."""
    made, high = [], (ROWS - 1) / ROWS / len(names)
    for line, row in enumerate(names):
        x = 0
        for name, size in row:
            made.append((name, 0, QRectF(start + x / wide * (end - start), line * high, size / wide * (end - start), high)))
            x += size
    return made


BUTTONS = columns(LEFT, 0) + columns(RIGHT, 1)
TYPING = rows(LETTERS, 15, 0, .76) + rows(PAD, 4, .79, 1) + columns(RIGHT, 1)


class Keyboard(QWidget):
    pressed = pyqtSignal(str)

    def __init__(self, can, way, bound):
        super().__init__(mouseTracking=True)
        self.bound = bound  # what the binds on this stick changed
        self.keys, self.can, self.way = BUTTONS, can, way  # can: whether the stick can be sent this one. way: how
        self.letters = QPushButton("Letters and numbers", self, objectName="typing", checkable=True, focusPolicy=Qt.NoFocus, toggled=self.show_letters)
        self.letters.setStyleSheet("padding: 0")  # it is only one line of the keyboard high
        self.over = self.down = self.remote = None
        self.on = set()  # Shift until the next key, Caps until it is pressed again

    def show_letters(self, on):
        self.keys, self.over, self.down = TYPING if on else BUTTONS, None, None
        self.update()

    def hold(self, remote):
        """The remote is here while the keyboard is open. It is the same one as in the sidebar."""
        self.remote = remote
        remote.setParent(self)
        remote.show()
        self.arrange()

    def arrange(self):
        if self.remote and self.remote.parent() is self:
            self.remote.fit(self.height() - 2 * EDGE, 60, 400)
            self.remote.move((self.width() - self.remote.width()) // 2, (self.height() - self.remote.height()) // 2)
            self.letters.setGeometry(self.place(0, QRectF(0, (ROWS - 1) / ROWS, .4, 1 / ROWS)).toRect())
            self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def place(self, side, part):
        """Where a button is now."""
        left, right = self.remote.geometry().left() - GAP, self.remote.geometry().right() + GAP
        wide, high = (left if side == 0 else self.width() - right) - EDGE, self.height() - 2 * EDGE
        return QRectF((EDGE if side == 0 else right) + part.x() * wide, EDGE + part.y() * high, part.width() * wide, part.height() * high).adjusted(1, 1, -1, -1)

    def typed(self, name):
        """What a key types now."""
        shift = "Shift" in self.on
        return SHIFT[name] if name in SHIFT and (shift != ("Caps" in self.on) if name.isalpha() else shift) else name

    def works(self, name):
        return self.can("A" if name in HOLD else self.typed(name))

    def at(self, point):
        return next((n for n, (name, side, part) in enumerate(self.keys) if self.place(side, part).contains(point) and self.works(name)), None)

    def mouseMoveEvent(self, event):
        self.over = self.at(event.pos())
        self.setCursor(Qt.ArrowCursor if self.over is None else Qt.PointingHandCursor)
        self.update()

    def leaveEvent(self, _):
        self.over = None
        self.update()

    def mousePressEvent(self, event):
        self.down = self.at(event.pos()) if event.button() == Qt.LeftButton else None
        if self.down is not None:
            name = self.keys[self.down][0]
            if name in HOLD:
                self.on ^= {name}
            else:
                self.pressed.emit(self.typed(name))
                self.on.discard("Shift")
        self.update()

    def mouseReleaseEvent(self, _):
        self.down = None
        self.update()

    def paintEvent(self, _):
        page, text = self.palette().color(QPalette.Window), self.palette().color(QPalette.WindowText)
        paint, font = QPainter(self), self.font()
        paint.setRenderHint(QPainter.Antialiasing)
        paint.fillRect(0, 0, self.width(), 1, QColor(mix(page, text, .09)))
        colour = QColor(WAY.get(self.way(), text.name()))
        tint = lambda grey, part: QColor(mix(QColor(mix(page, text, grey)), colour, part))  # a grey with a little of the colour
        for n, (name, side, part) in enumerate(self.keys):
            box, works, held = self.place(side, part), self.works(name), n == self.down or name in self.on
            paint.setPen(QPen(tint(.22, .16) if works else QColor(mix(page, text, .02)), 1))
            paint.setBrush(tint(.3, .4) if held else tint(.2, .2) if n == self.over and works else tint(.11, .1) if works else QColor(mix(page, text, .01)))
            paint.drawRoundedRect(box, 4, 4)
            words = "" if name == SPACE else self.typed(name).replace("Right ", "").replace("Num ", "")
            words = f"{words}  {self.bound()[name]}" if name in self.bound() else words
            font.setPixelSize(max(9, min(15, int(box.height() * (.55 if len(words) == 1 else .42)))))
            paint.setFont(font)
            while font.pixelSize() > 6 and paint.fontMetrics().horizontalAdvance(words) > box.width() - 3:
                font.setPixelSize(font.pixelSize() - 1)
                paint.setFont(font)
            paint.setPen(QColor(mix(page, text, 1 if works else .14)))
            paint.drawText(box, Qt.AlignCenter, words)


class Above(QWidget):
    """The page, with the keyboard under it, which takes half the height."""

    def __init__(self, page, keyboard):
        super().__init__()
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        whole.addWidget(page, 1)
        whole.addWidget(keyboard, 1)
