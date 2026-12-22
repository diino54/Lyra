"""Lyra's palette and control styling.

Derived from diino54/Vela, MIT licensed. See assets/VELA-LICENSE.txt.

Neutral fills are white or black at low alpha, so every control takes the light
behind its glass (light.py, design.py). One violet marks what is switched on,
selected or primary; nothing else is colored except errors.
"""

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette

ASSETS = Path(__file__).resolve().parent.parent / "assets"
TOKENS = {
    "TEXT": "#f2eff8",
    "BODY": "#e2ddec",
    "QUIET": "#bdb5cc",
    "OFF": "#8a8299",
    "ACCENT": "#7946c4",  # white text on it stays above 4.5:1
    "ACCENT_EDGE": "#a477e8",
    "ACCENT_DOWN": "#60339f",
    "FOCUS": "#c6a0ff",
    "ACTIVE": "#d3bcff",
    "ERROR": "#ffb4a8",
    "SURFACE": "#1b1726",  # opaque popups and lists
    "POPUP_EDGE": "#453b59",
    "POPUP_ITEM": "#352c48",
    "WELL": "rgba(5, 3, 9, 118)",
    "WELL_HOVER": "rgba(5, 3, 9, 78)",
    "RAISED": "rgba(255, 255, 255, 24)",
    "FAINT": "rgba(255, 255, 255, 12)",
    "LINE": "rgba(255, 255, 255, 26)",
    "EDGE": "rgba(255, 255, 255, 34)",
    "EDGE_HOVER": "rgba(255, 255, 255, 70)",
    "CHEVRON": (ASSETS / "chevron-down.svg").as_posix(),
}


def apply_appearance(window):
    palette = window.palette()
    for role, color in (
        (QPalette.Window, "#0d0a14"),
        (QPalette.Base, TOKENS["SURFACE"]),
        (QPalette.Button, TOKENS["SURFACE"]),
        (QPalette.Text, TOKENS["TEXT"]),
        (QPalette.WindowText, TOKENS["TEXT"]),
        (QPalette.ButtonText, TOKENS["TEXT"]),
        (QPalette.PlaceholderText, TOKENS["QUIET"]),
        (QPalette.Highlight, TOKENS["ACCENT"]),
        (QPalette.HighlightedText, "#ffffff"),
        (QPalette.Light, "#544a66"),
        (QPalette.Mid, "#383046"),
        (QPalette.Dark, "#08060d"),
    ):
        palette.setColor(role, QColor(color))
    window.setPalette(palette)
    font = QFont("Noto Sans", 10)
    # Colored glyph fringes would fight the light, and differ between live
    # widgets and the transparent images used while something moves.
    font.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)
    window.setFont(font)
    window.setObjectName("LyraWindow")
    stylesheet = QSS
    # Longer names first, so names that start alike stay intact.
    for name in sorted(TOKENS, key=len, reverse=True):
        stylesheet = stylesheet.replace(f"@{name}@", TOKENS[name])
    window.setStyleSheet(stylesheet)


QSS = """
    QWidget { font-family: 'Noto Sans'; font-size: 13px; color: @BODY@; }
    QWidget#LyraWindow, QWidget#settingsContent { background: transparent; }
    QLabel { background: transparent; }
    QToolTip { background: @SURFACE@; color: @TEXT@; border: 1px solid @POPUP_EDGE@; padding: 6px 8px; }

    QLabel#panelTitle { color: @TEXT@; font-size: 16px; font-weight: 600; }
    QLabel#sectionTitle { color: @QUIET@; font-size: 12px; font-weight: 600; }
    QLabel#toneName { color: @TEXT@; }
    QLabel#toneHint, QLabel#curveHint, QLabel#connectionStatus { color: @QUIET@; font-size: 12px; }
    QLabel#connectionStatus[state="active"] { color: @ACTIVE@; }
    QLabel#connectionStatus[state="error"], QLabel#errorText { color: @ERROR@; }
    QFrame#sectionDivider { background: @LINE@; border: none; max-height: 1px; }

    QPushButton { min-height: 34px; padding: 0 12px; border-radius: 9px;
        background: @RAISED@; border: 1px solid @EDGE@; color: @TEXT@; outline: none; }
    QPushButton:pressed { background: @FAINT@; }
    QPushButton:disabled { background: @FAINT@; border-color: transparent; color: @OFF@; }
    QPushButton#apply { background: @ACCENT@; border-color: @ACCENT_EDGE@; color: #ffffff; font-weight: 600; }
    QPushButton#apply:pressed { background: @ACCENT_DOWN@; border-color: @ACCENT_DOWN@; }
    QPushButton#iconButton { padding: 0; }
    QPushButton#tab { min-height: 32px; padding: 0 4px; border: none; background: transparent; color: @QUIET@; }
    QPushButton#tab:checked { color: #ffffff; }

    QLineEdit, QComboBox { background: @WELL@; color: @TEXT@; min-height: 34px;
        border: 1px solid @EDGE@; border-radius: 9px; padding: 0 11px;
        selection-background-color: @ACCENT@; selection-color: #ffffff; }
    QComboBox:hover { background: @WELL_HOVER@; border-color: @EDGE_HOVER@; }
    QComboBox { padding-right: 2px; }
    QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right;
        width: 30px; border: none; background: transparent; }
    QComboBox::down-arrow { image: url(@CHEVRON@); width: 12px; height: 8px; }
    QFrame#comboPopup { border: none; background: transparent; }
    QComboBox QAbstractItemView { background: @SURFACE@; color: @TEXT@; border: 1px solid @POPUP_EDGE@;
        border-radius: 10px; outline: none; padding: 5px; }
    QComboBox QAbstractItemView::item { min-height: 32px; padding: 0 8px; border: none; border-radius: 6px; }
    QComboBox QAbstractItemView::item:selected { background: @POPUP_ITEM@; color: #ffffff; }

    QFrame#numberControl { background: transparent; border: none; }
    QFrame#numberControl QDoubleSpinBox, QFrame#numberControl QLineEdit { background: transparent; color: @TEXT@;
        border: none; border-radius: 0; padding: 0; min-height: 0;
        selection-background-color: @ACCENT@; selection-color: #ffffff; }
    QFrame#numberControl QDoubleSpinBox:disabled { color: @OFF@; }
    QPushButton#stepButton { min-height: 0; padding: 0; background: transparent; border: none; border-radius: 8px; }

    QSplitter::handle { background: transparent; }
    QScrollArea { border: none; background: transparent; }
    QSlider { min-height: 24px; background: transparent; }
    QSlider::groove:horizontal { height: 4px; background: transparent; }
    QSlider::handle:horizontal { width: 16px; height: 16px; margin: -6px 0; background: transparent; }
"""
