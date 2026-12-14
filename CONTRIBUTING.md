# Contributing to waynotch

Thanks for taking the time. This is a small project with a short review loop:
expect a response within a few days, and expect review comments about tests.

## Quick start

```bash
git clone https://github.com/waynotch/waynotch.git
cd waynotch
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest
ruff check .
python3 -m waynotch --preview --debug
```

`--preview` renders the exact same widget tree as a normal window, so you can
develop on X11, in a nested compositor, or over SSH with a forwarded display.

## Ground rules

1. **Keep backends GTK-free.** `parsers.py`, `config.py`, `anim.py` and
   `backends/hyprland.py` must stay importable without PyGObject — that is what
   keeps CI headless.
2. **Data first, then render.** Anything parsed from a compositor or CLI belongs
   in `parsers.py` as a dataclass, with a test.
3. **Never let one subsystem crash the app.** Wrap external calls; degrade a
   widget instead of raising.
4. **No new runtime dependencies** without discussion in an issue first. The
   point of the project is a thin footprint.

## What needs help

- AUR packaging (`PKGBUILD`) and a Nix flake
- Multi-monitor placement (`monitor = 1`, hotplug handling)
- Notification interceptor via `org.freedesktop.Notifications`
- Sway/niri support (IPC adapters behind the same dataclasses)
- Screenshots of other setups for the README

## Pull requests

- One logical change per PR.
- Add or update tests for parser/animator changes.
- Run `ruff check .` and `pytest` before pushing; CI runs both on 3.11 and 3.12.
- If you change the UI, include a screenshot in the PR description.

## Reporting bugs

Include:

```
waynotch --version
hyprctl version
echo $XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP
waynotch --debug   # last 30 lines
```

## Code of conduct

Be decent. Technical disagreement is welcome, personal attacks are not.
