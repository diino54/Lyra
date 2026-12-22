"""The music is the only lamp in Lyra: violet light rising from the spectrum.

Adapted from diino54/Vela, MIT licensed. See assets/VELA-LICENSE.txt.

RoomLight paints one cached backdrop for the window, brightest behind the bars
and falling off toward the edges. Glass surfaces are translucent, so they take
that light without a blur of their own. Bypass turns the lamp down. The light
never follows the sound, so it costs nothing while music plays.
"""

import math
import random
from functools import lru_cache

from PySide6.QtCore import QEasingCurve, QObject, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPixmap, QRadialGradient

ROOM = QColor("#08060d")  # the unlit window
FADE = 420
STEP = 8  # the light is computed at one eighth of the window and scaled up
LAMP = 0.7  # height of the lamp inside the plot: the middle of the bars
# Light over the plot, row by row: warm on the bass side, cooler at the treble,
# and strongest at the bottom, where the bars stand.
COLORS = (
    "2b1a4e 2c1b54 2c1c59 2b1c5d 2a1d5f 281e5e 271e5c 261e58",
    "4a2478 482579 462780 432883 402985 3e2982 3b297c 382872",
    "7a34a8 7434ae 6c36b4 6637b7 5f38b8 5938b2 5337a8 4d359c",
    "a244c6 9744cb 8a45ce 7e45cf 7345cc 6a44c4 6042b7 573fa8",
    "8e3cb0 853cb4 7a3db9 703db9 673db5 5e3cad 563aa3 4e3896",
)
BYPASSED = 0.34  # how much of the light is left
_grain = None


def color_field(lit):
    """The light as a tiny image; scaling it up smoothly blurs it."""
    rows = [row.split() for row in COLORS]
    image = QImage(len(rows[0]), len(rows), QImage.Format_RGB32)
    for y, row in enumerate(rows):
        for x, name in enumerate(row):
            color = QColor("#" + name)
            if not lit:
                hue, saturation, level, _ = color.getHslF()
                color = QColor.fromHslF(hue, saturation * 0.4, level)
            image.setPixelColor(x, y, color)
    return image


def diffuse(image, radius, passes=2):
    """A true blur for small opaque images: average shifted copies, then repeat.

    Scaling alone leaves visible cells; 64-bit color keeps dark ramps smooth.
    """
    image = image.convertToFormat(QImage.Format_RGBA64_Premultiplied)
    for _ in range(passes):
        for dx, dy in ((1, 0), (0, 1)):
            result = image.copy()
            painter = QPainter(result)
            for count in range(1, 2 * radius + 1):
                shift = (count + 1) // 2 * (1 if count % 2 else -1)
                painter.setOpacity(1 / (count + 1))
                painter.drawImage(shift * dx, shift * dy, image)
            painter.end()
            image = result
    return image


def grain():
    """Fixed fine noise: a matte texture that also hides gradient banding."""
    global _grain
    if _grain is None:
        source = random.Random(1)
        pixels = bytearray()
        for _ in range(160 * 160):
            level = 255 if source.random() < 0.5 else 0
            pixels.extend((level, level, level, source.randrange(0, 6)))
        _grain = QImage(bytes(pixels), 160, 160, 640, QImage.Format_RGBA8888).copy()
    return _grain


def render_light(lit, size, stage, lamp, scale):
    """Paint the window's backdrop around the plot's rectangle."""
    width, height = max(2, size.width() // STEP), max(2, size.height() // STEP)
    colors = color_field(lit).convertToFormat(QImage.Format_RGBA64_Premultiplied)
    small = QRectF(stage.x() / STEP, stage.y() / STEP, stage.width() / STEP, stage.height() / STEP)
    strength = 1.0 if lit else BYPASSED
    field = QImage(width, height, QImage.Format_RGBA64_Premultiplied)
    field.fill(Qt.black)
    painter = QPainter(field)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    grow = small.width() * 0.1
    # A wide wash over the whole room, then the halo right behind the plot.
    painter.setOpacity(0.5 * strength)
    painter.drawImage(QRectF(0, 0, width, height), colors)
    painter.setOpacity(strength)
    painter.drawImage(small.adjusted(-grow, -grow, grow, grow), colors)
    painter.end()
    field = diffuse(field, max(3, width // 26))
    painter = QPainter(field)
    painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    center = lamp / STEP
    reach = math.hypot(max(center.x(), width - center.x()), max(center.y(), height - center.y()))
    fall = QRadialGradient(QPointF(0, 0), 1.0)
    for stop, alpha in ((0, 200), (0.3, 172), (0.55, 124), (0.8, 82), (1, 50)):
        fall.setColorAt(stop, QColor(0, 0, 0, alpha))
    painter.translate(center)
    painter.scale(reach, reach * 0.86)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QBrush(fall))
    painter.drawRect(QRectF(-4, -4, 8, 8))
    painter.end()
    canvas = QImage(round(size.width() * scale), round(size.height() * scale), QImage.Format_RGBX64)
    canvas.fill(ROOM)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.drawImage(QRectF(canvas.rect()), field)
    painter.fillRect(canvas.rect(), QBrush(grain()))
    painter.end()
    result = QPixmap.fromImage(canvas.convertToFormat(QImage.Format_RGB32))
    result.setDevicePixelRatio(scale)
    return result


@lru_cache(maxsize=2)
def pale(lit):
    """The light as one pale color, for the edges of glass."""
    image = color_field(lit).scaled(1, 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    color = image.pixelColor(0, 0)
    return QColor.fromHslF(color.hslHueF(), min(0.9, color.hslSaturationF() + 0.2), 0.82)


class RoomLight(QObject):
    """Own the light, its dimming and the cached backdrops."""

    changed = Signal()

    def __init__(self, window, stage):
        super().__init__(window)
        self.window = window
        self.stage = stage  # function returning the plot's rectangle in the window
        self.lit = True
        self.amount = 1.0  # 0 is fully bypassed
        self.cache = {}
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(FADE)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.valueChanged.connect(self._advance)

    def set_lit(self, lit, animate=True):
        if lit == self.lit:
            return
        self.lit = lit
        self.motion.stop()
        if animate and self.window.isVisible():
            self.motion.setStartValue(self.amount)
            self.motion.setEndValue(float(lit))
            self.motion.start()
        else:
            self._advance(lit)

    def _advance(self, value):
        self.amount = float(value)
        self.changed.emit()

    def lamp(self):
        """The brightest point, in window coordinates."""
        stage = QRectF(self.stage())
        return QPointF(stage.center().x(), stage.top() + stage.height() * LAMP)

    def rim(self):
        return QColor(*(
            round(low + (high - low) * self.amount)
            for low, high in zip(pale(False).getRgb()[:3], pale(True).getRgb()[:3], strict=True)
        ))

    def key(self):
        """Changes whenever the painted light does."""
        return self.amount, self.window.size(), QRectF(self.stage())

    def _pixmap(self, lit):
        """One backdrop, rendered again only when the room changes."""
        stage, scale = QRectF(self.stage()), self.window.devicePixelRatioF()
        key = (self.window.size(), stage, scale)
        if self.cache.get(lit, (None,))[0] != key:
            picture = render_light(lit, self.window.size(), stage, self.lamp(), scale)
            self.cache[lit] = (key, picture)
        return self.cache[lit][1]

    def paint(self, painter, strength=1.0):
        """Light the window from (0, 0); strength 0 is the dark room."""
        opacity = painter.opacity()
        if strength < 1:
            painter.fillRect(self.window.rect(), ROOM)
        if self.amount < 1:
            painter.setOpacity(opacity * strength)
            painter.drawPixmap(0, 0, self._pixmap(False))
        if self.amount > 0:
            painter.setOpacity(opacity * strength * self.amount)
            painter.drawPixmap(0, 0, self._pixmap(True))
        painter.setOpacity(opacity)
