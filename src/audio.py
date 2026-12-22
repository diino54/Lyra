"""One unprivileged PipeWire filter, updated without clicks or rebuilding.

It is a WirePlumber "smart filter": it sits between applications and whichever
output is the system default. That output keeps its own volume, applications are
never moved, and if Lyra stops for any reason they simply play directly.
"""

import ctypes
import json
import math
import os
import queue
import re
import shlex
import signal
import subprocess
import tempfile
import threading
import time

from PySide6.QtCore import QObject, Signal

from lyra_equalizer.branding import APP_NAME
from lyra_equalizer.filters import BANDS, FILTERS, RATE, fit

SINK = "Lyra_Filter"
PLAYBACK = SINK + ".output"
LEGACY_SINK = "Lyra_Equalizer"
FADE = 0.03
SETTLE = 0.08
# The limiter takes over this much of the worst case from the preamp, which real
# music rarely reaches; otherwise a large boost makes everything needlessly quiet.
LIMITER_DB = 8.0
# Limiter timing as powers of two, in samples: look-ahead (its only latency), how
# long a peak is held (longer than half a bass period) and the release.
ATTACK, HOLD, RELEASE = 6, 11, 12
# PipeWire never starts a graph as large as six channels with every filter. Beyond
# this many, the second filters are left out, so only very jagged curves lose accuracy.
FULL_CHANNELS = 4
# Level of the harmonics Punch adds to loud bass.
HARMONICS = 1.5
# PulseAudio channel names, as reported by pactl, to PipeWire positions.
POSITIONS = {
    "mono": "MONO", "front-left": "FL", "front-right": "FR", "front-center": "FC",
    "lfe": "LFE", "rear-left": "RL", "rear-right": "RR", "rear-center": "RC",
    "side-left": "SL", "side-right": "SR",
}
_libc = ctypes.CDLL(None)


def command(*arguments):
    try:
        result = subprocess.run(
            arguments, capture_output=True, text=True, timeout=8, check=False
        )
    except FileNotFoundError as error:
        raise RuntimeError(f"Required audio tool is missing: {arguments[0]}") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"Audio command timed out: {arguments[0]}") from error
    if result.returncode:
        raise RuntimeError(f"{shlex.join(arguments)}: {result.stderr.strip() or 'command failed'}")
    if arguments[0] == "pw-cli" and "Error:" in result.stderr:
        # pw-cli reports failures without a failing exit status.
        raise RuntimeError(f"pw-cli: {result.stderr.strip()}")
    return result.stdout.strip()


def physical_outputs(sinks):
    return [
        sink
        for sink in sinks
        if not sink.get("name", "").startswith("Lyra_")
        and sink.get("properties", {}).get("device.class") != "filter"
    ]


def channel_positions(sink):
    names = sink.get("channel_map", "").split(",")
    positions = [POSITIONS.get(name.strip()) for name in names]
    return positions if all(positions) and len(positions) <= 8 else ["FL", "FR"]


def preamp_db(gains, auto_preamp=True):
    """Attenuation that leaves the limiter at most LIMITER_DB of work."""
    return 0.0 - max(0.0, round(fit(gains)[2] - LIMITER_DB, 2)) if auto_preamp else 0.0


def filter_controls(gains, enabled=True, auto_preamp=True, punch=False):
    """Filter gains in dB, then the linear level and the amount of Punch.

    Bypass keeps the preamp, so switching compares the sound, not the loudness.
    """
    preamp = preamp_db(gains, auto_preamp)
    filter_gains, level, _ = fit(gains)
    if not enabled:
        filter_gains, level = [0.0] * len(FILTERS), 0.0
    return [
        *filter_gains, round(10 ** ((level + preamp) / 20), 6), float(enabled and punch),
    ]


def punch_gains(amount):
    """Mixer gains: the plain signal, or the one without rumble plus its extras."""
    return {
        "Gain 1": 1.0 - amount, "Gain 2": amount,
        "Gain 3": amount, "Gain 4": amount * HARMONICS,
    }


def chain_filters(controls, channels):
    """The filters each channel has, with their gains."""
    count = len(FILTERS) if channels <= FULL_CHANNELS else len(BANDS)
    return list(zip(FILTERS, controls[:-2], strict=True))[:count]


def chain_params(chain, controls, channels):
    if len(controls) != len(FILTERS) + 2 or not all(map(math.isfinite, controls)):
        raise ValueError("Equalizer controls are invalid")
    params = {}
    for channel in range(channels):
        prefix = f"{chain}{channel}"
        params[f"{prefix}_level:Gain 1"] = controls[-2]
        for port, gain in punch_gains(controls[-1]).items():
            params[f"{prefix}_punch:{port}"] = gain
        for index, (_, gain) in enumerate(chain_filters(controls, channels), 1):
            params[f"{prefix}_{index}:Gain"] = gain
    return params


def switch_params(chain):
    return {f"{name}_switch:Add": float(name == chain) for name in "ab"}


def format_params(params):
    values = " ".join(f"{json.dumps(name)} {value:.6f}" for name, value in params.items())
    return "{ params = [ " + values + " ] }"


class Graph:
    """Nodes and links of a PipeWire filter graph built from its own plugins."""

    def __init__(self):
        self.nodes = []
        self.links = []

    def add(self, name, label, inputs=(), **control):
        """Add a node; inputs are (port, source node) pairs. Returns its name."""
        self.nodes.append(
            {"type": "builtin", "name": name, "label": label, "control": control}
        )
        for port, source in inputs:
            self.links.append({"output": f"{source}:Out", "input": f"{name}:{port}"})
        return name

    def delay(self, name, source, samples):
        self.nodes.append({
            "type": "builtin", "name": name, "label": "delay",
            "config": {"max-delay": 0.1}, "control": {"Delay (s)": samples / RATE},
        })
        self.links.append({"output": f"{source}:Out", "input": f"{name}:In"})
        return name

    def window(self, name, source, power, average=False):
        """Maximum or mean of the last 2 ** power samples, by repeated doubling."""
        gains = {"Gain 1": 0.5, "Gain 2": 0.5} if average else {}
        for step in range(power):
            late = self.delay(f"{name}_delay{step}", source, 2 ** step)
            source = self.add(
                f"{name}{step}", "mixer" if average else "max",
                [("In 1", source), ("In 2", late)], **gains,
            )
        return source


def _add_punch(graph, prefix, source, amount):
    """Emphasize the moment bass hits, not bass that merely keeps playing.

    A bass envelope that rises above its own recent average lifts the low band
    by up to 8 dB. Clipping a copy of the low band adds harmonics that the ear
    hears as deeper bass, and removing inaudible rumble frees headroom for it.
    """
    def add(name, label, inputs, **control):
        return graph.add(f"{prefix}_{name}", label, inputs, **control)

    tight = add("tight", "bq_highpass", [("In", source)], Freq=30.0, Q=0.7)
    low = add("low", "bq_lowpass", [("In", tight)], Freq=110.0, Q=0.7)
    level = add("size", "abs", [("In", low)])
    fast = add("fast", "bq_lowpass", [("In", level)], Freq=30.0, Q=0.5)
    slow = add("slow", "bq_lowpass", [("In", level)], Freq=2.0, Q=0.5)
    # The offset keeps very quiet bass from counting as a hit.
    average = add("average", "linear", [("In", slow)], Mult=1.0, Add=0.01)
    ratio = add("ratio", "mult", [
        ("In 1", fast), ("In 2", add("inverse", "recip", [("In", average)])),
    ])
    rise = add("rise", "linear", [("In", ratio)], Mult=1.0, Add=-1.2)
    lift = add("lift", "clamp", [("In", rise)], Min=0.0, Max=1.6)
    hit = add("hit", "mult", [("In 1", low), ("In 2", lift)])
    driven = add("driven", "linear", [("In", low)], Mult=2.0, Add=0.0)
    clipped = add("clipped", "clamp", [("In", driven)], Min=-0.5, Max=0.5)
    above = add("above", "bq_highpass", [("In", clipped)], Freq=130.0, Q=0.7)
    harmonics = add("harmonics", "bq_lowpass", [("In", above)], Freq=400.0, Q=0.7)
    return add("punch", "mixer", [
        ("In 1", source), ("In 2", tight), ("In 3", hit), ("In 4", harmonics),
    ], **punch_gains(amount))


def _add_chain(graph, chain, channel, channels, controls):
    """One complete equalizer ending in a gate that fades it in or out."""
    prefix = f"{chain}{channel}"
    last = graph.add(
        f"{prefix}_level", "mixer", [("In 1", f"input{channel}")], **{"Gain 1": controls[-2]}
    )
    for index, ((label, frequency, q), gain) in enumerate(
        chain_filters(controls, channels), 1
    ):
        last = graph.add(
            f"{prefix}_{index}", label, [("In", last)], Freq=frequency, Q=q, Gain=gain
        )
    last = _add_punch(graph, prefix, last, controls[-1])
    # PipeWire clamps a gate level set directly to zero; a linear node can drive it.
    graph.links.append({"output": f"{chain}_switch:Notify", "input": f"{prefix}_gate:Level"})
    return graph.add(f"{prefix}_gate", "noisegate", [("In", last)], **{
        "Open Threshold": 0.6, "Close Threshold": 0.4,
        "Attack (s)": FADE, "Hold (s)": 0.0, "Release (s)": FADE,
    })


def _add_limiter(graph, sources):
    """Look-ahead limiter: untouched below full scale and never above it.

    Every gain in the averaged look-ahead window already allows for the peak it
    is applied to, so their mean does too. All channels share one gain, which
    keeps the stereo image still.
    """
    one = graph.add("one", "linear", [("In", sources[0])], Mult=0.0, Add=1.0)
    levels = [
        graph.add(f"abs{channel}", "abs", [("In", source)])
        for channel, source in enumerate(sources)
    ]
    loudest = graph.add(
        "loudest", "max", [(f"In {port}", name) for port, name in enumerate(levels, 1)]
    )
    peak = graph.add("peak", "max", [("In 1", loudest), ("In 2", one)])
    held = graph.window("hold", peak, HOLD)
    falling = graph.window("release", held, RELEASE, average=True)
    envelope = graph.add("envelope", "max", [("In 1", held), ("In 2", falling)])
    gain = graph.window(
        "attack", graph.add("gain", "recip", [("In", envelope)]), ATTACK, average=True
    )
    return [
        graph.add(f"output{channel}", "mult", [
            ("In 1", graph.delay(f"ahead{channel}", source, 2 ** ATTACK - 1)), ("In 2", gain),
        ])
        for channel, source in enumerate(sources)
    ]


def filter_config(positions, controls):
    """A PipeWire client configuration hosting the equalizer (JSON is valid SPA).

    Two identical chains run side by side. Changes go to the silent one, which
    is then crossfaded in, so no change can click.
    """
    graph = Graph()
    for chain in "ab":
        graph.add(f"{chain}_switch", "linear", Mult=1.0, Add=float(chain == "a"))
    mixed = []
    for channel in range(len(positions)):
        graph.add(f"input{channel}", "copy")
        gates = [_add_chain(graph, chain, channel, len(positions), controls) for chain in "ab"]
        mixed.append(graph.add(
            f"mix{channel}", "mixer", zip(("In 1", "In 2"), gates),
            **{"Gain 1": 1.0, "Gain 2": 1.0},
        ))
    outputs = _add_limiter(graph, mixed)
    volume = {"state.restore-props": False, "state.restore-target": False}
    # PipeWire's parser rejects this file when it is written on a single line.
    return json.dumps({
        "context.properties": {"log.level": 1},
        "context.spa-libs": {
            "audio.convert.*": "audioconvert/libspa-audioconvert",
            "support.*": "support/libspa-support",
        },
        "context.modules": [
            {"name": "libpipewire-module-rt", "flags": ["ifexists", "nofail"]},
            {"name": "libpipewire-module-protocol-native"},
            {"name": "libpipewire-module-client-node"},
            {"name": "libpipewire-module-adapter"},
            {"name": "libpipewire-module-filter-chain", "args": {
                "node.description": APP_NAME,
                "media.name": APP_NAME,
                "audio.rate": RATE,
                "audio.channels": len(positions),
                "audio.position": positions,
                "filter.graph": {
                    "nodes": graph.nodes,
                    "links": graph.links,
                    "inputs": [f"input{channel}:In" for channel in range(len(positions))],
                    "outputs": [f"{name}:Out" for name in outputs],
                },
                "capture.props": {
                    "node.name": SINK,
                    "media.class": "Audio/Sink",
                    "filter.smart": True,
                    "filter.smart.name": "lyra-equalizer",
                    "filter.smart.targetable": True,
                    **volume,
                },
                "playback.props": {"node.name": PLAYBACK, "node.passive": True, **volume},
            }},
        ],
    }, indent=1)


def _die_with_parent():
    _libc.prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


class FilterHost:
    """The process that runs the filter; the sink exists as long as it does."""

    def __init__(self, positions, controls):
        runtime = os.environ.get("XDG_RUNTIME_DIR") or None
        self._directory = tempfile.TemporaryDirectory(prefix="lyra-filter-", dir=runtime)
        path = os.path.join(self._directory.name, "filter.conf")
        self._log = None
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(filter_config(positions, controls))
            self._log = open(os.path.join(self._directory.name, "log"), "w+b")
            # In its own session, Ctrl+C in a terminal reaches only Lyra.
            self._process = subprocess.Popen(
                ["pipewire", "-c", path], stdin=subprocess.DEVNULL,
                stdout=self._log, stderr=self._log,
                start_new_session=True, preexec_fn=_die_with_parent,
            )
        except OSError as error:
            self._cleanup()
            raise RuntimeError(f"Could not start the equalizer filter: {error}") from error

    def running(self):
        return self._process.poll() is None

    def ready(self):
        """The configuration has been read and is no longer needed."""
        self._directory.cleanup()

    def error(self):
        self._log.seek(0)
        return self._log.read().decode("utf-8", "replace").strip()[-500:]

    def stop(self):
        if self.running():
            self._process.terminate()
            try:
                self._process.wait(3)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
        self._cleanup()

    def _cleanup(self):
        if self._log is not None:
            self._log.close()
        self._directory.cleanup()


class AudioSession:
    def __init__(self, run=command, host=FilterHost):
        self.run = run
        self.start_host = host
        self.host = None
        self.output = ""
        self.positions = []
        self.chain = "a"
        self.last_controls = None
        self._backend_checked = False

    def _sinks(self):
        return json.loads(self.run("pactl", "-f", "json", "list", "sinks"))

    def outputs(self):
        return physical_outputs(self._sinks())

    def _default(self):
        return self.run("pactl", "get-default-sink")

    def _check_backend(self):
        if self._backend_checked:
            return
        info = json.loads(self.run("pactl", "-f", "json", "info"))
        if "pipewire" not in info.get("server_name", "").lower():
            raise RuntimeError(f"{APP_NAME} requires PipeWire with pipewire-pulse.")
        version = re.search(r"(\d+)\.(\d+)", self.run("wireplumber", "--version"))
        if version and tuple(map(int, version.groups())) < (0, 5):
            raise RuntimeError(f"{APP_NAME} requires WirePlumber 0.5 or newer.")
        self._backend_checked = True

    def _remove_legacy_sinks(self):
        """LADSPA sinks left behind by Lyra 0.1."""
        for line in self.run("pactl", "list", "short", "modules").splitlines():
            fields = line.split("\t")
            if (
                len(fields) >= 3
                and fields[0].isdigit()
                and fields[1] == "module-ladspa-sink"
                and f"sink_name={LEGACY_SINK}" in fields[2].split()
            ):
                self.run("pactl", "unload-module", fields[0])

    def _node(self):
        for node in json.loads(self.run("pw-dump")):
            if ((node.get("info") or {}).get("props") or {}).get("node.name") == SINK:
                return str(node["id"])
        raise RuntimeError("The equalizer audio node disappeared. Retry audio.")

    def _host_ready(self, sinks):
        return (self.host is not None and self.host.running()
                and any(sink.get("name") == SINK for sink in sinks))

    def needs_reconfigure(self):
        """True when the filter is gone or the system default output changed."""
        sinks = self._sinks()
        if not self._host_ready(sinks) or self._default() != self.output:
            return True
        current = next((sink for sink in sinks if sink["name"] == self.output), None)
        return current is None or channel_positions(current) != self.positions

    def _wait_for_filter(self, timeout=3):
        deadline = time.monotonic() + timeout
        while not any(sink.get("name") == SINK for sink in self._sinks()):
            if not self.host.running():
                raise RuntimeError(f"The equalizer filter stopped. {self.host.error()}".strip())
            if time.monotonic() >= deadline:
                raise RuntimeError("The equalizer filter did not start. Retry audio.")
            time.sleep(0.05)
        self.host.ready()

    def _make_default(self, name):
        self.run("pactl", "set-default-sink", name)
        deadline = time.monotonic() + 2
        while self._default() != name:
            if time.monotonic() >= deadline:
                raise RuntimeError("The system did not accept the selected playback device.")
            time.sleep(0.05)

    def _choose_output(self, outputs, requested):
        """The system default decides; Lyra changes it only when asked to."""
        names = [sink["name"] for sink in outputs]
        if requested in names:
            if self._default() != requested:
                self._make_default(requested)
            return requested
        default = self._default()
        if default in names:
            return default
        # The filter itself, or nothing usable, was made the default.
        name = self.output if self.output in names else names[0]
        self._make_default(name)
        return name

    def configure(self, output, gains, enabled=True, auto_preamp=True, punch=False):
        """Apply the settings; a non-empty output becomes the system default."""
        self._check_backend()
        controls = filter_controls(gains, enabled, auto_preamp, punch)
        sinks = self._sinks()
        outputs = physical_outputs(sinks)
        if not outputs:
            raise RuntimeError(
                "No playback device found. Connect headphones or speakers and retry."
            )
        self.output = self._choose_output(outputs, output)
        positions = channel_positions(
            next(sink for sink in outputs if sink["name"] == self.output)
        )
        if not self._host_ready(sinks) or positions != self.positions:
            self._stop_host()
            self._remove_legacy_sinks()
            self.host = self.start_host(positions, controls)
            self.positions = positions
            self.chain = "a"
            self._wait_for_filter()
            self.last_controls = controls
        elif controls != self.last_controls:
            self._crossfade(controls)
        return self.output

    def _crossfade(self, controls):
        node = self._node()
        chain = "b" if self.chain == "a" else "a"
        # Unknown until both steps succeed, so a failure is retried in full.
        self.last_controls = None
        self._set_params(node, chain_params(chain, controls, len(self.positions)))
        time.sleep(SETTLE)
        self._set_params(node, switch_params(chain))
        self.chain = chain
        time.sleep(FADE + SETTLE)
        self.last_controls = controls

    def _set_params(self, node, params):
        self.run("pw-cli", "set-param", node, "Props", format_params(params))

    def _stop_host(self):
        if self.host is not None:
            self.host.stop()
        self.host = None
        self.last_controls = None

    def close(self):
        """Remove the filter; WirePlumber reconnects applications directly."""
        self._stop_host()


class AudioEngine(QObject):
    outputs_changed = Signal(object)
    state_changed = Signal(str)
    failed = Signal(str)
    stopped = Signal(str)

    def __init__(self, parent=None, session=None):
        super().__init__(parent)
        self._queue = queue.Queue()
        self._pending = set()
        self._desired = None
        self._requested_output = ""
        self._lock = threading.Lock()
        self._closing = False
        self._session = session if session is not None else AudioSession()
        self._thread = threading.Thread(
            target=self._work, daemon=True, name="lyra-audio"
        )
        self._thread.start()

    def configure(self, gains, enabled=True, auto_preamp=True, punch=False):
        with self._lock:
            if self._closing:
                return
            self._desired = (list(gains), bool(enabled), bool(auto_preamp), bool(punch))
        self._enqueue("apply")

    def select_output(self, name):
        with self._lock:
            if self._closing:
                return
            self._requested_output = name
        self._enqueue("apply")

    def _enqueue(self, action):
        with self._lock:
            if self._closing or action in self._pending:
                return
            self._pending.add(action)
            self._queue.put(action)

    def refresh(self):
        self._enqueue("refresh")

    def stop(self):
        with self._lock:
            if self._closing:
                return
            self._closing = True
            self._queue.put("stop")

    def _work(self):
        last = None
        while True:
            action = self._queue.get()
            with self._lock:
                self._pending.discard(action)
            if action == "stop":
                try:
                    self._session.close()
                    self.stopped.emit("")
                except Exception as error:
                    with self._lock:
                        self._closing = False
                    last = None
                    self.stopped.emit(str(error))
                    continue
                return
            if self._closing:
                continue
            try:
                if action == "refresh":
                    self.outputs_changed.emit(self._session.outputs())
                    with self._lock:
                        desired = self._desired
                    if desired and (last is None or self._session.needs_reconfigure()):
                        last = None
                        self._enqueue("apply")
                    continue
                with self._lock:
                    desired = self._desired
                    requested, self._requested_output = self._requested_output, ""
                if desired is None:
                    continue
                if desired == last and not requested and not self._session.needs_reconfigure():
                    continue
                output = self._session.configure(requested, *desired)
                last = desired
                self.outputs_changed.emit(self._session.outputs())
                with self._lock:
                    superseded = bool(self._requested_output)
                if not superseded:
                    self.state_changed.emit(output)
            except Exception as error:
                last = None
                self.failed.emit(str(error))
