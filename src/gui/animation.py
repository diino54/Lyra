"""Small paint-only transitions that leave button geometry and input unchanged."""

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QRectF, QVariantAnimation, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QAbstractSlider, QComboBox, QWidget

from .appearance import TOKENS


class _Highlight(QWidget):
    def __init__(self, button):
        super().__init__(button)
        self.amount = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(button.rect())
        self.show()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, round(self.amount)))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)


class FocusRing(QWidget):
    """The one focus border of buttons, lists and sliders, for keyboard users only.

    Stylesheets cannot tell a click from Tab, so they draw no :focus border on
    these controls. A ring is created for a Tab step and removed by the next
    focus change or by a click. Number fields keep their own border.
    """

    def __init__(self, control):
        super().__init__(control)
        self.control = control
        self.active = True
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setGeometry(control.rect())
        control.installEventFilter(self)
        self.show()

    @classmethod
    def follow(cls, window, moved):
        """Mark where a Tab step ended; returns the step's own result."""
        control = window.focusWidget() if moved else None
        if isinstance(control, (QAbstractButton, QAbstractSlider, QComboBox)) or hasattr(
            control, "focus_ring"
        ):
            if not any(ring.active and ring.control is control for ring in window.findChildren(cls)):
                cls(control)
        return moved

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Resize:
            self.setGeometry(self.control.rect())
        elif kind == QEvent.MouseButtonPress or (
            kind == QEvent.FocusOut
            and event.reason() not in (Qt.ActiveWindowFocusReason, Qt.PopupFocusReason)
        ):
            self.active = False
            self.control.removeEventFilter(self)
            self.hide()
            self.deleteLater()
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(TOKENS["FOCUS"]), 1.5))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)


class ButtonMotion(QObject):
    def __init__(self, button):
        super().__init__(button)
        self.button = button
        self.overlay = _Highlight(button)
        self.animation = QVariantAnimation(self)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self.update_amount)
        button.installEventFilter(self)
        button.toggled.connect(lambda _: self.pulse_toggle())

    def pulse_toggle(self):
        self.animation.stop()
        self.animation.setStartValue(32.)
        self.animation.setEndValue(20. if self.button.underMouse() else 0.)
        self.animation.setDuration(340)
        self.animation.start()

    def update_amount(self, amount):
        self.overlay.amount = float(amount)
        self.overlay.update()

    def transition(self, pressed=False):
        pressed_amount = 28 if self.button.objectName() == 'stepButton' else 0
        target = (pressed_amount if pressed else 20 if self.button.underMouse() else 0) if self.button.isEnabled() else 0
        self.animation.stop()
        self.animation.setStartValue(self.overlay.amount)
        self.animation.setEndValue(float(target))
        self.animation.setDuration(110 if pressed else 200)
        self.animation.start()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Resize:
            self.overlay.setGeometry(self.button.rect())
        elif kind in (QEvent.Enter, QEvent.Leave, QEvent.EnabledChange, QEvent.MouseButtonRelease, QEvent.KeyRelease):
            self.transition()
        elif kind in (QEvent.MouseButtonPress, QEvent.KeyPress):
            self.transition(pressed=True)
        return False


class PageMotion(QObject):
    def __init__(self, parent, layouts):
        super().__init__(parent)
        self.layouts = layouts
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(200)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self.update_spacing)

    def start(self, *_):
        self.animation.stop()
        self.animation.setStartValue(10.)
        self.animation.setEndValue(0.)
        self.animation.start()

    def update_spacing(self, value):
        for layout in self.layouts:
            layout.setContentsMargins(0, round(value), 0, 0)
