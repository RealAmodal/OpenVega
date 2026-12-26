"""The Log under the page: core/log.py as it comes in. Closed until you open it."""
from PyQt5.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFontDatabase
from PyQt5.QtWidgets import QFrame, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget

from openvega.core import log
from openvega.desktop.widgets import Toggle, label, row


class Lines(QPlainTextEdit):
    """As high as this, or lower where the on-screen keyboard needs the room."""

    def sizeHint(self):
        return QSize(256, 230)


class LogBar(QFrame):
    moved = pyqtSignal()

    def __init__(self):
        super().__init__(objectName="log")
        self.arrow, self.shown = Toggle(), 0  # shown: how many lines of the log are in here
        self.text = Lines(readOnly=True, lineWrapMode=QPlainTextEdit.NoWrap, maximumBlockCount=log.LINES.maxlen)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.text.setMinimumHeight(60)
        self.text.hide()
        head = QWidget(cursor=Qt.PointingHandCursor)
        line = row(label("Log"), 8, self.arrow, None)
        line.setContentsMargins(14, 3, 14, 3)
        head.setLayout(line)
        head.mousePressEvent = lambda _: self.turn(self.text.isHidden())
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        whole.addWidget(head)
        whole.addWidget(self.text)
        self.timer = QTimer(self, interval=120, timeout=self.more)

    def turn(self, is_open):
        self.text.setVisible(is_open)
        self.arrow.show_at(float(is_open))
        self.timer.start() if is_open else self.timer.stop()
        self.more()

    def moveEvent(self, _):
        self.moved.emit()

    def more(self):
        """What came since the last time. It only moves along while you are at the end of it."""
        new = min(log.count - self.shown, len(log.LINES))
        if self.text.isHidden() or not new:
            return
        with log.lock:
            lines, self.shown = list(log.LINES)[-new:], log.count
        bar = self.text.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 2
        self.text.appendPlainText("\n".join(lines))
        if at_end:
            bar.setValue(bar.maximum())
