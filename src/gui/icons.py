"""Line icons drawn at one stroke weight, in the colors a state needs.

Adapted from diino54/Vela, MIT licensed. See assets/VELA-LICENSE.txt.
"""

from functools import lru_cache

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .appearance import TOKENS

STROKE = 1.5  # logical px at every size
SHAPES = {
    "minus": "M6 12h12",
    "plus": "M12 6v12M6 12h12",
    "refresh": "M20 8a8 8 0 1 0 0 8M20 3v5h-5",
    "up": "m6 14.5 6-6 6 6",
    "down": "m6 9.5 6 6 6-6",
}


@lru_cache(maxsize=64)
def line_pixmap(name, side, color, ratio=2):
    """One icon in one color; side is in logical pixels."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{STROKE * 24 / side:.3f}" '
        f'stroke-linecap="round" stroke-linejoin="round"><path d="{SHAPES[name]}"/></svg>'
    )
    pixmap = QPixmap(QSize(side, side) * ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def line_icon(name, side, color=TOKENS["BODY"]):
    icon = QIcon()
    for ratio in (1, 2, 3):
        icon.addPixmap(line_pixmap(name, side, color, ratio), QIcon.Normal)
        icon.addPixmap(line_pixmap(name, side, TOKENS["OFF"], ratio), QIcon.Disabled)
    return icon
