"""Lyra's shared desktop controls and surfaces.

Derived from diino54/Vela, Copyright (c) 2026 Szymon Łaszcz, MIT licensed.
See assets/VELA-LICENSE.txt.
"""

import math

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPoint, QPointF, QPropertyAnimation, QRectF, QSize, Qt,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
    QListView, QPushButton, QScrollArea, QStyle, QStyledItemDelegate, QStyleOptionComboBox,
    QStyleOptionViewItem, QStylePainter,
)

from .appearance import TOKENS
from .icons import line_icon, line_pixmap

GLASS = QColor(12, 8, 18, 124)  # over the lit room
PLOT = QColor(9, 6, 14, 176)  # darker, so the bars stay the brightest thing
WELL = QColor(5, 3, 9, 118)


def with_alpha(color, alpha):
    color = QColor(color)
    color.setAlpha(round(alpha))
    return color


class FrostedPanel(QFrame):
    """A glass pane that takes its color from the window's light behind it."""

    def __init__(self, light, glass=GLASS):
        super().__init__()
        self.light = light
        self.glass = glass

    def fill(self, painter):
        """The glass itself, without its edge."""
        painter.fillRect(self.rect(), self.glass)
        sheen = QLinearGradient(0, 0, 0, 120)
        sheen.setColorAt(0, QColor(255, 255, 255, 13))
        sheen.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(0, 0, self.width(), 120), sheen)

    def paint_beneath(self, painter, child):
        """Paint what lies under a child, so it can be opaque or hide content."""
        painter.save()
        painter.translate(-child.mapTo(self.window(), QPoint()))
        self.light.paint(painter)
        painter.translate(self.mapTo(self.window(), QPoint()))
        self.fill(painter)
        painter.restore()

    def edge(self):
        """A pen that is brighter where the pane faces the lamp."""
        rim, rect = self.light.rim(), QRectF(self.rect())
        lamp = QPointF(self.mapFrom(self.window(), self.light.lamp()))
        near = math.hypot(
            max(rect.left() - lamp.x(), 0, lamp.x() - rect.right()),
            max(rect.top() - lamp.y(), 0, lamp.y() - rect.bottom()),
        )
        far = max(1.0, *(
            math.hypot(lamp.x() - x, lamp.y() - y)
            for x in (rect.left(), rect.right()) for y in (rect.top(), rect.bottom())
        ))
        glow = QRadialGradient(lamp, far)
        start = near / far
        for step, alpha in ((0.0, 140), (0.22, 92), (0.55, 48), (1.0, 26)):
            glow.setColorAt(start + (1 - start) * step, with_alpha(rim, alpha))
        return QPen(glow, 1)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)
        painter.setClipPath(shape)
        self.fill(painter)
        painter.setClipping(False)
        painter.setPen(self.edge())
        painter.drawPath(shape)


class PopupDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        option = QStyleOptionViewItem(option)
        option.state &= ~QStyle.State_HasFocus
        super().paint(painter, option, index)


class ClearFrame(QObject):
    """Keep Qt's square popup frame unpainted; the rounded list is its child."""

    def eventFilter(self, watched, event):
        return event.type() == QEvent.Paint


class NoWheelComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        # Long names are shortened instead of widening the panel.
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        view = QListView(self)
        view.setItemDelegate(PopupDelegate(view))
        view.setFrameShape(QFrame.NoFrame)
        view.setTextElideMode(Qt.ElideRight)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setView(view)
        popup = view.window()
        popup.setObjectName("comboPopup")
        popup.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        popup.setAttribute(Qt.WA_TranslucentBackground)
        popup.installEventFilter(ClearFrame(popup))

    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        text = option.currentText if self.currentIndex() >= 0 else self.placeholderText()
        # Room left by the padding and the arrow.
        option.currentText = self.fontMetrics().elidedText(text, Qt.ElideRight, self.width() - 48)
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)

    def wheelEvent(self, event):
        event.ignore()


class NoWheelSpinBox(QDoubleSpinBox):
    def focusInEvent(self, event):
        container = getattr(self, 'editing_container', None)
        if container is not None:
            container.set_editing(True)
        self.display_suffix = self.suffix()
        self.display_special = self.specialValueText()
        self.setSuffix('')
        self.setSpecialValueText('')
        super().focusInEvent(event)
        self.selectAll()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        container = getattr(self, 'editing_container', None)
        if container is not None:
            container.set_editing(False)
        self.setSuffix(getattr(self, 'display_suffix', self.suffix()))
        self.setSpecialValueText(getattr(self, 'display_special', self.specialValueText()))

    def stepBy(self, steps):
        super().stepBy(steps)
        self.lineEdit().deselect()

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.clearFocus()

    def wheelEvent(self, event):
        event.ignore()


class NumberControl(QFrame):
    """Shared minus/value/plus control for every numeric setting."""

    def __init__(self, field):
        super().__init__()
        self.setObjectName("numberControl")
        self.edit_amount = 0.0
        self.edit_motion = QVariantAnimation(self)
        self.edit_motion.setDuration(240)
        self.edit_motion.setEasingCurve(QEasingCurve.OutCubic)
        self.edit_motion.valueChanged.connect(self.set_edit_amount)
        self.setFixedHeight(38)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(0)
        field.setMinimumWidth(0)
        field.setAlignment(Qt.AlignCenter)
        self.down, self.up = QPushButton(), QPushButton()
        for button, icon, direction, action in (
            (self.down, "minus", "Decrease", field.stepDown),
            (self.up, "plus", "Increase", field.stepUp),
        ):
            button.setObjectName("stepButton")
            button.setIcon(line_icon(icon, 16))
            button.setIconSize(QSize(16, 16))
            button.setFocusPolicy(Qt.NoFocus)
            button.setAutoDefault(False)
            button.setFixedSize(34, 32)
            button.setAccessibleName(f"{direction} {field.accessibleName()}")
            button.setAutoRepeat(True)
            button.clicked.connect(action)
        row.addWidget(self.down)
        row.addWidget(field, 1)
        row.addWidget(self.up)
        field.editing_container = self

    def set_edit_amount(self, value):
        self.edit_amount = float(value)
        self.update()

    def set_editing(self, active):
        self.edit_motion.stop()
        if active:
            self.set_edit_amount(1.0)
        else:
            self.edit_motion.setStartValue(self.edit_amount)
            self.edit_motion.setEndValue(0.0)
            self.edit_motion.start()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        shape = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        enabled = self.isEnabled()
        edge = 0 if not enabled else 70 if self.underMouse() else 34
        painter.setPen(QPen(QColor(255, 255, 255, edge), 1))
        painter.setBrush(WELL if enabled else QColor(255, 255, 255, 12))
        painter.drawRoundedRect(shape, 9, 9)
        if self.edit_amount > 0:
            painter.setOpacity(self.edit_amount)
            painter.setPen(QPen(QColor(TOKENS["FOCUS"]), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(shape, 9, 9)


class Switch(QCheckBox):
    """A setting's name with its switch at the right edge; the whole row toggles.

    It stays a QCheckBox, so state, signals and keyboard use are unchanged.
    """

    TRACK = QSize(34, 20)
    hover_radius = 9

    def __init__(self, text):
        super().__init__(text)
        self.note = ""  # a value shown beside the switch
        self.knob, self.hover = 0.0, False
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(180)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.valueChanged.connect(self.move_knob)
        self.toggled.connect(self.slide)

    def set_note(self, note):
        self.note = note
        self.setAccessibleDescription(note)
        self.update()

    def sizeHint(self):
        text = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(text + 12 + self.TRACK.width() + 2, 30)

    minimumSizeHint = sizeHint

    def hitButton(self, position):
        return self.rect().contains(position)

    def move_knob(self, value):
        self.knob = float(value)
        self.update()

    def slide(self, checked):
        self.motion.stop()
        if not self.isVisible():
            self.move_knob(checked)
            return
        self.motion.setStartValue(self.knob)
        self.motion.setEndValue(float(checked))
        self.motion.start()

    def showEvent(self, event):
        # A state set with blocked signals never moved the knob.
        self.motion.stop()
        self.knob = float(self.isChecked())
        super().showEvent(event)

    def enterEvent(self, event):
        self.hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        enabled, hover = self.isEnabled(), self.hover and self.isEnabled()
        size = self.TRACK
        track = QRectF(
            self.width() - size.width() - 1, (self.height() - size.height()) / 2,
            size.width(), size.height(),
        )
        room = self.rect().adjusted(0, 0, -size.width() - 12, 0)
        painter.setPen(QColor("#ffffff" if hover else TOKENS["BODY" if enabled else "OFF"]))
        painter.drawText(room, Qt.AlignLeft | Qt.AlignVCenter, self.text())
        if self.note:
            font = self.font()
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(QColor(TOKENS["QUIET" if enabled and self.isChecked() else "OFF"]))
            painter.drawText(room, Qt.AlignRight | Qt.AlignVCenter, self.note)
        if not enabled:
            painter.setOpacity(0.45)
        shape = track.adjusted(0.5, 0.5, -0.5, -0.5)
        round_end = shape.height() / 2
        painter.setPen(QPen(QColor(255, 255, 255, 110 if hover else 74), 1))
        painter.setBrush(QColor(5, 3, 9, 96))
        painter.drawRoundedRect(shape, round_end, round_end)
        if self.knob > 0:
            painter.setPen(QPen(with_alpha(TOKENS["ACCENT_EDGE"], 255 * self.knob), 1))
            painter.setBrush(with_alpha(TOKENS["ACCENT"], 255 * self.knob))
            painter.drawRoundedRect(shape, round_end, round_end)
        radius = 6.0 + self.knob
        left = track.left() + 10 + (track.width() - 20) * self.knob
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ffffff") if self.knob > 0.5 or hover else QColor("#d0c9dc"))
        painter.drawEllipse(QPointF(left, track.center().y()), radius, radius)


class TabBar(QFrame):
    """A dark track with one thumb that glides to the chosen button.

    With `power`, the thumb turns violet on the first button: something is on.
    """

    def __init__(self, titles, power=False):
        super().__init__()
        self.power = power
        self.active = None
        self.thumb = QRectF()
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(240)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.valueChanged.connect(self.move_thumb)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(0)
        self.buttons = []
        for title in titles:
            button = QPushButton(title)
            button.setObjectName("tab")
            button.setCheckable(True)
            button.toggled.connect(lambda on, target=button: self.follow(target) if on else None)
            row.addWidget(button, 1)
            self.buttons.append(button)

    def move_thumb(self, value):
        self.thumb = QRectF(value)
        self.update()

    def follow(self, button):
        self.active = button
        target = QRectF(button.geometry())
        self.motion.stop()
        if self.isVisible() and self.thumb.isValid():
            self.motion.setStartValue(self.thumb)
            self.motion.setEndValue(target)
            self.motion.start()
        else:
            self.move_thumb(target)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.layout().activate()
        self.motion.stop()
        if self.active is not None:
            self.move_thumb(self.active.geometry())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 26), 1))
        painter.setBrush(QColor(5, 3, 9, 104))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        if not self.thumb.isValid():
            return
        shape = self.thumb.adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(255, 255, 255, 66), 1))
        painter.setBrush(QColor(255, 255, 255, 44))
        painter.drawRoundedRect(shape, 9, 9)
        if self.power:
            first = self.buttons[0].geometry()
            lit = max(0.0, 1 - abs(self.thumb.x() - first.x()) / max(1, first.width()))
            painter.setPen(QPen(with_alpha(TOKENS["ACCENT_EDGE"], 255 * lit), 1))
            painter.setBrush(with_alpha(TOKENS["ACCENT"], 255 * lit))
            painter.drawRoundedRect(shape, 9, 9)


class ScrollFade(QFrame):
    """Dissolve scrolled content into the glass at an edge that hides more."""

    def __init__(self, parent, pane, top=False):
        super().__init__(parent)
        self.pane = pane
        self.top = top
        self.amount = 0.0
        self.present = False
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(220)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.valueChanged.connect(self.set_amount)
        self.motion.finished.connect(self.finish_transition)
        self.hide()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)

    def set_amount(self, amount):
        self.amount = float(amount)
        self.update()

    def finish_transition(self):
        if not self.present:
            self.hide()

    def settle(self):
        """Jump to the end of a running transition."""
        self.motion.stop()
        self.set_amount(1.0 if self.present else 0.0)
        self.finish_transition()

    def set_present(self, present):
        if self.present == present:
            return
        self.present = present
        self.motion.stop()
        self.show()
        self.motion.setStartValue(self.amount)
        self.motion.setEndValue(1.0 if present else 0.0)
        self.motion.start()

    def paintEvent(self, event):
        scale = self.devicePixelRatioF()
        layer = QPixmap(round(self.width() * scale), round(self.height() * scale))
        layer.setDevicePixelRatio(scale)
        layer.fill(Qt.transparent)
        painter = QPainter(layer)
        self.pane.paint_beneath(painter, self)
        near, far = (0, self.height()) if self.top else (self.height(), 0)
        gradient = QLinearGradient(0, near, 0, far)
        for stop, alpha in ((0, 255), (0.25, 225), (0.6, 90), (1, 0)):
            gradient.setColorAt(stop, QColor(0, 0, 0, alpha))
        painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        painter.fillRect(self.rect(), gradient)
        painter.end()
        painter = QPainter(self)
        painter.setOpacity(self.amount)
        painter.drawPixmap(0, 0, layer)
        side = 14
        icon = line_pixmap("up" if self.top else "down", side, TOKENS["QUIET"])
        painter.drawPixmap((self.width() - side) // 2, 1 if self.top else self.height() - side - 1, icon)


class SettingsScroll(QScrollArea):
    def __init__(self, pane):
        super().__init__()
        self.viewport().setAutoFillBackground(False)
        self.fade = ScrollFade(self.viewport(), pane)
        self.top_fade = ScrollFade(self.viewport(), pane, top=True)
        self.verticalScrollBar().rangeChanged.connect(self.update_fade)
        self.verticalScrollBar().valueChanged.connect(self.update_fade)

    def update_fade(self, *_):
        viewport = self.viewport()
        self.fade.setGeometry(0, max(0, viewport.height() - 48), viewport.width(), 48)
        self.fade.set_present(self.verticalScrollBar().value() < self.verticalScrollBar().maximum())
        self.fade.raise_()
        self.top_fade.setGeometry(0, 0, viewport.width(), 48)
        self.top_fade.set_present(self.verticalScrollBar().value() > self.verticalScrollBar().minimum())
        self.top_fade.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_fade()


class AnimatedStatus(QLabel):
    def __init__(self):
        super().__init__()
        self.fade = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.fade)
        self.fade.setOpacity(1.)
        self.motion = QPropertyAnimation(self.fade, b'opacity', self)
        self.motion.setDuration(220)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)

    def settle(self):
        """Jump to the end of a running transition."""
        self.motion.stop()
        self.fade.setOpacity(1.)

    def setText(self, text):
        if text == self.text():
            return
        super().setText(text)
        self.motion.stop()
        self.motion.setStartValue(.3)
        self.motion.setEndValue(1.)
        self.motion.start()
