"""Fit zero-latency biquad filters to the equalizer curve.

Neighbouring filters overlap, so their gains are solved together: the combined
response passes through the gain the user set at every band.
"""

import cmath
import math
import statistics
from functools import lru_cache

from lyra_equalizer.store import FREQUENCIES, valid_gains

# The filter node is pinned to this rate, so the fit holds on every device.
RATE = 48000
# PipeWire silently lowers any filter gain above this.
STAGE_LIMIT = 20.0


def _filters():
    """(PipeWire label, frequency, Q) for each band."""
    # Shelf corners and Q are tuned to keep overshoot past the outer bands low.
    filters = [("bq_lowshelf", 78.0, 0.9)]
    for low, frequency, high in zip(FREQUENCIES, FREQUENCIES[1:], FREQUENCIES[2:]):
        ratio = math.sqrt(high / low)
        filters.append(("bq_peaking", float(frequency), round(0.6 * math.sqrt(ratio) / (ratio - 1), 3)))
    filters.append(("bq_highshelf", 14142.0, 0.7))
    return filters


BANDS = _filters()
# Boosts beyond the limit continue in a second filter, which otherwise idles.
FILTERS = BANDS * 2


def _stages(gains):
    """Split one gain per band over both filters of that band."""
    first = [min(gain, STAGE_LIMIT) for gain in gains]
    return [*first, *(round(gain - low, 3) for gain, low in zip(gains, first, strict=True))]


def coefficients(label, frequency, q, gain):
    """Normalized (b0, b1, b2, a1, a2) of an Audio EQ Cookbook biquad."""
    amplitude = 10 ** (gain / 40)
    omega = 2 * math.pi * frequency / RATE
    alpha, cosine = math.sin(omega) / (2 * q), math.cos(omega)
    if label == "bq_peaking":
        b = (1 + alpha * amplitude, -2 * cosine, 1 - alpha * amplitude)
        a = (1 + alpha / amplitude, -2 * cosine, 1 - alpha / amplitude)
    else:
        sign = 1 if label == "bq_lowshelf" else -1
        slope = 2 * math.sqrt(amplitude) * alpha
        plus, minus = amplitude + 1, amplitude - 1
        b = (amplitude * (plus - sign * minus * cosine + slope),
             2 * sign * amplitude * (minus - sign * plus * cosine),
             amplitude * (plus - sign * minus * cosine - slope))
        a = (plus + sign * minus * cosine + slope,
             -2 * sign * (minus + sign * plus * cosine),
             plus + sign * minus * cosine - slope)
    return tuple(value / a[0] for value in (*b, a[1], a[2]))


def filter_db(label, frequency, q, gain, at):
    """Response of one filter in dB."""
    b0, b1, b2, a1, a2 = coefficients(label, frequency, q, gain)
    z = cmath.exp(-2j * math.pi * at / RATE)
    return 20 * math.log10(abs((b0 + b1 * z + b2 * z * z) / (1 + a1 * z + a2 * z * z)))


def response(filter_gains, at):
    return sum(
        filter_db(*definition, gain, at)
        for definition, gain in zip(FILTERS, filter_gains, strict=True) if gain
    )


def peak_gain_db(filter_gains, samples=4096):
    """The most the filters can raise any sample of any signal.

    Phase shifts can push peaks above the frequency response, so this sums the
    absolute impulse response: the exact worst case.
    """
    signal = [1.0] + [0.0] * (samples - 1)
    for definition, gain in zip(FILTERS, filter_gains, strict=True):
        if not gain:
            continue
        b0, b1, b2, a1, a2 = coefficients(*definition, gain)
        first = second = 0.0
        output = []
        for value in signal:
            result = b0 * value + first
            first = b1 * value - a1 * result + second
            second = b2 * value - a2 * result
            output.append(result)
        signal = output
    return 20 * math.log10(sum(map(abs, signal)))


def _inverse(matrix):
    size = len(matrix)
    rows = [list(row) + [float(i == j) for j in range(size)] for i, row in enumerate(matrix)]
    for i in range(size):
        pivot = max(range(i, size), key=lambda row: abs(rows[row][i]))
        rows[i], rows[pivot] = rows[pivot], rows[i]
        divisor = rows[i][i]
        rows[i] = [value / divisor for value in rows[i]]
        for row in range(size):
            if row != i:
                factor = rows[row][i]
                rows[row] = [v - factor * p for v, p in zip(rows[row], rows[i], strict=True)]
    return [row[size:] for row in rows]


# How much each filter must change to move one band by 1 dB.
CORRECTION = _inverse([
    [filter_db(*definition, 1.0, at) for definition in BANDS] for at in FREQUENCIES
])


@lru_cache(maxsize=64)
def _fit(gains):
    # A shared level keeps plateaus flat; the filters only shape differences.
    level = statistics.median(gains)
    target = [gain - level for gain in gains]
    best, best_error = [0.0] * len(gains), math.inf
    current = best
    # Ordinary curves need a few rounds; only the most jagged ones need them all.
    for _ in range(40):
        errors = [
            wanted - response(_stages(current), at)
            for wanted, at in zip(target, FREQUENCIES, strict=True)
        ]
        worst = max(map(abs, errors))
        if worst < best_error:
            best, best_error = current, worst
        if worst < 0.01:
            break
        current = [
            max(-120.0, min(2 * STAGE_LIMIT, gain + sum(
                c * e for c, e in zip(row, errors, strict=True)
            )))
            for gain, row in zip(current, CORRECTION, strict=True)
        ]
    best = tuple(_stages([round(gain, 3) for gain in best]))
    return best, level, level + peak_gain_db(best)


def fit(gains):
    """Return (filter gains, shared level, highest possible peak gain), all in dB."""
    return _fit(tuple(valid_gains(gains)))
