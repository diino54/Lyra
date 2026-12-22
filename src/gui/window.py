"""Customization, equalizer preview and audio output panels."""

from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, QSignalBlocker, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSplitter, QVBoxLayout,
    QWidget,
)

from lyra_equalizer.audio import preamp_db
from lyra_equalizer.branding import APP_NAME
from lyra_equalizer.gui.appearance import apply_appearance
from lyra_equalizer.gui.animation import ButtonMotion, FocusRing, PageMotion
from lyra_equalizer.gui.design import (
    PLOT, AnimatedStatus, FrostedPanel, NoWheelComboBox, SettingsScroll, Switch, TabBar,
)
from lyra_equalizer.gui.entrance import Entrance
from lyra_equalizer.gui.icons import line_icon
from lyra_equalizer.gui.light import RoomLight
from lyra_equalizer.gui.liveness import Liveness
from lyra_equalizer.gui.widgets import BandControls, EqualizerView
from lyra_equalizer.spectrum import SpectrumMonitor
from lyra_equalizer.store import bands


class EqualizerWindow(QWidget):
    exit_requested = Signal()

    def __init__(self, store, engine):
        super().__init__()
        self.store, self.engine = store, engine
        self._closing = False
        self._outputs = []
        self._active_output = ""
        self._save_error = ""
        self._geometry_error = ""
        self._audio_error = ""
        self._audio_active = False
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(1060, 600)
        self.resize(1400, 780)
        apply_appearance(self)
        self.geometry_settings = QSettings(
            str(store.directory / "window.ini"), QSettings.Format.IniFormat
        )
        self.light = RoomLight(self, self._stage)
        center = FrostedPanel(self.light, PLOT)
        self.center = center
        outer = QHBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)
        outer.setSpacing(0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(18)
        splitter.setChildrenCollapsible(False)
        outer.addWidget(splitter)

        sidebar = FrostedPanel(self.light)
        sidebar.setFixedWidth(268)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(6, 6, 6, 6)
        sidebar_layout.setSpacing(0)
        self.settings_scroll = SettingsScroll(sidebar)
        self.settings_scroll.setWidgetResizable(True)
        self.settings_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sidebar_layout.addWidget(self.settings_scroll)
        content = QWidget()
        content.setObjectName("settingsContent")
        content.setAutoFillBackground(False)
        self.settings_scroll.setWidget(content)
        panel = QVBoxLayout(content)
        panel.setContentsMargins(13, 15, 13, 15)
        panel.setSpacing(0)
        title = QLabel("Customization")
        title.setObjectName("panelTitle")
        panel.addWidget(title)
        panel.addSpacing(18)
        tabs = TabBar(("Simple", "Advanced"))
        self.simple_button, self.advanced_button = tabs.buttons
        self.mode_group = QButtonGroup(self)
        for button in tabs.buttons:
            self.mode_group.addButton(button)
        self.simple_button.clicked.connect(lambda: self._set_mode("simple"))
        self.advanced_button.clicked.connect(lambda: self._set_mode("advanced"))
        panel.addWidget(tabs)
        panel.addSpacing(20)
        self.editor_title = QLabel("Tone")
        self.editor_title.setObjectName("sectionTitle")
        panel.addWidget(self.editor_title)
        panel.addSpacing(12)
        self.view = EqualizerView(center)
        self.view.band_changed.connect(self._edit)
        self.simple_controls = self.view.tone_controls
        panel.addWidget(self.simple_controls)
        self.advanced_controls = BandControls(self.view)
        panel.addWidget(self.advanced_controls)
        panel.addStretch()
        self.page_motion = PageMotion(self, (
            self.simple_controls.layout(), self.advanced_controls.layout(),
        ))
        splitter.addWidget(sidebar)

        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(12, 12, 12, 14)
        center_layout.setSpacing(12)
        center_layout.addWidget(self.view, 1)
        self.editor_hint = QLabel()
        self.editor_hint.setObjectName("curveHint")
        self.editor_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.editor_hint.setWordWrap(True)
        center_layout.addWidget(self.editor_hint)
        splitter.addWidget(center)

        # Long messages can need more height than a small window has.
        right_scroll = QScrollArea()
        right_scroll.setFixedWidth(268)
        right_scroll.setWidgetResizable(True)
        right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.viewport().setAutoFillBackground(False)
        right_column = QWidget()
        right_column.setObjectName("settingsContent")
        right_scroll.setWidget(right_column)
        right_column.setAutoFillBackground(False)
        right_column_layout = QVBoxLayout(right_column)
        right_column_layout.setContentsMargins(0, 0, 0, 0)
        right_column_layout.setSpacing(12)
        right = FrostedPanel(self.light)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(19, 21, 19, 21)
        right_layout.setSpacing(12)
        title = QLabel("Audio output")
        title.setObjectName("panelTitle")
        right_layout.addWidget(title)
        right_layout.addSpacing(6)
        label = QLabel("Playback device")
        label.setObjectName("sectionTitle")
        right_layout.addWidget(label)
        self.output_combo = NoWheelComboBox()
        self.output_combo.setPlaceholderText("Finding devices…")
        self.output_combo.setAccessibleName("Playback device")
        self.output_combo.currentIndexChanged.connect(self._select_output)
        self.refresh_button = QPushButton()
        self.refresh_button.setObjectName("iconButton")
        self.refresh_button.setIcon(line_icon("refresh", 18))
        self.refresh_button.setIconSize(QSize(18, 18))
        self.refresh_button.setFixedWidth(36)
        self.refresh_button.setAccessibleName("Refresh audio devices")
        self.refresh_button.setToolTip("Refresh devices")
        self.refresh_button.clicked.connect(self.engine.refresh)
        device_row = QHBoxLayout()
        device_row.setSpacing(8)
        device_row.addWidget(self.output_combo, 1)
        device_row.addWidget(self.refresh_button)
        right_layout.addLayout(device_row)
        line = QFrame()
        line.setObjectName("sectionDivider")
        line.setFixedHeight(1)
        right_layout.addSpacing(4)
        right_layout.addWidget(line)
        right_layout.addSpacing(4)
        label = QLabel("Status")
        label.setObjectName("sectionTitle")
        status_row = QHBoxLayout()
        status_row.addWidget(label)
        status_row.addStretch()
        self.activity = AnimatedStatus()
        self.activity.setObjectName("connectionStatus")
        self.activity.setText("Connecting…")
        status_row.addWidget(self.activity)
        right_layout.addLayout(status_row)
        equalizer_row = QHBoxLayout()
        equalizer_label = QLabel("Equalizer")
        equalizer_label.setObjectName("sectionTitle")
        equalizer_row.addWidget(equalizer_label)
        self.status = AnimatedStatus()
        self.status.setObjectName("connectionStatus")
        self.status.setText("Starting audio…")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        equalizer_row.addWidget(self.status, 1)
        right_layout.addLayout(equalizer_row)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setObjectName("errorText")
        self.error.hide()
        right_layout.addWidget(self.error)
        self.warning = QLabel(store.migration_error)
        self.warning.setWordWrap(True)
        self.warning.setTextFormat(Qt.TextFormat.PlainText)
        self.warning.setVisible(bool(store.migration_error))
        right_layout.addWidget(self.warning)
        self.retry_button = QPushButton("Retry audio")
        self.retry_button.setObjectName("apply")
        self.retry_button.clicked.connect(self.commit)
        self.retry_button.hide()
        right_layout.addWidget(self.retry_button)
        right_column_layout.addWidget(right)
        curve_panel = FrostedPanel(self.light)
        curve_layout = QVBoxLayout(curve_panel)
        curve_layout.setContentsMargins(19, 21, 19, 19)
        curve_layout.setSpacing(12)
        title = QLabel("Equalizer")
        title.setObjectName("panelTitle")
        curve_layout.addWidget(title)
        curve_layout.addSpacing(6)
        power = TabBar(("On", "Bypass"), power=True)
        self.on_button, self.bypass_button = power.buttons
        self.power_group = QButtonGroup(self)
        for button in power.buttons:
            self.power_group.addButton(button)
        self.on_button.setToolTip("Hear the equalized sound (Ctrl+B to toggle)")
        self.bypass_button.setToolTip("Hear the original sound at the same level (Ctrl+B to toggle)")
        self.on_button.clicked.connect(lambda: self._set_enabled(True))
        self.bypass_button.clicked.connect(lambda: self._set_enabled(False))
        curve_layout.addWidget(power)
        switches = QVBoxLayout()
        switches.setSpacing(4)
        self.preamp_check = Switch("Auto preamp")
        self.preamp_check.setToolTip(
            "Make room for the boost by lowering the overall level. "
            "A limiter catches the peaks that remain, so audio never clips."
        )
        self.preamp_check.toggled.connect(self._set_auto_preamp)
        switches.addWidget(self.preamp_check)
        self.punch_check = Switch("Punch")
        self.punch_check.setToolTip("Make bass hit harder: stronger attacks and richer harmonics.")
        self.punch_check.toggled.connect(self._set_punch)
        switches.addWidget(self.punch_check)
        curve_layout.addLayout(switches)
        self.reset_button = QPushButton("Reset curve")
        self.reset_button.setToolTip("Reset all fifteen bands to 0 dB")
        self.reset_button.clicked.connect(self._reset_curve)
        curve_layout.addWidget(self.reset_button)
        curve_layout.addStretch()
        self.quit_button = QPushButton(f"Quit {APP_NAME}")
        self.quit_button.setToolTip(
            "Turn the equalizer off. "
            "Closing the window keeps it running in the background."
        )
        self.quit_button.clicked.connect(self.exit_requested.emit)
        curve_layout.addWidget(self.quit_button)
        QShortcut(QKeySequence(QKeySequence.StandardKey.Quit), self, self.exit_requested.emit)
        QShortcut(QKeySequence("Ctrl+B"), self,
                  lambda: self._set_enabled(not self.store.data["enabled"]))
        right_column_layout.addWidget(curve_panel, 1)
        splitter.addWidget(right_scroll)
        splitter.setSizes([268, 800, 268])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        for control in self.findChildren(QWidget):
            control.setCursor(Qt.CursorShape.ArrowCursor)
            if control.focusPolicy() == Qt.FocusPolicy.WheelFocus:
                control.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            if isinstance(control, QScrollArea):
                # Tab reaches the controls inside, which scroll into view.
                control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button_motion = [ButtonMotion(button) for button in self.findChildren(QPushButton)]
        self.monitor = SpectrumMonitor()
        self.liveness = Liveness(
            self.view.curve, lambda: self.monitor.levels, self.monitor.start, self.monitor.stop
        )
        self.view.curve.glide_started.connect(self.liveness.wake)
        self.light.changed.connect(self._relight)
        self._entrance_panels = (sidebar, center, right, curve_panel)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self.commit)
        # Not restarted by further edits, so the sound follows a moving slider.
        self._apply_timer = QTimer(self)
        self._apply_timer.setSingleShot(True)
        self._apply_timer.setInterval(40)
        self._apply_timer.timeout.connect(self._apply)
        self.engine.outputs_changed.connect(self.on_outputs)
        self.engine.state_changed.connect(self.on_active)
        self.engine.failed.connect(self.on_error)
        self._set_mode(store.data["mode"], save=False)
        self.view.set_bands(bands(store.data["gains"]))
        with QSignalBlocker(self.preamp_check):
            self.preamp_check.setChecked(store.data["auto_preamp"])
        with QSignalBlocker(self.punch_check):
            self.punch_check.setChecked(store.data["punch"])
        self._set_enabled(store.data["enabled"], save=False)
        geometry = self.geometry_settings.value("geometry")
        if geometry is not None:
            try:
                if not self.restoreGeometry(geometry):
                    raise ValueError("Invalid window geometry")
            except (TypeError, ValueError):
                messages = (
                    store.migration_error,
                    "Could not restore window geometry; using the default size.",
                )
                self.warning.setText("\n".join(filter(None, messages)))
                self.warning.show()

    def _stage(self):
        """The plot's rectangle, which the light surrounds."""
        return QRect(self.center.mapTo(self, QPoint()), self.center.size())

    def _relight(self):
        self.update()
        # Opaque, so repainting the window leaves it out.
        self.view.curve.update()

    def paintEvent(self, event):
        self.light.paint(QPainter(self))

    def focusNextPrevChild(self, forward):
        return FocusRing.follow(self, super().focusNextPrevChild(forward))

    def _set_mode(self, mode, save=True):
        self.store.data["mode"] = mode
        self.simple_button.setChecked(mode == "simple")
        self.advanced_button.setChecked(mode == "advanced")
        self._update_hint()
        self.view.set_simple_mode(mode == "simple")
        self.view.set_bands(bands(self.store.data["gains"]))
        self.advanced_controls.setVisible(mode == "advanced")
        self.advanced_controls.sync()
        self.editor_title.setText("Tone" if mode == "simple" else "Frequency bands")
        self.settings_scroll.verticalScrollBar().setValue(0)
        if save:
            self.page_motion.start()
        if save:
            self.persist()

    def _update_hint(self):
        if not self.store.data["enabled"]:
            text = "Bypassed: the original sound, level-matched for a fair comparison."
        elif self.store.data["mode"] == "simple":
            text = "Changes are applied and saved automatically."
        else:
            text = "Click or drag the graph to adjust a band. Double-click a point to reset."
        self.editor_hint.setText(text)

    def _set_enabled(self, enabled, save=True):
        self.store.data["enabled"] = enabled
        self.on_button.setChecked(enabled)
        self.bypass_button.setChecked(not enabled)
        self.punch_check.setEnabled(enabled)
        self.view.curve.set_muted(not enabled)
        self.light.set_lit(enabled, animate=Entrance.wanted(self))
        self._update_hint()
        self._update_preamp()
        self._update_status()
        if save:
            self.commit()

    def _set_auto_preamp(self, auto_preamp):
        self.store.data["auto_preamp"] = auto_preamp
        self._update_preamp()
        self.commit()

    def _set_punch(self, punch):
        self.store.data["punch"] = punch
        self.commit()

    def _update_preamp(self):
        data = self.store.data
        value = preamp_db(data["gains"], data["auto_preamp"])
        self.preamp_check.set_note(f"{value:.1f} dB".replace("-", "−") if value else "0.0 dB")

    def _edit(self):
        self.store.data["gains"] = [band["gain"] for band in self.view.get_bands()]
        self.advanced_controls.sync()
        self._update_preamp()
        if not self._apply_timer.isActive():
            self._apply_timer.start()
        self._save_timer.start()

    def persist(self):
        try:
            self.store.save()
            self._save_error = ""
        except (OSError, ValueError, TypeError) as error:
            self._save_error = f"Could not save settings: {error}"
        self._update_status()

    def commit(self):
        self._save_timer.stop()
        if self._geometry_error:
            self.save_geometry()
        else:
            self.persist()
        self._apply()

    def _apply(self):
        self._apply_timer.stop()
        self.engine.configure(
            self.store.data["gains"],
            self.store.data["enabled"],
            self.store.data["auto_preamp"],
            self.store.data["punch"],
        )

    def _reset_curve(self):
        self.store.data["gains"] = [0.0] * 15
        self.view.set_bands(bands(self.store.data["gains"]))
        self.advanced_controls.sync()
        self._update_preamp()
        self.commit()

    def _select_output(self, index):
        if index >= 0:
            self._active_output = self.output_combo.itemData(index)
            self.engine.select_output(self._active_output)

    def on_outputs(self, outputs):
        items = [(sink.get("description", sink["name"]), sink["name"]) for sink in outputs]
        self._outputs = outputs
        with QSignalBlocker(self.output_combo):
            combo = self.output_combo
            # Rebuilding an unchanged list would disturb an open popup.
            if items != [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]:
                combo.clear()
                for description, name in items:
                    combo.addItem(description, name)
                    combo.setItemData(combo.count() - 1, description, Qt.ItemDataRole.ToolTipRole)
                combo.setPlaceholderText(
                    "Select a playback device" if outputs else "No playback devices found"
                )
            selected = combo.findData(self._active_output)
            if combo.currentIndex() != selected:
                combo.setCurrentIndex(selected)
            combo.setToolTip(combo.currentText())

    def on_active(self, output):
        self._active_output = output
        self.on_outputs(self._outputs)
        self._audio_active = True
        self._audio_error = ""
        self._update_status()

    def on_error(self, error):
        self._audio_error = error
        self._audio_active = False
        self._update_status()

    def _update_status(self):
        errors = [
            error for error in
            (self._save_error, self._geometry_error, self._audio_error) if error
        ]
        self.error.setText("\n".join(errors))
        self.error.setVisible(bool(errors))
        self.retry_button.setVisible(bool(errors))
        self.retry_button.setText(
            "Retry" if self._save_error or self._geometry_error else "Retry audio"
        )
        if errors:
            self.activity.setText("Needs attention")
            state = "error"
            self.status.setText(
                "Audio needs attention" if self._audio_error else "Settings need attention"
            )
        elif self._audio_active:
            self.activity.setText("Connected")
            state = "active"
            self.status.setText("Active" if self.store.data["enabled"] else "Bypassed")
        else:
            self.activity.setText("Connecting…")
            state = "pending"
            self.status.setText("Starting audio…")
        equalizer_state = (
            "bypassed" if state == "active" and not self.store.data["enabled"] else state
        )
        for label, state in ((self.activity, state), (self.status, equalizer_state)):
            if label.property("state") != state:
                label.setProperty("state", state)
                label.style().unpolish(label)
                label.style().polish(label)

    def save_geometry(self):
        self.geometry_settings.setValue("geometry", self.saveGeometry())
        self.geometry_settings.sync()
        self._geometry_error = (
            "Could not save window geometry."
            if self.geometry_settings.status() != QSettings.Status.NoError else ""
        )
        self.persist()

    def _update_liveness(self):
        # Nothing is analyzed while nobody can see it.
        self.liveness.set_running(
            self.isVisible() and not self.isMinimized() and Entrance.wanted(self)
        )

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_liveness()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._update_liveness()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_liveness()
        # Spontaneous events only restore a minimized window.
        if not event.spontaneous() and Entrance.wanted(self):
            entrance = Entrance(self, self._entrance_panels, self.view.curve)
            self.engine.state_changed.connect(entrance.refresh)

    def closeEvent(self, event):
        self.save_geometry()
        event.ignore()
        # Keep the equalizer running; quitting is explicit (button, Ctrl+Q,
        # tray menu, the launcher's Quit action or --quit).
        if not self._closing:
            self.hide()
