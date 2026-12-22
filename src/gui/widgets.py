"""Lyra's equalizer model, painted preview, and gain editors."""

import math

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox, QHBoxLayout, QLabel, QSizePolicy, QSlider, QStyle, QStyleOptionSlider,
    QVBoxLayout, QWidget,
)

from .appearance import TOKENS
from .design import NoWheelSpinBox, NumberControl, with_alpha
from lyra_equalizer.spectrum import COUNT
from lyra_equalizer.store import FREQUENCIES
from lyra_equalizer.tone_controls import apply_tone_curve, split_tone_curve


def gain_field(name, limit):
    field = NoWheelSpinBox()
    field.setRange(-limit, limit)
    field.setDecimals(1)
    field.setSingleStep(0.1)
    field.setSuffix(" dB")
    field.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    field.setAccessibleName(name)
    return field


class ToneSlider(QSlider):
    """Filled from the middle: 0 dB is neutral, and either side is a change."""

    def wheelEvent(self, event):
        event.ignore()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = QRectF(self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, self
        )).center()
        middle = QPointF(self.width() / 2, handle.y())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.45)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawRoundedRect(QRectF(0, middle.y() - 2, self.width(), 4), 2, 2)
        painter.setBrush(QColor(255, 255, 255, 96))
        painter.drawRoundedRect(QRectF(middle.x() - 1, middle.y() - 5, 2, 10), 1, 1)
        painter.setBrush(QColor(TOKENS["ACCENT_EDGE"]))
        painter.drawRect(QRectF(
            min(middle.x(), handle.x()), middle.y() - 2, abs(handle.x() - middle.x()), 4
        ))
        if self.isEnabled() and (self.isSliderDown() or self.underMouse()):
            painter.setBrush(QColor(255, 255, 255, 60 if self.isSliderDown() else 36))
            painter.drawEllipse(handle, 11, 11)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(handle, 8, 8)


def smooth_path(points):
    path = QPainterPath(points[0])
    for left, right in zip(points, points[1:]):
        # Horizontal tangents keep each segment within its endpoints.
        middle = (left.x() + right.x()) / 2
        path.cubicTo(QPointF(middle, left.y()), QPointF(middle, right.y()), right)
    return path


class EqualizerCurve(QWidget):
    """Logarithmic frequency plot with bounded, smoothstep gain interpolation."""

    gain_edited = Signal(int, float)
    glide_started = Signal()
    focus_ring = True  # Tab marks it like the other controls

    def __init__(self, pane, parent=None):
        super().__init__(parent)
        self.pane = pane
        self.backed = True
        self.bands = []
        self.editable = True
        self.active_band = None
        self.dragging = False
        self.grab_offset = 0.0
        self.muted = False
        self.reveal = 1.0
        # What is painted; with animation it follows the real values above.
        self.animated = False
        self.shown = []
        self.dim = 0.0
        self.spectrum = [0.0] * COUNT
        self._layers = {}
        self.setMinimumSize(160, 150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAccessibleName("Equalizer curve")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleDescription(
            "Drag band points or use arrow keys to adjust gain. Home resets the selected band."
        )

    def set_backed(self, backed):
        """Paint the glass below the plot too, so music never repaints the window."""
        self.backed = backed
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, backed)

    def plot_rect(self):
        return QRectF(38, 20, max(1, self.width() - 60), max(1, self.height() - 54))

    def point(self, index):
        area = self.plot_rect()
        frequency = self.bands[index]["frequency"]
        low, high = self.bands[0]["frequency"], self.bands[-1]["frequency"]
        ratio = math.log(frequency / low) / math.log(high / low) if high > low else 0.5
        return QPointF(area.left() + ratio * area.width(), self.gain_y(self.bands[index]["gain"]))

    def gain_y(self, gain):
        area = self.plot_rect()
        return area.center().y() - gain * area.height() / 24

    def gain_at(self, y):
        area = self.plot_rect()
        return (area.center().y() - y) * 24 / area.height()

    def set_bands(self, bands, direct=False):
        """Glide to these gains, or follow a dragged control directly."""
        self.bands = [dict(band) for band in bands]
        self._retarget(direct or self.dragging)
        if self.active_band is not None and self.active_band >= len(self.bands):
            self.active_band = None
        self.update()

    def set_muted(self, muted):
        """Dim the curve while the equalizer is bypassed."""
        self.muted = muted
        self._retarget()

    def _retarget(self, direct=False):
        gains = [band["gain"] for band in self.bands]
        if direct or not self.animated or len(gains) != len(self.shown):
            self.shown = gains
        if not self.animated:
            self.dim = float(self.muted)
        self.glide_started.emit()
        self.update()

    def glide(self, amount):
        """Move the painted gains and dimming closer; False once they arrived."""
        def approach(value, target, close):
            value += (target - value) * amount
            return target if abs(target - value) < close else value

        gains = [band["gain"] for band in self.bands]
        dim = float(self.muted)
        if self.shown == gains and self.dim == dim:
            return False
        self.shown = [
            approach(value, gain, 0.01) for value, gain in zip(self.shown, gains, strict=True)
        ]
        self.dim = approach(self.dim, dim, 0.01)
        return True

    def settle(self):
        """Show the real values without the music."""
        self.shown = [band["gain"] for band in self.bands]
        self.dim = float(self.muted)
        self.spectrum = [0.0] * COUNT
        self.update()

    def set_reveal(self, amount):
        """Paint gains scaled by this amount; the stored values never change."""
        self.reveal = float(amount)
        self.update()

    def set_editable(self, editable):
        self.editable = editable
        # Without editing there is nothing here for the keyboard.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if editable else Qt.FocusPolicy.NoFocus)
        self.dragging = False
        self.active_band = None
        self.unsetCursor()
        self.update()

    def hit_band(self, position):
        candidates = [((self.point(i) - position).manhattanLength(), i) for i in range(len(self.bands))]
        distance, index = min(candidates, default=(float("inf"), None))
        return index if distance <= 16 else None

    def edit_gain(self, index, gain):
        value = round(max(-12.0, min(12.0, gain)), 3)
        if self.bands[index]["gain"] != value:
            self.bands[index]["gain"] = value
            self._retarget(self.dragging)
            self.gain_edited.emit(index, value)

    def mousePressEvent(self, event):
        if self.editable and event.button() == Qt.MouseButton.LeftButton:
            self.active_band = self.hit_band(event.position())
            if self.active_band is None and self.bands and self.plot_rect().contains(event.position()):
                self.active_band = min(
                    range(len(self.bands)),
                    key=lambda index: abs(self.point(index).x() - event.position().x()),
                )
                self.dragging = True
                self.grab_offset = 0.0
                self.edit_gain(self.active_band, self.gain_at(event.position().y()))
            elif self.active_band is not None:
                self.dragging = True
                # A point grabbed off its center must not jump to the pointer.
                self.grab_offset = self.point(self.active_band).y() - event.position().y()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
            self.update()
        else:
            event.ignore()

    def mouseMoveEvent(self, event):
        if not self.editable:
            event.ignore()
            return
        if self.dragging and self.active_band is not None:
            self.edit_gain(
                self.active_band, self.gain_at(event.position().y() + self.grab_offset)
            )
        index = self.hit_band(event.position())
        self.setCursor(Qt.CursorShape.SizeVerCursor if index is not None else Qt.CursorShape.ArrowCursor)
        self.setToolTip("" if index is None else f'{self.bands[index]["frequency"]:g} Hz: {self.bands[index]["gain"]:+.3f} dB')

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = False
        self.update()

    def mouseDoubleClickEvent(self, event):
        if self.editable and event.button() == Qt.MouseButton.LeftButton:
            index = self.hit_band(event.position())
            if index is not None:
                self.active_band = index
                self.edit_gain(index, 0.0)

    def keyPressEvent(self, event):
        if not self.editable or not self.bands:
            event.ignore()
            return
        index = self.active_band if self.active_band is not None else 0
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            index = max(0, min(len(self.bands) - 1, index + (1 if key == Qt.Key.Key_Right else -1)))
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.edit_gain(index, self.bands[index]["gain"] + (0.1 if key == Qt.Key.Key_Up else -0.1))
        elif key == Qt.Key.Key_Home:
            self.edit_gain(index, 0.0)
        else:
            super().keyPressEvent(event)
            return
        self.active_band = index
        self.update()

    def _layer(self, name, key, paint, size=None):
        """A transparent image that is painted again only when its key changes."""
        scale = self.devicePixelRatioF()
        size = size or QSizeF(self.size())
        key = (key, size, scale)
        if name not in self._layers or self._layers[name][0] != key:
            image = QPixmap((size * scale).toSize())
            image.setDevicePixelRatio(scale)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint(painter)
            painter.end()
            self._layers[name] = key, image
        return self._layers[name][1]

    def _backdrop(self, area):
        """The grid, on top of the lit glass unless only the plot is wanted."""
        def paint(painter):
            if self.backed:
                self.pane.paint_beneath(painter, self)
            self._paint_grid(painter, area)

        light = (self.pane.light.key(), self.pane.size()) if self.backed else None
        frequencies = [band["frequency"] for band in self.bands]
        return self._layer("backdrop", (light, frequencies, self.font()), paint)

    def _paint_grid(self, painter, area):
        font = self.font()
        font.setPixelSize(11)
        painter.setFont(font)
        grid_color = QColor(255, 255, 255, 22)
        zero_color = QColor(255, 255, 255, 84)
        label_color = QColor(TOKENS["QUIET"])
        for gain in (-12, -6, 0, 6, 12):
            y = self.gain_y(gain)
            painter.setPen(QPen(zero_color if gain == 0 else grid_color, 1))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.setPen(label_color)
            label = "0" if gain == 0 else f"{gain:+d}".replace("-", "−")
            painter.drawText(QRectF(0, y - 9, 28, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
        label_edge = -1.0
        for index in range(len(self.bands)):
            point = self.point(index)
            painter.setPen(QPen(grid_color, 1))
            painter.drawLine(QPointF(point.x(), area.bottom() + 5), QPointF(point.x(), area.bottom() + 8))
            frequency = self.bands[index]["frequency"]
            label = f"{frequency / 1000:g}k" if frequency >= 1000 else f"{frequency:g}"
            width = painter.fontMetrics().horizontalAdvance(label) + 10
            left = point.x() - width / 2
            if left > label_edge:
                painter.setPen(label_color)
                painter.drawText(QRectF(left, area.bottom() + 11, width, 20), Qt.AlignmentFlag.AlignCenter, label)
                label_edge = left + width + 5

    def _paint_spectrum(self, painter, area):
        """Separate bars below the zero line, so they never blend with the curve."""
        scale = self.devicePixelRatioF()
        step = area.width() / (len(self.spectrum) - 1)
        # Whole device pixels keep every bar equally wide and sharp.
        width = max(2, round(min(step * 0.62, 14) * scale)) / scale
        room = round((area.height() / 2 - 14) * scale) / scale
        bottom = round(area.bottom() * scale) / scale
        radius = min(4.0, width / 2)
        shade = QLinearGradient(0, 0, 0, room)
        shade.setColorAt(0, QColor(238, 148, 253))
        shade.setColorAt(0.4, QColor(146, 86, 228))
        shade.setColorAt(1, QColor(56, 33, 99))
        bar = self._layer(
            "bar", None, lambda target: target.fillRect(QRectF(0, 0, width, room), shade),
            QSizeF(width, room),
        )
        # The rounded top ends on a whole pixel, or a gap would show below it.
        crown = math.ceil(radius * scale) / scale
        cap = QPainterPath(QPointF(0, crown))
        cap.arcTo(0, 0, radius * 2, radius * 2, 180, -90)
        cap.arcTo(width - radius * 2, 0, radius * 2, radius * 2, 90, -90)
        cap.lineTo(width, crown)
        cap.closeSubpath()
        strength = 1 - 0.55 * self.dim
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setOpacity(strength)
        for index, value in enumerate(self.spectrum):
            left = round((area.left() + index * step - width / 2) * scale) / scale
            height = max(2.0, round(value * room * scale) / scale)
            top = bottom - height
            rounding = crown if height > crown else 0.0
            # Each bar uncovers its part of one shared gradient.
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.drawPixmap(
                QRectF(left, top + rounding, width, height - rounding), bar,
                QRectF(0, (room - height + rounding) * scale, width * scale, (height - rounding) * scale),
            )
            if rounding:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.fillPath(cap.translated(left, top), self._shade_at(shade, 1 - height / room))
        painter.setOpacity(1.0)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    @staticmethod
    def _shade_at(shade, position):
        """One color of a gradient; a bar's cap is too low to show a change."""
        stops = shade.stops()
        for (low, first), (high, second) in zip(stops, stops[1:]):
            if position <= high:
                amount = max(0.0, (position - low) / (high - low))
                return QColor(*(
                    round(a + (b - a) * amount)
                    for a, b in zip(first.getRgb()[:3], second.getRgb()[:3], strict=True)
                ))
        return stops[-1][1]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self.plot_rect()
        painter.drawPixmap(0, 0, self._backdrop(area))
        self._paint_spectrum(painter, area)
        points = [
            QPointF(self.point(index).x(), self.gain_y(gain * self.reveal))
            for index, gain in enumerate(self.shown)
        ]
        if not points:
            return
        path = smooth_path(points)
        key = (self.shown, self.reveal, self.dim, self.active_band)
        painter.drawPixmap(0, 0, self._layer(
            "curve", key, lambda target: self._paint_curve(target, area, path, points),
        ))

    def _paint_curve(self, painter, area, path, points):
        color = with_alpha(TOKENS["TEXT"], 255 - 165 * self.dim)
        shade = QLinearGradient(area.topLeft(), area.bottomLeft())
        # Weaker below zero, where it lies over the bars.
        for stop, alpha in ((0, 84), (0.5, 0), (1, 52)):
            shade.setColorAt(stop, with_alpha(TOKENS["ACTIVE"], alpha * (1 - 0.67 * self.dim)))
        fill = QPainterPath(path)
        fill.lineTo(QPointF(points[-1].x(), self.gain_y(0)))
        fill.lineTo(QPointF(points[0].x(), self.gain_y(0)))
        fill.closeSubpath()
        painter.fillPath(fill, shade)
        # The curve is open: a brush would implicitly close and fill it,
        # painting a diagonal wedge over the grid and the intended shading.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # A dark casing keeps the line apart from the bars when it dips into them.
        painter.setPen(QPen(QColor(8, 6, 13, round(120 * (1 - 0.7 * self.dim))), 6))
        painter.drawPath(path)
        painter.setPen(QPen(color, 2.4))
        painter.drawPath(path)
        for index, point in enumerate(points):
            active = index == self.active_band
            painter.setPen(QPen(color, 2))
            painter.setBrush(color if active else QColor("#140f1d"))
            painter.drawEllipse(point, 6 if active else 4, 6 if active else 4)


class ToneControls(QWidget):
    controls_edited = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fields = []
        self.sliders = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for index, (title, hint) in enumerate((("Bass", "Depth and low-end punch"), ("Vocals", "Voices and dialogue"), ("Treble", "Detail and brightness"))):
            if index:
                layout.addSpacing(22)
            heading = QHBoxLayout()
            name = QLabel(title)
            name.setObjectName("toneName")
            heading.addWidget(name)
            heading.addStretch()
            description = QLabel(hint)
            description.setObjectName("toneHint")
            heading.addWidget(description)
            layout.addLayout(heading)
            layout.addSpacing(6)
            field = gain_field(title, 12)
            layout.addWidget(NumberControl(field))
            layout.addSpacing(6)
            slider = ToneSlider(Qt.Orientation.Horizontal)
            slider.setRange(-120, 120)
            slider.setAccessibleName(title)
            slider.setToolTip("Adjust from −12 to +12 dB. 0 dB is neutral.")
            layout.addWidget(slider)
            self.fields.append(field)
            self.sliders.append(slider)
            field.valueChanged.connect(lambda value, i=index: self.edit(i, value))
            slider.valueChanged.connect(lambda value, i=index: self.edit(i, value / 10))

    def dragging(self):
        return any(slider.isSliderDown() for slider in self.sliders)

    def sync(self, values):
        for field, slider, value in zip(self.fields, self.sliders, values, strict=True):
            with QSignalBlocker(field), QSignalBlocker(slider):
                if field.value() != value:
                    field.setValue(value)
                slider.setValue(round(value * 10))

    def edit(self, index, value):
        values = [field.value() for field in self.fields]
        values[index] = value
        self.sync(values)
        self.controls_edited.emit(values)


class EqualizerView(QWidget):
    """Owns exact band values; display rounding never changes stored gains."""

    band_changed = Signal()

    def __init__(self, pane, parent=None):
        super().__init__(parent)
        self._bands = []
        self._residual = []
        self.simple = True
        self.disabled = False
        self.curve = EqualizerCurve(pane, self)
        self.tone_controls = ToneControls(self)
        self.tone_controls.hide()
        self.tone_controls.controls_edited.connect(self.edit_tone)
        self.curve.gain_edited.connect(self.edit_band)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.curve)

    def get_bands(self):
        return [dict(band) for band in self._bands]

    def set_bands(self, bands, disabled=False):
        self._bands = [dict(band) for band in bands]
        self.disabled = disabled
        values, self._residual = split_tone_curve(self._bands)
        self.tone_controls.sync(values)
        self.tone_controls.setEnabled(not disabled)
        self.curve.set_bands(self._bands)
        self.curve.set_editable(not (self.simple or disabled))

    def set_simple_mode(self, simple):
        self.simple = simple
        self.tone_controls.setVisible(simple)
        self.curve.set_editable(not (simple or self.disabled))

    def edit_band(self, index, gain):
        if self.disabled or not 0 <= index < len(self._bands):
            return
        self._bands[index]["gain"] = max(-12.0, min(12.0, float(gain)))
        self.curve.set_bands(self._bands)
        self.band_changed.emit()

    def edit_tone(self, values):
        if self.disabled or not self._bands:
            return
        self._bands = apply_tone_curve(self._bands, values, self._residual)
        self.curve.set_bands(self._bands, direct=self.tone_controls.dragging())
        self.band_changed.emit()


class BandControls(QWidget):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.fields = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for index, frequency in enumerate(FREQUENCIES):
            row = QHBoxLayout()
            row.setSpacing(8)
            name = QLabel(f"{frequency:g} Hz")
            name.setFixedWidth(64)
            row.addWidget(name)
            field = gain_field(f"{frequency:g} Hz gain", 12)
            field.valueChanged.connect(lambda value, i=index: view.edit_band(i, value))
            row.addWidget(NumberControl(field), 1)
            layout.addLayout(row)
            self.fields.append(field)

    def sync(self):
        for field, band in zip(self.fields, self.view.get_bands()):
            with QSignalBlocker(field):
                displayed = round(band["gain"], field.decimals())
                if field.value() != displayed:
                    field.setValue(band["gain"])
        self.setEnabled(not self.view.disabled)
