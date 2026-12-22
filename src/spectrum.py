"""Levels of the music leaving Lyra, for the moving spectrum below the curve.

A separate recorder process reads a copy of the filter's output. The sound never
passes through it, so it adds no latency, and its links are passive, so the
output can still sleep when nothing plays.
"""

import array
import cmath
import math
import os
import select
import subprocess
import threading
import time

from lyra_equalizer.audio import PLAYBACK, _die_with_parent
from lyra_equalizer.filters import RATE

try:
    from math import sumprod
except ImportError:  # Python < 3.12
    from operator import mul

    def sumprod(first, second):
        return sum(map(mul, first, second))

NODE = "lyra_spectrum"
LOW, HIGH, COUNT = 50.0, 20000.0, 48
HOP = 1600  # 30 updates a second
LONGEST, SHORTEST = 3072, 512
RETRY = 1.0
FLOOR = -120.0


def frequency(index):
    """Center of a level; they are spaced like the curve's logarithmic axis."""
    return LOW * (HIGH / LOW) ** (index / (COUNT - 1))


def _probe(center):
    """Cosine and sine windows measuring the level around one frequency.

    High levels span more hertz than their window resolves. Sweeping the probe
    across that span makes it respond to everything between its neighbors.
    """
    span = center * ((HIGH / LOW) ** (1 / (COUNT - 1)) - 1)
    size = round(max(SHORTEST, min(LONGEST, 6 * RATE / center)))
    # The window fades the ends out, so half of the sweep falls to the neighbors.
    sweep = 2 * max(0.0, span - RATE / size)
    middle = (size - 1) / 2
    wave = []
    for index in range(size):
        offset = (index - middle) / RATE
        window = 0.5 + 0.5 * math.cos(2 * math.pi * (index - middle) / size)
        phase = 2 * math.pi * offset * (center + sweep * offset * RATE / size / 2)
        wave.append(cmath.rect(window, phase))
    # A full-scale sine at the center reads 1.0.
    turn = 2j * math.pi * center / RATE
    scale = 2 / abs(sum(
        value * cmath.exp(-turn * (index - middle)) for index, value in enumerate(wave)
    ))
    return [value.real * scale for value in wave], [value.imag * scale for value in wave]


class Analyzer:
    def __init__(self):
        self._probes = [_probe(frequency(index)) for index in range(COUNT)]

    def levels(self, samples):
        """Decibels relative to full scale from the newest LONGEST samples."""
        result = []
        for cosine, sine in self._probes:
            recent = samples[-len(cosine):]
            level = math.hypot(sumprod(cosine, recent), sumprod(sine, recent))
            result.append(20 * math.log10(level) if level > 1e-6 else FLOOR)
        return result


class SpectrumMonitor:
    """Runs only between start() and stop(); read `levels` at any time."""

    def __init__(self):
        self.levels = None
        self._stop = None
        self._analyzer = None

    def start(self):
        if self._stop is None:
            self._stop = threading.Event()
            threading.Thread(
                target=self._work, args=(self._stop,), daemon=True, name="lyra-spectrum"
            ).start()

    def stop(self):
        if self._stop is not None:
            self._stop.set()
            self._stop = None
        self.levels = None

    def _work(self, stop):
        # The spectrum is decoration: without the recorder there is just none.
        if self._analyzer is None:
            self._analyzer = Analyzer()
        # The recorder ends together with PipeWire, for example when it restarts.
        while not stop.is_set() and self._record(stop):
            self._publish(stop, None)
            stop.wait(RETRY)
        self._publish(stop, None)

    def _record(self, stop):
        """Follow one recorder until it ends; False if it cannot be started."""
        try:
            recorder = subprocess.Popen(
                ["pw-record", "-P",
                 # Not an ordinary recording stream: desktops would show their
                 # microphone indicator, and it could be connected to one.
                 f"{{ node.name={NODE} node.autoconnect=false node.passive=true "
                 "media.class=Stream/Input/Audio/Internal }",
                 "--rate", str(RATE), "--channels", "1", "--channel-map", "MONO",
                 "--format", "f32", "--raw", "-"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, preexec_fn=_die_with_parent,
            )
        except OSError:
            return False
        try:
            self._read(recorder, stop)
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            recorder.kill()
            recorder.wait()
            recorder.stdout.close()
        return True

    def _connect(self):
        """Link every channel of the filter; returns how many there are."""
        def run(*arguments):
            return subprocess.run(
                ["pw-link", *arguments], capture_output=True, text=True, timeout=5, check=False
            ).stdout

        ports = [line for line in run("-o").splitlines() if line.startswith(PLAYBACK + ":")]
        for port in ports:
            run("-P", port, f"{NODE}:input_MONO")
        return len(ports)

    def _read(self, recorder, stop):
        source = recorder.stdout.fileno()
        samples = [0.0] * LONGEST
        pending = b""
        scale = 0.5
        due = 0.0
        while not stop.is_set():
            if not select.select([source], [], [], 0.0 if len(pending) >= HOP * 4 else 0.5)[0]:
                if len(pending) < HOP * 4:
                    # Nothing plays, or the filter was replaced: link it again.
                    if not stop.is_set():
                        self._publish(stop, None)
                        scale = 1 / max(1, self._connect())
                        stop.wait(0.5)
                    continue
            else:
                data = os.read(source, 1 << 16)
                if not data:
                    return
                # Never fall behind the sound by more than half a second.
                pending += data
                if len(pending) > HOP * 4 * 15:
                    # Whole blocks only, so samples stay aligned.
                    pending = pending[(len(pending) // (HOP * 4) - 14) * HOP * 4:]
            if len(pending) < HOP * 4:
                continue
            block = array.array("f")
            block.frombytes(pending[:HOP * 4])
            pending = pending[HOP * 4:]
            samples = samples[HOP:] + [value * scale for value in block]
            self._publish(stop, self._analyzer.levels(samples))
            # Large audio buffers arrive in bursts; spread them out evenly.
            now = time.monotonic()
            due = max(due + HOP / RATE * 0.97, now)
            stop.wait(min(due - now, HOP / RATE))

    def _publish(self, stop, levels):
        if not stop.is_set():
            self.levels = levels
