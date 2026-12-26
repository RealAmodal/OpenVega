"""The bar at the top of the window, drawn by OpenVega so the sidebar buttons can be in it. It moves and closes the window like any other."""
from PyQt5.QtCore import QSize, Qt
from PyQt5.QtWidgets import QFrame, QLabel, QToolButton, QWidget

from openvega.desktop.style import icon
from openvega.desktop.widgets import row

T, B, L, R = Qt.TopEdge, Qt.BottomEdge, Qt.LeftEdge, Qt.RightEdge


class TopBar(QFrame):
    def __init__(self, window, left, right):
        super().__init__(objectName="topbar")
        self.setFixedHeight(36)
        colour = self.palette().windowText().color()
        self.small, self.large, self.shut = (QToolButton(icon=icon(sign, colour, 15), iconSize=QSize(15, 15), toolTip=words, clicked=act) for sign, words, act in (
            ("minus", "Minimise", window.showMinimized), ("square", "Maximise", self.resize_window), ("cross", "Close", window.close)))
        for button in (self.small, self.large, self.shut):
            button.setFixedSize(26, 24)
            button.setFocusPolicy(Qt.NoFocus)
        self.setLayout(row(left, None, right, 6, self.small, self.large, self.shut))
        self.layout().setContentsMargins(7, 0, 6, 0)
        self.layout().setSpacing(2)
        self.title = QLabel("OpenVega", self, alignment=Qt.AlignCenter)
        self.title.setProperty("look", "soft")
        self.title.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.title.lower()

    def resize_window(self):
        window = self.window()
        window.showNormal() if window.isMaximized() else window.showMaximized()

    def resizeEvent(self, _):
        self.title.setGeometry(self.rect())  # in the middle of the window, whatever is beside it

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.resize_window()


class Edge(QWidget):
    """A thin strip along one side or corner of the window, to change its size with."""

    def __init__(self, window, edges):
        super().__init__(window)
        self.edges = edges
        self.setCursor({int(T): Qt.SizeVerCursor, int(B): Qt.SizeVerCursor, int(L): Qt.SizeHorCursor, int(R): Qt.SizeHorCursor,
                        int(T | L): Qt.SizeFDiagCursor, int(B | R): Qt.SizeFDiagCursor}.get(int(edges), Qt.SizeBDiagCursor))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemResize(self.edges)

    def place(self, wide, high, hide):
        thin, corner, e = 4, 8, self.edges
        across = (0, corner) if e & L else (wide - corner, corner) if e & R else (corner, wide - 2 * corner)
        down = (0, corner) if e & T else (high - corner, corner) if e & B else (corner, high - 2 * corner)
        if int(e) in (int(T), int(B)):
            down = (0 if e & T else high - thin, thin)
        if int(e) in (int(L), int(R)):
            across = (0 if e & L else wide - thin, thin)
        self.setGeometry(across[0], down[0], across[1], down[1])
        self.setVisible(not hide)
        self.raise_()


def edges(window):
    return [Edge(window, e) for e in (T, B, L, R, T | L, T | R, B | L, B | R)]
