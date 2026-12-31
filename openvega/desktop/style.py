"""How OpenVega looks: colours, icons and the small controls it draws itself."""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap

from openvega import DATA, HOME
from openvega.core.look import AMBER, DARK, GREEN, GREY, ICONS, LIGHT, RED, WAY, YELLOW

__all__ = ["AMBER", "GREEN", "GREY", "RED", "WAY", "YELLOW", "dress", "icon", "logo", "mix", "picture"]

def canvas(width, height):
    picture = QPixmap(round(width * 2), round(height * 2))  # twice the size, so it is sharp on any screen
    picture.setDevicePixelRatio(2)
    picture.fill(Qt.transparent)
    paint = QPainter(picture)
    paint.setRenderHint(QPainter.Antialiasing)
    return picture, paint


def logo(size, file="OpenVega-Rounded.svg"):
    image = QIcon(str(HOME / "logo" / file)).pixmap(size * 2, size * 2)
    image.setDevicePixelRatio(2)
    return image


def picture(name, colour=GREY, size=18):
    image, paint = canvas(size, size)
    paint.scale(size / 24, size / 24)
    for kind, *n in ICONS[name]:
        paint.setPen(QPen(QColor(colour), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        paint.setBrush(Qt.NoBrush)
        if kind == "L":
            path = QPainterPath(QPointF(*n[:2]))
            for k in range(2, len(n), 2):
                path.lineTo(*n[k:k + 2])
            paint.drawPath(path)
        elif kind == "A":
            paint.drawArc(QRectF(*n[:4]), n[4] * 16, n[5] * 16)
        elif kind == "R":
            paint.drawRoundedRect(QRectF(*n[:4]), n[4], n[4])
        else:
            if kind == "F":
                paint.setPen(Qt.NoPen)
                paint.setBrush(QColor(colour))
            paint.drawEllipse(QPointF(*n[:2]), n[2], n[2])
    paint.end()
    return image


def icon(name, colour=GREY, size=18):
    made = QIcon(picture(name, colour, size))
    made.addPixmap(picture(name, colour, size), QIcon.Selected)
    return made


def mix(a, b, part):
    return QColor(*(round(x * (1 - part) + y * part) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3]))).name()


def dress(app, dark=True):
    """Plain greys: one behind the page, one behind the sidebar, and thin lines. Dark unless told otherwise."""
    page, side, raised, picked, text, soft, line = (DARK if dark else LIGHT).values()
    if not dark:
        WAY.update({"USB": "#1b7443", "Turnstile": "#1c66ad", "Bluetooth": "#7443bd", "CEC": "#97560f"})
    over = mix(QColor(side), QColor(text), .07)  # under the mouse
    font = app.font()
    size = font.pointSizeF() * .82  # a little smaller than the desktop's
    font.setPointSizeF(size)
    app.setFont(font)
    app.setStyle("Fusion")
    palette = QPalette(QColor(raised), QColor(page))
    for role, colour in ((QPalette.Base, page), (QPalette.Mid, mix(QColor(side), QColor(text), .34)), (QPalette.AlternateBase, page), (QPalette.WindowText, text), (QPalette.Text, text), (QPalette.ButtonText, text),
                         (QPalette.Highlight, mix(QColor(page), QColor(text), .2)), (QPalette.HighlightedText, text), (QPalette.Link, text)):
        palette.setColor(QPalette.Active, role, QColor(colour))
        palette.setColor(QPalette.Inactive, role, QColor(colour))
    app.setPalette(palette)
    ways = "".join(f"""
        QPushButton#way[way="{way}"] {{ color: {colour}; }}
        QPushButton#way[way="{way}"]:checked {{ background: {mix(QColor(page), QColor(colour), .32)}; color: {text}; font-weight: 600; }}
        QPushButton#way[way="{way}"]:disabled {{ color: {mix(QColor(side), QColor(colour), .4)}; }}
        QPushButton#combo[way="{way}"] {{ background: {mix(QColor(mix(QColor(page), QColor(text), .14)), QColor(colour), .1)}; }}
        QPushButton#combo[way="{way}"]:hover {{ background: {mix(QColor(mix(QColor(page), QColor(text), .22)), QColor(colour), .18)}; }}
""" for way, colour in WAY.items())
    app.setStyleSheet(f"""
        QLabel[look="soft"], QCheckBox {{ color: {soft}; }}
        QLabel[look="small"] {{ color: {soft}; font-size: {size * .9:.1f}pt; }}
        QLabel[look="head"], QLabel[look="section"] {{ font-weight: 600; }}
        QLabel[look="title"] {{ font-size: {size * 1.4:.1f}pt; font-weight: 600; }}
        QLabel[look="big"] {{ font-size: {size * 1.25:.1f}pt; font-weight: 600; }}
        QLabel[look="stick"] {{ color: white; font-weight: 600; }}
        QLabel[look="version"] {{ color: #c9ccd1; font-size: {size * .9:.1f}pt; }}
        QFrame#side {{ background: {side}; border: none; border-right: 1px solid {line}; }}
        QFrame#log {{ background: {side}; border: none; border-top: 1px solid {line}; }}
        QFrame#log QPlainTextEdit {{ background: {side}; border: none; border-top: 1px solid {line}; padding: 4px 10px; }}
        QFrame#facts {{ background: {side}; border: none; border-left: 1px solid {line}; }}
        QFrame#group {{ background: transparent; border: none; }}
        QFrame#grouphead {{ background: transparent; border: none; border-radius: 6px; }}
        QFrame#grouphead:hover {{ background: {over}; }}
        QFrame#section {{ background: transparent; border: none; border-radius: 6px; }}
        QFrame#section:hover {{ background: {mix(QColor(side), QColor(text), .1)}; }}
        QFrame#bound {{ background: transparent; border: 1px solid {line}; border-radius: 6px; }}
        QFrame#bound[now="on"]:hover {{ background: {mix(QColor(page), QColor(text), .06)}; }}
        QFrame#bound:disabled {{ border-color: transparent; }}
        QFrame#bound QLabel:disabled {{ color: {mix(QColor(page), QColor(text), .3)}; }}
        QLabel#key {{ min-width: 26px; min-height: 20px; border-radius: 4px; font-weight: 600; background: {mix(QColor(page), QColor(text), .12)}; }}
        QFrame#bound[now="on"] QLabel#key {{ background: {mix(QColor(page), QColor(WAY["USB"]), .45)}; }}
        QFrame#line {{ background: {line}; border: none; min-height: 1px; max-height: 1px; margin: 0; }}
        QFrame#window {{ background: {page}; border: 1px solid {line}; }}
        QFrame#topbar {{ background: {side}; border: none; border-bottom: 1px solid {line}; }}
        QFrame#setting {{ background: transparent; border: none; border-bottom: 1px solid {line}; }}
        QLabel[look="error"] {{ color: {RED}; }}
        QFrame#group QLabel, QFrame#facts QLabel {{ font-size: {size * .94:.1f}pt; }}
        QFrame#stick {{ background: transparent; border: none; border-radius: 6px; }}
        QFrame#stick:hover {{ background: {over}; }}
        QFrame#stick[picked="true"] {{ background: {picked}; }}
        QPushButton#add, QPushButton#coffee {{ background: transparent; border: none; border-radius: 0; padding: 6px 0 6px 11px; text-align: left; font-size: {size * .94:.1f}pt; }}
        QPushButton#bitcoin {{ background: transparent; border: none; border-radius: 0; padding: 6px 2px; }}
        QPushButton#coffee {{ color: {YELLOW if dark else "#7d6100"}; }}
        QPushButton#add:hover, QPushButton#coffee:hover, QPushButton#bitcoin:hover {{ background: {over}; }}
        QPushButton#add:checked {{ background: {picked}; }}
        QPushButton#add[sub="true"] {{ padding-left: 32px; }}
        QPushButton#add:disabled {{ color: {soft}; }}
        QPushButton#way {{ border-radius: 0; border-right: none; padding: 4px 0; }}
        QPushButton#way[end="left"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
        QPushButton#way[end="right"] {{ border-right: 1px solid {mix(QColor(page), QColor(text), .22)}; border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
        QPushButton#way[end="only"] {{ border-right: 1px solid {mix(QColor(page), QColor(text), .22)}; border-radius: 6px; }}
        QPushButton#way:checked {{ background: {picked}; }}
        QPushButton#typing {{ padding: 4px 0; }}
        QPushButton#typing:checked {{ background: {text}; border-color: {text}; color: {page}; }}
        QPushButton#combo {{ background: {mix(QColor(page), QColor(text), .16)}; border: 1px solid {line}; border-radius: 6px; padding: 0; font-size: {size * .88:.1f}pt; }}
        QPushButton#combo:hover {{ background: {mix(QColor(page), QColor(text), .26)}; }}
        QPushButton#combo[ask="true"] {{ color: #ff7b83; }}
        {ways}
        QPushButton#combo:disabled, QPushButton#combo[ask="true"]:disabled {{ color: {mix(QColor(side), QColor(text), .14)}; background: transparent; border-color: transparent; }}
        QPushButton#combo[now="held"] {{ border-color: #ffbd5b; }}
        QPushButton#combo[now="ok"] {{ border-color: #62da8c; background: #2d5c40; }}
        QPushButton#combo[now="failed"] {{ border-color: #ff6b73; background: #6b3439; }}
        QFrame#facts QPushButton[look="link"] {{ font-size: {size * .94:.1f}pt; padding: 0; }}
        QFrame#bottom {{ background: transparent; border: none; border-top: 1px solid {line}; }}
        QFrame[look="news"], QFrame[look="ask"] {{ background: {raised}; border: 1px solid {line}; border-radius: 8px; }}
        QPushButton {{ background: transparent; border: 1px solid {mix(QColor(page), QColor(text), .22)}; border-radius: 6px; padding: 3px 10px; }}
        QPushButton:hover {{ background: {mix(QColor(page), QColor(text), .07)}; }}
        QPushButton:pressed {{ background: {mix(QColor(page), QColor(text), .14)}; }}
        QPushButton:disabled {{ color: {mix(QColor(page), QColor(text), .38)}; border-color: {line}; }}
        QFrame#tile, QFrame[look="tile"] {{ background: {raised}; border-radius: 14px; }}
        QFrame#problem {{ background: {raised}; border: 1px solid {line}; border-radius: 14px; }}
        QFrame#tile[over="true"], QFrame#problem[over="true"] {{ background: {mix(QColor(raised), QColor(text), .045)}; }}
        QFrame#more {{ background: {side}; border: none; border-radius: 8px; }}
        QFrame#tile QPushButton {{ border-radius: 17px; padding: 0 18px; min-height: 34px; }}
        QFrame#tile QPushButton[look="main"] {{ padding: 0 28px; }}
        QFrame#tile QPushButton#way {{ border-radius: 0; padding: 0 14px; min-height: 30px; }}
        QFrame#tile QPushButton#way[end="left"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
        QFrame#tile QPushButton#way[end="right"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
        QFrame#tile QPushButton:checked {{ background: {picked}; border-color: {picked}; }}
        QWidget#custom QCheckBox {{ color: {text}; }}
        QLabel#glyph {{ background: {mix(QColor(raised), QColor(text), .07)}; border-radius: 22px; }}
        QPushButton[look="main"] {{ background: {text}; border-color: {text}; color: {page}; font-weight: 600; padding: 5px 10px; }}
        QPushButton[look="main"]:hover {{ background: {mix(QColor(text), QColor(page), .12)}; }}
        QPushButton[look="main"]:pressed {{ background: {mix(QColor(text), QColor(page), .3)}; }}
        QPushButton[look="main"]:disabled {{ background: {mix(QColor(page), QColor(text), .3)}; border-color: transparent; }}
        QPushButton[look="link"] {{ background: transparent; border: none; padding: 3px 2px; text-align: left; color: {soft}; }}
        QPushButton[look="link"]:hover {{ color: {text}; }}
        QDialogButtonBox {{ dialogbuttonbox-buttons-have-icons: 0; }}
        QCheckBox::indicator {{ width: 12px; height: 12px; border: 1px solid {soft}; border-radius: 3px; background: transparent; }}
        QCheckBox::indicator:checked {{ background: {text}; border-color: {text}; image: url({(DATA / ("tick-dark.png" if dark else "tick-light.png")).as_posix()}); }}
        QToolButton {{ border: none; border-radius: 6px; padding: 2px; }}
        QToolButton:hover {{ background: {mix(QColor(side), QColor(text), .13)}; }}
        QToolButton::menu-indicator {{ image: none; }}
        QComboBox {{ background: {raised}; border: 1px solid {line}; border-radius: 6px; padding: 3px 7px; }}
        QComboBox::drop-down {{ border: none; width: 18px; }}
        QComboBox QAbstractItemView {{ background: {raised}; border: 1px solid {line}; outline: none; }}
        QLineEdit, QDialog QPlainTextEdit {{ background: {raised}; border: 1px solid {line}; border-radius: 6px; padding: 3px 7px; }}
        QLabel#dot {{ background: {AMBER}; border-radius: 3px; }}
        QLineEdit:focus {{ border-color: {soft}; }}
        QLineEdit#name {{ background: transparent; border-color: transparent; font-size: {size * 1.4:.1f}pt; font-weight: 600; padding: 1px 0; }}
        QLineEdit#name:focus {{ border-color: transparent; border-bottom-color: {soft}; border-radius: 0; }}
        QPlainTextEdit, QTextBrowser, QTreeView {{ background: transparent; border: none; outline: none; }}
        QPlainTextEdit#log {{ background: {side}; border: 1px solid {line}; border-radius: 6px; padding: 8px; font-family: monospace; }}
        QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
        QTreeView::item {{ padding: 3px 2px; }}
        QTreeView::item:hover {{ background: {mix(QColor(page), QColor(text), .05)}; }}
        QTreeView::item:selected {{ background: {mix(QColor(page), QColor(text), .12)}; color: {text}; }}
        QHeaderView {{ background: transparent; }}
        QHeaderView::section {{ background: {page}; color: {soft}; border: none; border-bottom: 1px solid {line}; padding: 4px 6px; }}
        QTabWidget::pane {{ border: none; border-top: 1px solid {line}; }}
        QTabBar::tab {{ background: transparent; border: none; border-bottom: 2px solid transparent; color: {soft}; padding: 5px 2px; margin-right: 18px; }}
        QTabBar::tab:hover {{ color: {text}; }}
        QTabBar::tab:selected {{ color: {text}; border-bottom-color: {text}; }}
        QMenu {{ background: {raised}; border: 1px solid {line}; padding: 4px; }}
        QMenu::item {{ padding: 4px 16px 4px 10px; border-radius: 4px; }}
        QMenu::item:selected {{ background: {mix(QColor(raised), QColor(text), .12)}; }}
        QMenu::item:disabled {{ color: {soft}; background: transparent; }}
        QMenu::separator {{ background: {line}; height: 1px; margin: 4px 6px; }}
        QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
        QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
        QScrollBar::handle {{ background: {mix(QColor(page), QColor(text), .22)}; border-radius: 4px; margin: 1px 2px 1px 1px; min-height: 30px; min-width: 30px; }}
        QScrollBar::handle:hover {{ background: {mix(QColor(page), QColor(text), .36)}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
        QSplitter::handle {{ background: transparent; }}
        QStatusBar {{ background: {page}; color: {soft}; }}
        QToolTip {{ background: {raised}; color: {text}; border: 1px solid {line}; padding: 3px; }}
    """)
