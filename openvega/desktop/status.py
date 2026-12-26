"""Pages of text from OpenVega's GitHub page: Help, which has its own copy for when there's no internet, and Project Status, PROGRESS.md as written."""
import html
import re

from PyQt5.QtCore import QBuffer, Qt, QUrl
from PyQt5.QtGui import QColor, QMovie, QPixmap, QTextCharFormat, QTextCursor, QTextDocument, QTextImageFormat, QTextLength, QTextTableFormat
from PyQt5.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

from openvega.desktop.style import AMBER
from openvega.core import pages, web
from openvega.core.tools import WORKING
from openvega.core.web import GITHUB, HELP_FILE, RAW, STATUS_FILE
from openvega.desktop.loop import Loop
from openvega.desktop.widgets import label, row

OWN = pages.HELP
WIDE = 720  # the most a picture takes
PLACE, END = "\ue000", "\ue001"  # where a picture comes that GitHub places with HTML, and where the text beside it ends


def written(lines):
    """Lines from core/pages.py as HTML."""
    bold = lambda words: re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(words, quote=False))
    made = "".join(f"<table cellspacing=0><tr><td width=20 style='padding: 2px 0'>{sign}</td><td style='padding: 2px 0'>{bold(words)}</td></tr></table>" if sign else f"<p style='margin: 2px 0'>{bold(words)}</p>" for sign, words in lines)
    return made.replace("</table><table cellspacing=0>", "")  # one list, not one for each line


def helps(part):
    """One part of the Help page, for a card."""
    return written(pages.helps(part))


class Text(QTextBrowser):
    """Text with the pictures that go with it on GitHub. They are only ever loaded from there, one by one, and a moving one moves."""
    pictures = {}  # name: QMovie, which holds a still picture too

    def loadResource(self, kind, name):
        if kind != QTextDocument.ImageResource:
            return super().loadResource(kind, name)
        return self.drawn(name.toString())

    def drawn(self, name):
        """At its own size, or as wide as the page. A thin empty line until it is there."""
        movie = self.pictures.get(name)
        whole = movie.currentPixmap() if movie else QPixmap()
        if whole.isNull():
            empty = QPixmap(1, 1)
            empty.fill(Qt.transparent)
            return empty
        sharp, wide = self.devicePixelRatioF(), min(whole.width(), WIDE, self.viewport().width() - 4)
        made = whole.scaledToWidth(round(wide * sharp), Qt.SmoothTransformation)
        made.setDevicePixelRatio(sharp)
        return made

    def show_pictures(self, names, loop):
        self.pictures = {name: self.pictures[name] for name in names if name in self.pictures}
        self.again()
        for name in names:
            if name not in self.pictures:
                web.fetch(loop, name, lambda data, name=name: data and self.came(name, data), RAW, 30, picture=True)

    def came(self, name, data):
        movie = QMovie(self)
        movie.held = QBuffer(movie)
        movie.held.setData(data)
        movie.held.open(QBuffer.ReadOnly)
        movie.setDevice(movie.held)
        if not movie.isValid() or not movie.jumpToFrame(0):
            return
        self.pictures[name] = movie
        self.again()
        if movie.frameCount() > 1:
            movie.frameChanged.connect(lambda _: self.isVisible() and self.put(name))
            movie.start()

    def put_in(self, name, wide, beside):
        """A picture on the right of its text, or in a line of it. GitHub does that with HTML, which Qt's Markdown leaves the text out for."""
        mark = self.document().find(PLACE)
        if mark.isNull():
            return
        end = self.document().find(END, mark) if beside else QTextCursor()
        if not end.isNull():  # a table without lines: the text, and the picture
            text = QTextCursor(mark.block().next())
            text.setPosition(end.block().position() - 1, QTextCursor.KeepAnchor)
            text = text.selection()
            mark.setPosition(end.position(), QTextCursor.KeepAnchor)
            look = QTextTableFormat()
            look.setBorder(0)
            look.setCellPadding(0)
            look.setCellSpacing(0)
            look.setWidth(QTextLength(QTextLength.PercentageLength, 100))
            look.setColumnWidthConstraints([QTextLength(), QTextLength(QTextLength.FixedLength, wide * .75 + 16)])
            mark.removeSelectedText()
            table = mark.insertTable(1, 2, look)
            table.cellAt(0, 0).firstCursorPosition().insertFragment(text)
            first = table.cellAt(0, 0).firstCursorPosition()
            if not first.block().text():  # a list starts one line too low
                first.deleteChar()
            mark = table.cellAt(0, 1).firstCursorPosition()
            right = mark.blockFormat()
            right.setAlignment(Qt.AlignRight)
            mark.setBlockFormat(right)
        else:
            mark.removeSelectedText()
        shape = QTextImageFormat()
        shape.setName(name)
        shape.setWidth(wide * .75)  # the text is smaller here than on GitHub too
        shape.setVerticalAlignment(QTextCharFormat.AlignMiddle)
        mark.insertImage(shape)

    def put(self, name):
        self.document().addResource(QTextDocument.ImageResource, QUrl(name), self.drawn(name))
        self.viewport().update()

    def again(self):
        """Another picture, or another width: they take another place."""
        for name in self.pictures:
            self.put(name)
        self.document().markContentsDirty(0, self.document().characterCount())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.pictures and event.size().width() != event.oldSize().width():
            self.again()


class Page(QWidget):
    def __init__(self, title):
        super().__init__()
        self.loop, self.asked = Loop(self), None  # asked: the newest ask
        top = row(label(title, "title"), None)
        top.setContentsMargins(0, 7, 0, 10)
        self.text = Text(openExternalLinks=True)
        self.text.document().setDocumentMargin(0)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 12)
        whole.setSpacing(0)
        whole.addLayout(top)
        whole.addWidget(self.text, 1)

    def fetch(self, name):
        """The newest copy from GitHub. A new ask replaces one still waiting."""
        self.asked = mine = object()
        web.fetch(self.loop, name, lambda words: self.asked is mine and self.loaded(words), RAW)

    def show_markdown(self, words):
        """Markdown, with room above each heading, and links underlined so they look like links."""
        self.text.setMarkdown(words)
        block = self.text.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level:
                shape = block.blockFormat()
                shape.setTopMargin((8 if level > 3 else 18) if block.blockNumber() else 0)
                QTextCursor(block).setBlockFormat(shape)
            part = block.begin()
            while not part.atEnd():
                piece = part.fragment()
                if piece.isValid() and piece.charFormat().isAnchor():
                    mark, line = QTextCursor(self.text.document()), QTextCharFormat()
                    mark.setPosition(piece.position())
                    mark.setPosition(piece.position() + piece.length(), QTextCursor.KeepAnchor)
                    line.setFontUnderline(True)
                    mark.mergeCharFormat(line)
                part += 1
            block = block.next()


class Help(Page):
    def __init__(self, title):
        super().__init__(title)
        self.show_help(OWN.read_text(encoding="utf-8"))  # at once, and also when there's no internet

    def look(self):
        self.fetch(HELP_FILE)

    def loaded(self, words):
        self.show_help(words or OWN.read_text(encoding="utf-8") + f"\n\nThis is the copy that came with OpenVega. [The newest is on GitHub]({GITHUB + HELP_FILE}).\n")

    def show_help(self, words):
        self.show_markdown(words)
        first, amber = QTextCursor(self.text.document()), QTextCharFormat()  # the first heading is the warning
        first.select(QTextCursor.BlockUnderCursor)
        amber.setForeground(QColor(AMBER))
        first.mergeCharFormat(amber)


class Status(Page):
    def __init__(self, title):
        super().__init__(title)

    def look(self):
        if not self.text.toPlainText():
            self.text.setPlainText(WORKING)
        self.fetch(STATUS_FILE)

    def loaded(self, words):
        placed = re.findall(r'<img align="(right|center)" width="(\d+)" src="([^"]+)"[^>]*>', words or "")
        words = re.sub(r'<img align="(right|center)"[^>]*>', PLACE, (words or "").replace('<br clear="right">', END))
        self.show_markdown(words or f"Could not load from GitHub. [Open it on GitHub]({GITHUB + STATUS_FILE}).")
        for side, wide, name in placed:
            self.text.put_in(name, int(wide), side == "right")
        self.text.show_pictures([name for name in [name for *_, name in placed] + re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", words) if "://" not in name and ".." not in name], self.loop)
