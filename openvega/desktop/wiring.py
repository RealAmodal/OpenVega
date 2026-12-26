"""How an ESP32-S3 is connected: flat shapes, traced to scale from a picture 2000 wide. The sidebar has the board and what it is to a stick from it, small."""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import QApplication, QLabel, QWidget

from openvega import DATA
from openvega.core.look import CHIP, SOLID
from openvega.core.names import USES
from openvega.desktop.style import GREEN, canvas, logo

SCALE, LEFT, TOP, WIDE, HIGH = .3, 20, 165, 1550, 1290
CABLE, BOARD, METAL, SPLITTER, CHARGER, FRAME, SCREEN, THOUGHT = "#8b8c92", "#0d0e10", "#b9bbc0", "#66738c", "#e4e5e8", "#45474d", "#0d0e10", "#3b3c42"
CABLES = (  # the points each one goes through
    ((275, 470), (276, 400), (298, 295), (355, 225), (462, 181), (565, 220), (640, 310), (660, 400), (660, 540)),
    ((737, 540), (739, 450), (785, 365), (850, 275), (925, 231), (1015, 262), (1064, 330), (1074, 410), (1074, 470)),
    ((470, 738), (515, 755), (534, 810), (518, 875), (450, 932), (375, 945), (340, 975), (337, 1050)))
PLUGS = (  # USB-C at the board and the splitter, USB-A at the other ends: x, y, wide, high
    (234, 510, 82, 97), (260, 455, 30, 60), (629, 583, 62, 99), (646, 520, 29, 68), (706, 583, 62, 99), (722, 520, 30, 68), (1033, 510, 82, 97), (1060, 455, 29, 60),
    (327, 707, 97, 61), (418, 722, 62, 31), (297, 1043, 81, 102), (324, 988, 27, 60))


def through(points):
    """A smooth line through all of these."""
    line, dots = QPainterPath(QPointF(*points[0])), [QPointF(*p) for p in (points[0], *points, points[-1])]
    for a, b, c, d in zip(dots, dots[1:], dots[2:], dots[3:]):
        line.cubicTo(b + (c - a) / 6, c - (d - b) / 6, c)
    return line


def block(paint, colour, x, y, wide, high, corner=0):
    paint.setPen(Qt.NoPen)
    paint.setBrush(QColor(colour))
    paint.drawRoundedRect(QRectF(x, y, wide, high), corner, corner)


def solid(paint, name, colour):
    """The keyboard or the network socket."""
    whole, (_, _, boxes, hole) = QPainterPath(), SOLID[name]
    for x, y, wide, high, corner in boxes:
        whole.addRoundedRect(QRectF(x, y, wide, high), corner, corner)
    if hole:
        whole.addPolygon(QPolygonF([QPointF(*p) for p in (*hole, hole[0])]))
    paint.fillPath(whole, QColor(colour))


def use(name):
    """One of those as an icon, or that it is connected over Bluetooth."""
    if name == "bluetooth":
        return bluetooth_icon()
    wide, high, *_ = SOLID[name]
    part = 15 / 76
    image, paint = canvas(wide * part, 15)
    paint.scale(part, part)
    paint.translate(0, (76 - high) / 2)
    solid(paint, name, GREEN)
    paint.end()
    return QLabel(pixmap=image, toolTip=USES[name], accessibleName=USES[name])


def bluetooth_icon():
    """As large and as green as the other two, with the sign left out of it."""
    image, paint = canvas(15, 15)
    paint.scale(15 / 76, 15 / 76)
    whole, sign = QPainterPath(), QPainterPath()
    whole.addRoundedRect(QRectF(0, 0, 76, 76), 9, 9)
    paint.fillPath(whole, QColor(GREEN))
    sign.addPolygon(QPolygonF([QPointF(*p) for p in ((23, 26), (52, 50), (38, 63), (38, 13), (52, 26), (23, 50))]))
    paint.setCompositionMode(QPainter.CompositionMode_Clear)
    paint.setPen(QPen(Qt.black, 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    paint.setBrush(Qt.NoBrush)
    paint.drawPath(sign)
    paint.end()
    return QLabel(pixmap=image, toolTip=USES["bluetooth"], accessibleName=USES["bluetooth"])


def board_icon(board):
    """The ESP32-S3 lying down, its two ports on the left, with the end of its name on the chip. Faint while it is in no stick."""
    wide, high, chip = 46, 17, 28
    image, paint = canvas(wide, high)
    paint.setOpacity(1 if board.ready else .4)
    for y in (2.5, 9.5):
        block(paint, CHIP["metal"], 0, y, 5, 5, 1)
    block(paint, CHIP["body"], 3, 0, wide - 3, high, 2.5)
    block(paint, CHIP["metal"], wide - chip - 3, 2.5, chip, 12, 1.5)
    font = QFont(QApplication.font())
    font.setPixelSize(9)
    font.setBold(True)
    paint.setFont(font)
    paint.setPen(QColor(CHIP["ink"]))
    paint.drawText(QRectF(wide - chip - 3, 2.5, chip, 12), Qt.AlignCenter, board.mark())
    paint.end()
    return QLabel(pixmap=image, toolTip=board.label(), accessibleName=board.label())


class Wiring(QWidget):
    def __init__(self):
        super().__init__(accessibleName="The USB port of the ESP32-S3 goes to the Fire Stick through a splitter with a charger, and its COM port to this computer. The Fire Stick sees a network adapter and a keyboard")
        self.stick = QPixmap(str(DATA / "AFTCA002/stick.png"))
        self.setFixedSize(round(WIDE * SCALE), round(HIGH * SCALE))

    def paintEvent(self, _):
        paint = QPainter(self)
        paint.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        paint.scale(SCALE, SCALE)
        paint.translate(-LEFT, -TOP)

        def shape(colour, x, y, wide, high, corner=0):
            paint.setPen(Qt.NoPen)
            paint.setBrush(QColor(colour))
            paint.drawRoundedRect(QRectF(x, y, wide, high), corner, corner)

        def say(words, x, y, wide, high, size, colour="#ffffff", bold=False, side=Qt.AlignHCenter):
            font = self.font()
            font.setPixelSize(size)
            font.setBold(bold)
            paint.setFont(font)
            paint.setPen(QColor(colour))
            paint.drawText(QRectF(x, y, wide, high), Qt.AlignVCenter | side, words)

        for points in CABLES:
            paint.setBrush(Qt.NoBrush)
            paint.setPen(QPen(QColor(CABLE), 14, Qt.SolidLine, Qt.FlatCap))
            paint.drawPath(through(points))

        # the charger
        for x in (287, 368):
            shape(METAL, x, 1370, 20, 75, 8)
        shape(CHARGER, 261, 1300, 155, 77, 6)
        shape(CHARGER, 227, 1145, 217, 165, 22)

        # the splitter, in the side of the Fire Stick
        shape(METAL, 205, 712, 25, 50)
        shape(SPLITTER, 226, 607, 101, 167, 8)
        say("OTG", 226, 607, 101, 167, 38, bold=True)
        paint.save()
        paint.translate(211, 420)
        paint.rotate(90)
        paint.drawPixmap(QRectF(0, 0, 665, 182), self.stick, QRectF(self.stick.rect()))
        paint.restore()

        # what the Fire Stick thinks is plugged in: a network socket and a keyboard
        shape(THOUGHT, 139, 384, 22, 22, 11)
        shape(THOUGHT, 164, 340, 32, 32, 16)
        shape(THOUGHT, 20, 178, 218, 150, 40)
        for name, x, y in (("ethernet", 42, 214), ("keyboard", 128, 221)):
            paint.save()
            paint.translate(x, y)
            solid(paint, name, CHARGER)
            paint.restore()

        # the board, its ports up: USB on the left, COM on the right
        shape(BOARD, 636, 1050, 119, 55)
        shape(BOARD, 605, 684, 183, 378, 6)
        shape(METAL, 641, 942, 108, 118)
        say("S3", 641, 942, 108, 118, 60, BOARD, True)
        for x, name in ((630, "USB"), (710, "COM")):
            shape(METAL, x, 680, 57, 58, 5)
            say(name, x - 20, 742, 97, 40, 30)

        # this computer
        shape(FRAME, 987, 608, 573, 383, 16)
        shape(SCREEN, 1031, 648, 486, 302)
        mark, corners = logo(40, "OpenVega.svg"), QPainterPath()
        corners.addRoundedRect(QRectF(1086, 739, 120, 120), 12, 12)
        paint.save()
        paint.setClipPath(corners)
        paint.drawPixmap(QRectF(1086, 739, 120, 120), mark, QRectF(mark.rect()))
        paint.restore()
        say("OpenVega", 1227, 739, 280, 120, 50, bold=True, side=Qt.AlignLeft)

        for plug in PLUGS:
            shape(CABLE, *plug, 7)
