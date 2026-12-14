"""Application entry point: wiring, CLI, and the Wayland surface lifecycle."""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import signal
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import __version__  # noqa: E402
from .backends.hyprland import HyprlandIPC  # noqa: E402
from .backends.mpris import MprisWatcher  # noqa: E402
from .backends.system import SystemMonitor  # noqa: E402
from .config import Config, default_config_text, load_config  # noqa: E402
from .parsers import (  # noqa: E402
    mark_active,
    parse_activewindow,
    parse_event_line,
    workspace_dots,  # noqa: E402
)
from .surface import setup_layer_surface  # noqa: E402
from .ui.island import Island  # noqa: E402

log = logging.getLogger("waynotch")

APP_ID = "io.github.waynotch.Waynotch"
CSS_PATH = Path(__file__).parent / "ui" / "styles.css"


def pidfile_path() -> Path:
    """Where the running instance advertises its PID for ``--toggle``."""
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(base) / "waynotch.pid"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def install_css(display: Gdk.Display) -> None:
    """Load the stylesheet, tolerating both GTK 4.12+ and older APIs."""
    provider = Gtk.CssProvider()
    try:
        css = CSS_PATH.read_text(encoding="utf-8")
    except OSError:
        log.warning("stylesheet missing at %s", CSS_PATH)
        return
    try:
        provider.load_from_string(css)
    except (AttributeError, TypeError):
        provider.load_from_data(css.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def monitor_for(display: Gdk.Display, index: int) -> Gdk.Monitor | None:
    """Pick a monitor by index; ``-1`` means "let the compositor decide"."""
    if index < 0:
        return None
    monitors = display.get_monitors()
    if index >= monitors.get_n_items():
        return None
    item = monitors.get_item(index)
    return item if isinstance(item, Gdk.Monitor) else None


def spawn_detached(cmd: list[str]) -> None:
    """Launch a helper command without blocking the UI."""
    try:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        log.debug("spawn failed: %s", cmd)


# --------------------------------------------------------------------------- #
# Application
# --------------------------------------------------------------------------- #


class WaynotchApp(Gtk.Application):
    def __init__(self, cfg: Config, *, force_preview: bool = False) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.cfg = cfg
        self.force_preview = force_preview
        self.window: Gtk.Window | None = None
        self.island: Island | None = None
        self.hypr = HyprlandIPC()
        self.mpris: MprisWatcher | None = None
        self.system: SystemMonitor | None = None
        self._dots: list = []
        self._active_ws = 1

    # -- lifecycle --------------------------------------------------------- #

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        display = Gdk.Display.get_default()
        if display is not None:
            install_css(display)

    def do_activate(self) -> None:
        if self.window is not None:
            self.window.present()
            return

        self.mpris = MprisWatcher()
        self.mpris.connect("changed", lambda *_: self._on_media_changed())
        self.system = SystemMonitor()
        self.system.connect("changed", lambda *_: self._on_system_changed())

        self.window = Gtk.Window(application=self)
        self.window.set_title("waynotch")
        self.window.set_decorated(False)
        self.window.set_resizable(False)
        self.window.add_css_class("notch-window")

        self.island = Island(self.cfg, self.mpris, self.system, self.hypr)
        self.window.set_child(self.island)

        display = Gdk.Display.get_default()
        layered = False
        if display is not None and not self.force_preview:
            layered = setup_layer_surface(
                self.window,
                monitor=monitor_for(display, self.cfg.appearance.monitor),
                margin_top=self.cfg.appearance.margin_top,
            )
        if not layered:
            log.info("layer-shell unavailable, running as a plain window")

        self.window.present()
        self._write_pidfile()
        self._prime_hyprland()
        if self.hypr.start(lambda line: GLib.idle_add(self._on_hypr_line, line)):
            log.debug("listening for Hyprland events")

        GLib.timeout_add(3000, self._poll_system)
        GLib.timeout_add(15000, self._rescan_players)

    def _poll_system(self) -> bool:
        if self.system is not None:
            self.system.poll()
        return True

    def _rescan_players(self) -> bool:
        if self.mpris is not None:
            self.mpris.rescan()
        return True

    def _write_pidfile(self) -> None:
        try:
            pidfile_path().write_text(str(os.getpid()))
        except OSError:
            log.debug("cannot write pidfile")

    def _clear_pidfile(self) -> None:
        with contextlib.suppress(OSError):
            pidfile_path().unlink(missing_ok=True)

    def toggle(self) -> None:
        if self.island is not None:
            self.island.toggle()

    def quit(self) -> None:  # keep the name explicit for signal handlers
        self._clear_pidfile()
        if self.hypr is not None:
            self.hypr.stop()
        Gtk.Application.quit(self)

    # -- Hyprland ---------------------------------------------------------- #

    def _prime_hyprland(self) -> None:
        raw = self.hypr.json("workspaces")
        if raw:
            self._dots = workspace_dots(raw)
        active = self.hypr.json("activeworkspace")
        try:
            self._active_ws = int(json.loads(active).get("id", 1))
        except (json.JSONDecodeError, TypeError, ValueError):
            self._active_ws = 1
        self._dots = mark_active(self._dots, self._active_ws)
        if self.island is not None:
            self.island.set_workspaces(self._dots, self._active_ws)

        window = self.hypr.json("activewindow")
        try:
            payload = json.loads(window)
            self._on_active_window(payload.get("class", ""), payload.get("title", ""))
        except (json.JSONDecodeError, TypeError):
            pass

    def _on_hypr_line(self, line: str) -> bool:
        event = parse_event_line(line)
        if event is None:
            return False

        if event.name in {"workspace", "workspacev2"}:
            token = event.fields[-1] if event.fields else ""
            try:
                self._active_ws = int(token)
            except ValueError:
                self._active_ws = self._active_ws
            self._dots = mark_active(self._dots, self._active_ws)
            self._push_workspaces()
        elif event.name in {"activewindow", "activewindowv2"}:
            cls, title = parse_activewindow(event)
            self._on_active_window(cls, title)
        elif event.name in {"openwindow", "closewindow", "movewindow"}:
            raw = self.hypr.json("workspaces")
            if raw:
                self._dots = mark_active(workspace_dots(raw), self._active_ws)
                self._push_workspaces()
        return False

    def _push_workspaces(self) -> None:
        if self.island is None:
            return
        self.island.set_workspaces(self._dots, self._active_ws)
        if self.island.card is not None:
            self.island.card.set_workspaces(self._dots, self._active_ws)

    def _on_active_window(self, cls: str, title: str) -> None:
        if self.island is not None:
            self.island.set_active_window(cls, title)

    # -- backend signals --------------------------------------------------- #

    def _on_media_changed(self) -> None:
        if self.island is not None:
            self.island.refresh_media()

    def _on_system_changed(self) -> None:
        if self.island is not None:
            self.island.refresh_system()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="waynotch",
        description="Native Dynamic Island HUD for Wayland compositors.",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="run as a normal window (no layer-surface); useful for development",
    )
    parser.add_argument(
        "--no-anim", action="store_true", help="disable morph animations"
    )
    parser.add_argument(
        "--toggle",
        action="store_true",
        help="toggle the island of an already running instance and exit",
    )
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="print the default configuration and exit",
    )
    parser.add_argument("--debug", action="store_true", help="verbose logging")
    parser.add_argument("--version", action="version", version=f"waynotch {__version__}")
    return parser


def _signal_running_instance() -> int:
    """Ask the running instance to toggle. Returns a shell-friendly status."""
    try:
        pid = int(pidfile_path().read_text().strip())
    except (OSError, ValueError):
        print("waynotch: no running instance", file=sys.stderr)
        return 1
    try:
        os.kill(pid, signal.SIGUSR1)
    except ProcessLookupError:
        print("waynotch: stale pidfile", file=sys.stderr)
        return 1
    except PermissionError:
        print("waynotch: not permitted to signal the running instance", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.print_config:
        print(default_config_text(), end="")
        return 0

    if args.toggle:
        return _signal_running_instance()

    cfg = load_config()
    if args.no_anim:
        cfg.behaviour.animate = False

    app = WaynotchApp(cfg, force_preview=args.preview)

    def _on_sigint(_signum, _frame):
        app.quit()

    def _on_sigusr1(_signum, _frame):
        # Signal handlers run on the main thread here, but stay defensive and
        # marshal through the idle queue anyway.
        GLib.idle_add(lambda: app.toggle() or False)

    signal.signal(signal.SIGINT, _on_sigint)
    signal.signal(signal.SIGTERM, _on_sigint)
    signal.signal(signal.SIGUSR1, _on_sigusr1)

    return app.run([sys.argv[0]])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
