"""Motion of the plot: the music's spectrum and gliding gains."""

import math

from PySide6.QtCore import QElapsedTimer, QObject, Qt, QTimer

from lyra_equalizer.spectrum import COUNT, frequency

FRAME = 28
GLIDE_FRAME = 16  # while the curve itself moves
IDLE = 120  # between looks for new sound while nothing moves
GLIDE = 0.07  # time constants in seconds
RISE = 0.025
FALL = 0.16
QUIET, LOUD = -54.0, 0.0
TILT = 3.0  # dB per octave: music gets weaker toward the treble
TILTS = [TILT * math.log2(frequency(index) / frequency(0)) for index in range(COUNT)]


def heights(levels):
    """Decibels to 0..1."""
    return [
        max(0.0, min(1.0, (level + tilt - QUIET) / (LOUD - QUIET)))
        for level, tilt in zip(levels, TILTS, strict=True)
    ]


class Liveness(QObject):
    """Eases everything toward its target and repaints only while it moves."""

    def __init__(self, curve, read_levels, start, stop):
        super().__init__(curve)
        self.curve = curve
        self.read_levels, self._start, self._stop = read_levels, start, stop
        self.running = False
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)

    def set_running(self, running):
        if running == self.running:
            return
        self.running = running
        self.curve.animated = running
        if running:
            self._start()
            self.clock.start()
            self.timer.start(FRAME)
        else:
            self.timer.stop()
            self._stop()
            self.curve.settle()

    def wake(self):
        """Something is about to move."""
        if self.running and self.timer.interval() != GLIDE_FRAME:
            self.clock.restart()
            self.timer.setInterval(GLIDE_FRAME)

    def tick(self):
        elapsed = min(0.1, self.clock.restart() / 1000)
        levels = self.read_levels()
        target = heights(levels) if levels else [0.0] * COUNT
        interval = self.advance(target, elapsed)
        # Setting an unchanged interval would still restart the timer.
        if interval != self.timer.interval():
            self.timer.setInterval(interval)

    def advance(self, target, elapsed):
        """Take one step; returns the time until the next one."""
        curve = self.curve
        rise, fall = (1 - math.exp(-elapsed / time) for time in (RISE, FALL))
        spectrum = []
        moving = False
        for old, new in zip(curve.spectrum, target, strict=True):
            value = old + (new - old) * (rise if new > old else fall)
            if abs(value - new) < 0.002:
                value = new
            moving = moving or value != old
            spectrum.append(value)
        curve.spectrum = spectrum
        gliding = curve.glide(1 - math.exp(-elapsed / GLIDE))
        if moving or gliding:
            curve.update()
        return GLIDE_FRAME if gliding else FRAME if moving else IDLE
