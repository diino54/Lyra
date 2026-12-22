"""The lamp comes on, the panels rise into its light, then the curve grows.

Adapted from diino54/Vela, MIT licensed. See assets/VELA-LICENSE.txt.

A temporary cover paints cached panel images over the live interface, so no
control is moved or restyled. Input reaches the real controls below; a click or
scroll also ends the entrance at once.
"""

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QStyle, QWidget

from .design import AnimatedStatus, ScrollFade

DURATION = 420  # each panel
STAGGER = 70
OFFSET = 16  # upward travel
CURVE_DURATION = 520
INPUT = (QEvent.MouseButtonPress, QEvent.Wheel, QEvent.TouchBegin)


def snapshot(widget):
    """Capture a widget on transparency, without Qt's default background."""
    previous = widget.testAttribute(Qt.WA_NoSystemBackground)
    widget.setAttribute(Qt.WA_NoSystemBackground, True)
    try:
        return widget.grab()
    finally:
        widget.setAttribute(Qt.WA_NoSystemBackground, previous)


class Entrance(QWidget):
    """Create while the window is being shown, so its first frame is covered."""

    def __init__(self, window, panels, curve):
        super().__init__(window)
        self.panels = panels
        self.curve = curve
        self.images = []
        self.easing = QEasingCurve(QEasingCurve.OutCubic)
        self.elapsed = 0.0
        self.done = False
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        total = DURATION + STAGGER * (len(panels) - 1)
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(total)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(float(total))
        self.motion.valueChanged.connect(self.advance)
        self.motion.finished.connect(self.uncover)
        self.growth = QVariantAnimation(self)
        self.growth.setDuration(CURVE_DURATION)
        self.growth.setStartValue(0.0)
        self.growth.setEndValue(1.0)
        self.growth.setEasingCurve(QEasingCurve.OutCubic)
        self.growth.valueChanged.connect(curve.set_reveal)
        self.growth.finished.connect(self.finish)
        # Capture after layout has settled, never inside a paint or resize event.
        self.capture_timer = QTimer(self)
        self.capture_timer.setSingleShot(True)
        self.capture_timer.timeout.connect(self.capture)
        curve.set_reveal(0.0)
        self.setGeometry(window.rect())
        self.raise_()
        self.show()
        window.installEventFilter(self)
        QApplication.instance().installEventFilter(self)

    @staticmethod
    def wanted(window):
        """False when the desktop asks for no animations."""
        return window.style().styleHint(QStyle.SH_Widget_Animation_Duration, None, window) > 0

    def refresh(self, *_):
        """Show a status that changed after the panels were captured."""
        if self.images:
            self.capture_timer.start(0)

    def capture(self):
        if self.done or self.isHidden():
            return
        window = self.parentWidget()
        for fade in window.findChildren(ScrollFade):
            fade.settle()
        for status in window.findChildren(AnimatedStatus):
            status.settle()
        # The light rises separately, so the images hold only what is on the glass.
        self.curve.set_backed(False)
        try:
            self.images = [
                (panel.mapTo(window, QPoint()), snapshot(panel)) for panel in self.panels
            ]
        finally:
            self.curve.set_backed(True)
        if self.motion.state() != QVariantAnimation.Running:
            self.motion.start()
        self.update()

    def advance(self, value):
        self.elapsed = float(value)
        self.update()

    def uncover(self):
        self.hide()
        self.images = []
        self.growth.start()

    def finish(self):
        if self.done:
            return
        self.done = True
        QApplication.instance().removeEventFilter(self)
        self.parentWidget().removeEventFilter(self)
        self.capture_timer.stop()
        self.motion.stop()
        self.growth.stop()
        self.images = []
        self.curve.set_reveal(1.0)
        self.hide()
        self.deleteLater()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in INPUT:
            self.finish()
        elif watched is self.parentWidget():
            if kind == QEvent.Resize:
                self.setGeometry(watched.rect())
                self.capture_timer.start(0)
            elif kind in (QEvent.Hide, QEvent.Close):
                self.finish()
        return False

    def paintEvent(self, event):
        # Start only once the cover is on screen: a slow first show would
        # otherwise consume the entrance before anything is visible.
        if not self.images and not self.capture_timer.isActive():
            self.capture_timer.start(0)
        painter = QPainter(self)
        lamp = min(1.0, self.elapsed / self.motion.duration())
        self.parentWidget().light.paint(painter, self.easing.valueForProgress(lamp))
        for index, (origin, image) in enumerate(self.images):
            progress = (self.elapsed - index * STAGGER) / DURATION
            amount = self.easing.valueForProgress(min(1.0, max(0.0, progress)))
            painter.setOpacity(amount)
            painter.drawPixmap(QPointF(origin) + QPointF(0, OFFSET * (1 - amount)), image)
