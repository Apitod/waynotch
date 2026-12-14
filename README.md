# waynotch

[![CI](https://github.com/Apitod/waynotch/actions/workflows/ci.yml/badge.svg)](https://github.com/Apitod/waynotch/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**A native Dynamic Island HUD for Wayland compositors — Hyprland first.**

Python + GTK4 + `gtk4-layer-shell`. No Electron, no WebView, no daemon soup: one
process, one surface, ~2 MB of RAM, animations driven by the compositor's frame
clock.

<p align="center">
  <img src="assets/screenshot-pill.png" alt="Compact capsule" width="150" />
</p>

<p align="center">
  <img src="assets/screenshot-media.png" alt="Media page" width="380" />
  <img src="assets/screenshot-system.png" alt="System page" width="380" />
  <img src="assets/screenshot-workspaces.png" alt="Workspaces page" width="380" />
</p>

<p align="center"><em>Compact capsule → media, system, and workspace pages</em></p>

---

## Why

Existing dynamic-island projects target X11 or a single desktop environment.
Wayland changes the rules: a layer-shell surface is anchored, positioned and
stacked by the compositor, so a HUD must grow and shrink *in place* without
stealing focus or reserve screen space.

waynotch is built around that constraint:

| Concern | Approach |
| :-- | :-- |
| Placement | `zwlr_layer_shell_v1` top layer, anchored `TOP` only → the compositor centres it, no x maths |
| Morphing | Two spring integrators (width, height) stepped from `Gtk.Widget.add_tick_callback` |
| Input | Keyboard mode `ON_DEMAND`; no exclusive zone, so windows never get pushed down |
| Media | MPRIS v2 over the session bus — no `playerctl` subprocess, no polling |
| Workspaces | Hyprland socket2 events, parsed in a background thread |
| Missing pieces | Every backend degrades independently (no battery, no compositor, no layer-shell) |

## Features

- **Micro capsule** — clock, current track, workspace dots, battery. ~30px tall.
- **Media** — MPRIS discovery, transport control, ±10s/30s seek, local artwork,
  live progress. Browser players (Firefox/Chromium/Brave) supported.
- **System** — battery percentage and time remaining (UPower device, not the
  misleading `DisplayDevice`), volume via `wpctl` with `pactl` fallback, backlight
  via `brightnessctl` with a sysfs fallback.
- **Workspaces** — occupied/active dots, click to switch, filtered from
  special/scratchpad workspaces.
- **Frame-accurate animation** — spring physics with clamping, so a laptop resume
  or a dropped frame cannot fling the surface.
- **Graceful degradation** — `--preview` runs as a plain window on any desktop,
  which is also how the test suite renders the UI in CI.

## Requirements

| Component | Version | Notes |
| :-- | :-- | :-- |
| Python | 3.11+ | `tomllib` is stdlib from 3.11 |
| GTK | 4.10+ | PyGObject |
| gtk4-layer-shell | 1.0+ | optional but recommended; without it `--preview` behaviour is used |
| Hyprland | any recent | optional: without it the workspace page stays empty |

Arch/CachyOS:

```bash
sudo pacman -S python-gobject gtk4 gtk4-layer-shell
```

Debian/Ubuntu:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 libgtk4-layer-shell0
```

## Install

```bash
git clone https://github.com/Apitod/waynotch.git
cd waynotch
./install.sh            # installs into ~/.local
```

Or run straight from the checkout, no install:

```bash
python3 -m waynotch
```

Try it without touching your compositor:

```bash
python3 -m waynotch --preview
```

## Usage

| Command | What it does |
| :-- | :-- |
| `waynotch` | run as a layer surface |
| `waynotch --preview` | run as a normal window (development, non-Wayland) |
| `waynotch --no-anim` | disable morph animations |
| `waynotch --print-config` | dump a fully commented default config |
| `waynotch --debug` | verbose logging |

Hover the capsule to expand it, move away to collapse, `Esc` to close.

### Autostart with Hyprland

```conf
# ~/.config/hypr/hyprland.conf
exec-once = waynotch
```

### Keybind to toggle

```conf
bind = SUPER, grave, exec, waynotch --toggle
```

## Configuration

`~/.config/waynotch/config.toml` is optional; every key falls back to a default.
See [`examples/config.toml`](examples/config.toml).

```toml
[appearance]
margin_top = 8
capsule_width = 150
card_width = 380
card_height = 300

[behaviour]
hover_delay_ms = 120
collapse_delay_ms = 420
spring_stiffness = 420.0
spring_damping = 40.0
animate = true

[modules]
media = true
battery = true
workspaces = true
brightness = true
```

## Architecture

```
waynotch/
├── anim.py              spring integrator (pure, unit tested)
├── parsers.py           Hyprland events, wpctl, UPower, formatting (pure)
├── config.py            TOML merge with per-key fallback (pure)
├── surface.py           layer-shell setup + plain-window fallback
├── app.py               CLI, wiring, event loop
├── backends/
│   ├── hyprland.py      socket client + threaded event reader
│   ├── mpris.py         D-Bus proxy per player, signal driven
│   └── system.py        UPower / wpctl / backlight
└── ui/
    ├── island.py        capsule ↔ card morph
    ├── pages.py         media / system / workspaces
    └── styles.css
```

Design rules the code follows:

1. **Backends never import GTK.** They emit "something changed"; the UI decides
   what to redraw. This keeps them testable without a display server.
2. **Parse to data, then render.** `parsers.py` turns compositor and tool output
   into dataclasses; the UI never string-matches raw output.
3. **One failing source is not a crash.** Every external call is wrapped; a
   missing binary or a dead bus degrades one widget, nothing else.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'

pytest            # 42 tests, no display server needed
ruff check .
python3 -m waynotch --preview --debug
```

Media needs a player to talk to. If none is installed, the bundled mock publishes
a fake track over D-Bus:

```bash
python3 tools/fake_player.py assets/cover.png
```

## Status

`0.1.0` — the surface, animation, media, system and workspace pages work on
Hyprland/Wayland. Known gaps are tracked as issues; the notable ones are
notification interceptor (needs a D-Bus notification daemon slot), multi-monitor
placement beyond `monitor = -1`, and a proper AUR package.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Bug reports with a `waynotch --debug` log
and your `hyprctl version` are the fastest path to a fix.

## License

MIT — see [LICENSE](LICENSE).
