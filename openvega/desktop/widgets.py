"""Small building blocks shared by OpenVega's pages."""
import time

from PyQt5.QtCore import QEasingCurve, QPointF, QRectF, QSortFilterProxyModel, Qt, QTimer, QUrl, QVariantAnimation
from PyQt5.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QPainter, QPalette, QPen, QStandardItem, QStandardItemModel
from PyQt5.QtWidgets import QAbstractButton, QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy, QTreeView, QVBoxLayout, QWidget

from openvega.core import report as reports
from openvega.desktop.style import GREEN, GREY, RED, icon, mix, picture

CIRCLE = 44  # how wide the circle around a tool's icon is


class Table(QTreeView):
    """A plain, sortable, searchable list."""

    def __init__(self, columns):
        super().__init__(rootIsDecorated=False, uniformRowHeights=True, sortingEnabled=True)
        self.columns = columns
        self.setEditTriggers(QTreeView.NoEditTriggers)
        self.source, self.view = QStandardItemModel(), QSortFilterProxyModel()
        self.source.setHorizontalHeaderLabels(columns)
        self.view.setSourceModel(self.source)
        self.view.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.view.setFilterKeyColumn(-1)
        self.view.setSortRole(Qt.UserRole)
        self.setModel(self.view)
        self.sortByColumn(-1, Qt.AscendingOrder)

    def stretch(self, column):
        """This column takes whatever width the others leave."""
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(column, QHeaderView.Stretch)

    def fill(self, rows, bold=()):
        self.source.removeRows(0, self.source.rowCount())
        for n, row in enumerate(rows):
            items = []
            for value in row:
                value, order, *tip = value if isinstance(value, tuple) else (value, value)  # what it shows, how it sorts, and what it says on hover
                item = QStandardItem(str(value))
                item.setData(order, Qt.UserRole)
                item.setToolTip(str(tip[0] if tip else value))
                if n in bold:
                    font = item.font(); font.setBold(True); item.setFont(font)
                items.append(item)
            self.source.appendRow(items)
        for i in range(len(self.columns)):
            if self.header().sectionResizeMode(i) == QHeaderView.Stretch:
                continue
            self.resizeColumnToContents(i)
            self.setColumnWidth(i, min(self.columnWidth(i) + 8, 118))


class NameBox(QLineEdit):
    """A name to click and change. Its pencil can barely be seen until the mouse is on it."""

    def __init__(self, **kind):
        super().__init__(**kind)
        self.pencil = self.addAction(icon("pencil"), QLineEdit.TrailingPosition)
        self.light(False)

    def light(self, on):
        page = QApplication.palette()  # not its own, which is see-through
        self.pencil.setIcon(icon("pencil", GREY if on else mix(page.color(QPalette.Window), page.color(QPalette.Text), .09)))

    def enterEvent(self, event):
        self.light(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.light(False)
        super().leaveEvent(event)


class Press(QFrame):
    """A box that can be clicked."""

    def __init__(self, clicked, **kind):
        super().__init__(cursor=Qt.PointingHandCursor, **kind)
        self.clicked = clicked

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked()


class Choice(QComboBox):
    """A list to pick from, with an arrow so that it looks like one."""

    def paintEvent(self, event):
        super().paintEvent(event)
        QPainter(self).drawPixmap(self.width() - 22, (self.height() - 14) // 2, picture("open", GREY, 14))


def link(words, clicked):
    """An underlined word to click, the same everywhere."""
    return QLabel(f'<a href="x">{words}</a>', linkActivated=lambda _: clicked())


class Toggle(QWidget):
    """The button that opens a card: an arrow on its own round-cornered patch, right after the card's name. It turns over as the card opens."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(26, 22)
        self.far, self.over = 0.0, False  # far: 0 is closed, 1 is open

    def show_at(self, far):
        self.far = far
        self.update()

    def light(self, over):
        self.over = over
        self.update()

    def paintEvent(self, _):
        page, text = self.palette().color(QPalette.Window), self.palette().color(QPalette.WindowText)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(mix(page, text, .3 if self.over else .18)))
        painter.drawRoundedRect(self.rect(), 6, 6)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate(180 * self.far)
        painter.setPen(QPen(text, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolyline(QPointF(-4.5, -2), QPointF(0, 2.5), QPointF(4.5, -2))
        painter.end()


class Card(QFrame):
    """Every tool and every problem is one of these: a sign, a name, a short line, then its controls. When there is more to read, a click anywhere on it
    slides that open under them, and another click closes it. more: the text, as HTML."""

    def __init__(self, sign, name="", line="", *controls, more="", is_open=False, turned=lambda is_open: None, look="tile"):
        super().__init__(objectName=look)
        self.turned, self.is_open, edge = turned, False, look == "problem"  # that one has a border, which is as wide as this
        self.title, self.why, self.toggle = label(look="big", wordWrap=True), label(look="soft", wordWrap=True), Toggle()
        named = QHBoxLayout()
        named.setSpacing(10)
        named.addWidget(self.title)
        named.addWidget(self.toggle)
        named.addStretch()
        self.named, words = named, QVBoxLayout()
        words.setSpacing(3)
        words.addLayout(named)
        words.addWidget(self.why)
        top = QHBoxLayout()
        top.setSpacing(0)
        top.addWidget(sign)
        top.addSpacing(16)
        top.addLayout(words, 1)
        for part in controls:
            top.addSpacing(part) if isinstance(part, int) else top.addLayout(part) if isinstance(part, QHBoxLayout) else top.addWidget(part)
        self.more = label(wordWrap=True, textFormat=Qt.RichText)
        panel = QFrame(objectName="more")
        inside = QVBoxLayout(panel)
        inside.setContentsMargins(14, 11, 14, 12)
        inside.addWidget(self.more)
        self.slot = QWidget()  # its height is what moves
        around = QVBoxLayout(self.slot)
        around.setContentsMargins(CIRCLE + 16, 12, 0, 4)
        around.addWidget(panel)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(18 - edge, 14 - edge, 18 - edge, 14 - edge)
        whole.setSpacing(0)
        whole.addLayout(top)
        whole.addWidget(self.slot)
        self.moving = QVariantAnimation(self, duration=170, easingCurve=QEasingCurve.OutCubic, valueChanged=self.show_at)
        self.fill(name, line, more, is_open)

    def fill(self, name, line="", more="", is_open=False):
        self.title.setText(name)
        self.title.setWordWrap(not more)  # or it would leave no room beside it
        self.named.setStretch(0, 0 if more else 1)
        self.named.setStretch(2, 1 if more else 0)
        self.why.setText(line)
        self.why.setVisible(bool(line))
        self.more.setText(more)
        self.toggle.setVisible(bool(more))
        self.setCursor(Qt.PointingHandCursor if more else Qt.ArrowCursor)
        self.is_open = is_open and bool(more)
        self.moving.stop()
        self.show_at(float(self.is_open))

    def show_at(self, far):
        self.toggle.show_at(far)
        self.slot.setVisible(far > 0)
        self.slot.setMaximumHeight(16777215 if far == 1 else round(self.tall() * far))

    def tall(self):
        wide = self.width() - self.layout().contentsMargins().left() - self.layout().contentsMargins().right()
        return self.slot.layout().totalHeightForWidth(wide) if wide > 0 else self.slot.sizeHint().height()

    def turn(self, is_open):
        self.is_open = is_open
        self.moving.stop()
        self.moving.setStartValue(self.toggle.far)
        self.moving.setEndValue(float(is_open))
        self.moving.start()
        self.turned(is_open)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.more.text() and not any(part.isVisible() and part.geometry().contains(event.pos()) for part in self.findChildren(QLabel, options=Qt.FindDirectChildrenOnly) if "<a " in part.text()):
            self.turn(not self.is_open)

    def light(self, over):
        self.setProperty("over", over and bool(self.more.text()))
        self.style().unpolish(self)
        self.style().polish(self)
        self.toggle.light(over)

    def enterEvent(self, _):
        self.light(True)

    def leaveEvent(self, _):
        self.light(False)


class Problem(Card):
    """Something failed or can't be done. The only way OpenVega shows that, wherever it is: what failed, as people know it, a short reason if there is one,
    what may help when it is opened, and Report... while telemetry is off."""

    def __init__(self, title="", why="", report=None, more="", colour=RED, **kind):
        sign = QLabel(pixmap=picture("warning", colour, 24), alignment=Qt.AlignCenter)
        sign.setFixedSize(CIRCLE, CIRCLE)
        self.link = link("Report\u2026", lambda: self.reported())
        super().__init__(sign, title, why, 16, self.link, more=more, look="problem", **kind)
        self.say(title, why, report, more, self.is_open)

    def say(self, title, why="", report=None, more="", is_open=False):
        """Without a title there is no problem, and no card."""
        self.report = report
        self.fill(title, why, more, is_open)
        self.link.setText('<a href="x">Report\u2026</a>')
        self.link.setVisible(bool(report))
        self.look("")
        self.setHidden(not title)

    def look(self, look):
        self.link.setProperty("look", look)
        self.link.style().polish(self.link)

    def reported(self):
        if self.report():  # sent, not cancelled
            self.link.setText("Reported")
            self.look("soft")


class ReportView(QDialog):
    """Report dialog: says why reporting helps, shows the report exactly as it would be uploaded, and has an optional comment field. The comment is prepended to the report.
    Uploading is opt-in: there is no default button, so Enter does nothing. later: the report can still be sent from the device's history, so the cancel button reads "Not now"."""

    LEFT_OUT = ["Serial number", "IP address"]  # the IP: the PostHog project discards it

    def __init__(self, parent, report, later=False):
        super().__init__(parent, windowTitle="Error report")
        self.report = report
        self.text = text = QPlainTextEdit(report["text"], readOnly=True, objectName="log", lineWrapMode=QPlainTextEdit.NoWrap)
        fixed = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        fixed.setStyleHint(QFont.TypeWriter)  # a code font, so it is plain what gets uploaded
        text.setFont(fixed)
        box = max(120, min(340, QApplication.primaryScreen().availableGeometry().height() - 500))  # the other widgets take about 500 px, and the whole dialog has to fit a small laptop screen
        text.setMinimumSize(720, box)
        text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)  # use this height, not the size hint of the text box
        no, yes = QPushButton("Not now" if later else "Don't upload", clicked=self.reject), QPushButton("Upload anonymous report", clicked=self.accept)
        yes.setProperty("look", "main")
        for button in (no, yes):
            button.setAutoDefault(False)
        self.comment = QPlainTextEdit(maximumHeight=64)
        about = label(report["about"] + ' Want a reply? <a href="x">Report it on GitHub</a> instead.', wordWrap=True, textFormat=Qt.RichText)
        about.linkActivated.connect(lambda _: QDesktopServices.openUrl(QUrl(reports.issue(report, self.comment.toPlainText().strip()))))
        lines = QVBoxLayout(self)
        lines.setContentsMargins(18, 16, 18, 16)
        lines.addWidget(label(report["ask"], "big"))
        lines.addSpacing(8)
        lines.addWidget(about)
        lines.addSpacing(4)
        lines.addWidget(label("Not included:", "soft"))
        for thing in self.LEFT_OUT:
            lines.addWidget(label("\u2022  " + thing, "soft"))
        lines.addSpacing(12)
        lines.addWidget(text, 1)
        lines.addSpacing(14)
        lines.addWidget(label("Comment (optional)"))
        lines.addSpacing(4)
        lines.addWidget(self.comment)
        lines.addSpacing(12)
        lines.addLayout(row(*([label("You can still send it later, from this stick's History.", "soft")] if later else []), None, no, 8, yes))

    def filled(self):
        """Return the report to upload: the comment, if any, followed by the report as shown."""
        return reports.with_answers({**self.report, "text": self.text.toPlainText()}, [("Comment", self.comment.toPlainText().strip())])

    @classmethod
    def ask(cls, parent, report, later=False):
        """Show the dialog. Returns the report to upload, or None if it was cancelled."""
        view = cls(parent, report, later)
        return view.filled() if view.exec_() else None


class Switch(QAbstractButton):
    """An on and off switch."""

    def __init__(self, on, changed):
        super().__init__(checkable=True, checked=on, cursor=Qt.PointingHandCursor)
        self.setFixedSize(32, 18)
        self.toggled.connect(changed)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setOpacity(1 if self.isEnabled() else .45)  # held on by something else
        painter.setBrush(QColor(GREEN if self.isChecked() else GREY))
        painter.drawRoundedRect(self.rect(), 9, 9)
        painter.setBrush(Qt.white)
        painter.drawEllipse(QRectF(16 if self.isChecked() else 2, 2, 14, 14))


class Turning(QLabel):
    """A tool's icon while it waits: the same circle, with a piece of ring going around it."""

    def __init__(self, sign):
        super().__init__(pixmap=picture(sign, "#e6e6e6", 24), objectName="glyph", alignment=Qt.AlignCenter)
        self.setFixedSize(CIRCLE, CIRCLE)
        self.timer = QTimer(self, interval=40, timeout=self.update)
        self.timer.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.palette().color(QPalette.WindowText), 2, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), -round(time.monotonic() * 200 % 360) * 16, 90 * 16)  # by the clock, so it goes on when the page is drawn again
        painter.end()


def glyph(sign):
    """A tool's icon in its circle."""
    made = QLabel(pixmap=picture(sign, "#e6e6e6", 24), objectName="glyph", alignment=Qt.AlignCenter)
    made.setFixedSize(CIRCLE, CIRCLE)
    return made


def row(*parts):
    layout = QHBoxLayout()
    for part in parts:
        layout.addStretch() if part is None else layout.addSpacing(part) if isinstance(part, int) else layout.addWidget(part)
    return layout


def column(*parts, margin=8):
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(margin, margin, margin, margin)
    for part in parts:
        layout.addLayout(part) if isinstance(part, QHBoxLayout) else layout.addWidget(part)
    return box


def label(words="", look="", **kind):
    """Text in one of the styles in style.py: title, head, big, soft or small."""
    made = QLabel(words, **kind)
    made.setProperty("look", look)
    return made


def card(*parts, look="card", margin=12):
    """A box around some widgets, laid out like column()."""
    box = QFrame()
    box.setProperty("look", look)
    layout = QVBoxLayout(box)
    layout.setContentsMargins(margin + 3, margin, margin + 3, margin)
    for part in parts:
        layout.addLayout(part) if isinstance(part, QHBoxLayout) else layout.addWidget(part)
    return box


def empty(layout):
    """Remove everything in a layout."""
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            empty(item.layout())
