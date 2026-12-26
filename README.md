<div align="center">

<img src="src/assets/lyra-equalizer.svg" width="112" alt="Lyra icon">

# Lyra

**A 15-band equalizer for PipeWire, with a simple mode for everyday listening.**

![Platform: Linux](https://img.shields.io/badge/platform-Linux-7946c4?style=flat-square)
![Audio: PipeWire](https://img.shields.io/badge/audio-PipeWire-7946c4?style=flat-square)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-7946c4?style=flat-square)
[![License: MIT](https://img.shields.io/badge/license-MIT-7946c4?style=flat-square)](LICENSE)

[Features](#features) · [Installation](#installation) · [Usage](#usage) · [How it works](#how-it-works)

<br>

<img src="docs/preview.webp" width="1400" alt="Lyra's main window with the equalizer curve">

</div>

## Features

- **Simple mode:** three sliders for bass, vocals and treble.
- **Advanced mode:** fifteen bands from 50 Hz to 20 kHz, ±12 dB each, editable as numbers or by dragging the curve.
- **Live changes:** the sound follows the sliders without clicks, and everything is saved automatically.
- **Made for games too:** the whole equalizer adds only 1.3 ms of delay on a 48 kHz device.
- **Punch:** makes bass hit harder with stronger attacks and richer harmonics.
- **Loud without clipping:** the auto preamp makes room for your boosts and a look-ahead limiter catches the remaining peaks.
- **Live spectrum:** see the music move below the curve while the window is open and desktop animations are on.
- **Bypass:** compare the original and equalized sound at the same level with <kbd>Ctrl</kbd>+<kbd>B</kbd>.
- **Runs in the background:** close the window and the equalizer stays on, even without a system tray.
- **No root needed:** Lyra installs into your home directory and leaves your volume alone.

## Installation

### 1. Install the dependencies

On Fedora:

```bash
sudo dnf install python3-pyside6 pulseaudio-utils pipewire pipewire-utils wireplumber
```

<details>
<summary><b>Other distributions</b></summary>
<br>

Package names vary, but Lyra needs:

- Python 3.10 or newer
- PySide6 6.6 or newer, including QtSvg and QtNetwork
- `pipewire`, `pactl`, `pw-cli`, `pw-dump`, `pw-link` and `pw-record`
- a running PipeWire server with `pipewire-pulse`
- WirePlumber 0.5 or newer

</details>

### 2. Install Lyra

```bash
git clone https://github.com/diino54/Lyra.git
cd Lyra
python3 install.py
```

Then open **Lyra** from your application menu.

> [!TIP]
> Run `python3 install.py --check` to check the dependencies without installing anything.

### Update

```bash
lyra-equalizer --quit
git pull
python3 install.py
```

### Uninstall

```bash
lyra-equalizer --quit
python3 install.py --uninstall
```

Your settings are kept in `~/.config/lyra-equalizer`.

## Usage

> [!NOTE]
> Closing the window does not turn the equalizer off. To stop Lyra, use **Quit Lyra** or press <kbd>Ctrl</kbd>+<kbd>Q</kbd>.

| Shortcut | Action |
| :-- | :-- |
| <kbd>Ctrl</kbd>+<kbd>B</kbd> | Toggle bypass |
| <kbd>Ctrl</kbd>+<kbd>Q</kbd> | Quit Lyra |

With the curve focused in Advanced mode:

| Input | Action |
| :-- | :-- |
| <kbd>←</kbd> <kbd>→</kbd> | Select a band |
| <kbd>↑</kbd> <kbd>↓</kbd> | Adjust its gain by 0.1 dB |
| <kbd>Home</kbd> or double-click a point | Reset the band to 0 dB |

From a terminal:

| Command | Action |
| :-- | :-- |
| `lyra-equalizer` | Start Lyra, or reopen its window |
| `lyra-equalizer --background` | Start without opening the window |
| `lyra-equalizer --quit` | Quit the running instance |

If the command is not found, add `~/.local/bin` to your `PATH`.

## How it works

```mermaid
flowchart LR
    A[Your apps] --> B[Lyra equalizer]
    B --> C[Headphones or speakers]
```

Lyra adds a [WirePlumber smart filter](https://pipewire.pages.freedesktop.org/wireplumber/policies/smart_filters.html) in front of your default playback device. Choosing a playback device in Lyra makes it the system default. Volume control stays with the device, and apps you send to another device are left alone. The equalizer, the crossfades between settings and the limiter are all built from PipeWire's own filters. When you quit, the filter disappears and apps play directly again.

## About

This whole app is 100% vibe-coded with AI. I have no damn clue what's going on
in the code, but it runs, it looks good and it does its job for me 👍

## License

Lyra is available under the [MIT License](LICENSE). Parts of its interface are derived from Vela, also [MIT licensed](src/assets/VELA-LICENSE.txt).
