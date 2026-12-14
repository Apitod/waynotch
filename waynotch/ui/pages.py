"""Expanded control-centre pages: media, system, workspaces.

The card is intentionally boring code: build once, refresh on signal. Pages are
plain ``Gtk.Box`` trees in a ``Gtk.Stack`` so a future plugin API only has to
hand back a widget.
"""

from __future__ import annotations

import logging
import subprocess

from gi.repository import Gtk, Pango

from ..backends.mpris import local_art_path
from ..parsers import format_seconds, truncate, window_label

log = logging.getLogger(__name__)

PAGES = (
    ("media", "\u266a", "Media"),
    ("system", "\u2699", "System"),
    ("workspaces", "\u25a6", "Workspaces"),
)


def media_progress(player) -> tuple[float, str, str]:
    """Return ``(fraction, elapsed_text, total_text)`` for a player."""
    if player is None or not getattr(player, "length_us", 0):
        return (0.0, "0:00", "0:00")
    position = player.position_us()
    length = player.length_us
    return (
        max(0.0, min(1.0, position / length)),
        format_seconds(position / 1_000_000),
        format_seconds(length / 1_000_000),
    )


def spawn_detached(cmd: list[str]) -> None:
    """Run a one-shot helper (lock, suspend, ...) without blocking the UI."""
    try:
        subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
    except OSError:
        log.debug("spawn failed: %s", cmd)


def _action_button(label: str, css: str, on_click) -> Gtk.Button:
    button = Gtk.Button(label=label)
    button.add_css_class(css)
    button.connect("clicked", lambda *_: on_click())
    return button


class Card(Gtk.Box):
    def __init__(self, cfg, mpris, system, hypr, on_collapse) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.cfg = cfg
        self.mpris = mpris
        self.system = system
        self.hypr = hypr
        self._on_collapse = on_collapse
        self._syncing = False
        self._window_cls = ""
        self._window_title = ""
        self._art_cache: str | None = None

        self.add_css_class("card")
        self.set_size_request(cfg.appearance.card_width, cfg.appearance.card_height)

        self.append(self._build_header())

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(160)
        self.stack.set_hexpand(True)
        self.stack.set_vexpand(True)
        self.stack.add_named(self._build_media_page(), "media")
        self.stack.add_named(self._build_system_page(), "system")
        self.stack.add_named(self._build_workspace_page(), "workspaces")
        self.append(self.stack)

        self.append(self._build_nav())
        self.refresh()

    # ------------------------------------------------------------------ #
    # Chrome
    # ------------------------------------------------------------------ #

    def _build_header(self) -> Gtk.Box:
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("card-header")

        self.title_label = Gtk.Label(label="waynotch")
        self.title_label.add_css_class("card-title")
        self.title_label.set_hexpand(True)
        self.title_label.set_xalign(0.0)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)

        close = Gtk.Button(label="\u2715")
        close.add_css_class("card-close")
        close.connect("clicked", lambda *_: self._on_collapse())

        header.append(self.title_label)
        header.append(close)
        return header

    def _build_nav(self) -> Gtk.Box:
        nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        nav.add_css_class("card-nav")
        nav.set_halign(Gtk.Align.CENTER)
        self._nav_buttons: dict[str, Gtk.Button] = {}
        for name, glyph, tooltip in PAGES:
            button = Gtk.Button(label=glyph)
            button.add_css_class("nav-btn")
            button.set_tooltip_text(tooltip)
            button.connect(
                "clicked", lambda _b, page=name: self._show_page(page)
            )
            nav.append(button)
            self._nav_buttons[name] = button
        self._show_page("media")
        return nav

    def _show_page(self, name: str) -> None:
        self.stack.set_visible_child_name(name)
        for page, button in self._nav_buttons.items():
            if page == name:
                button.add_css_class("active")
            else:
                button.remove_css_class("active")

    # ------------------------------------------------------------------ #
    # Media page
    # ------------------------------------------------------------------ #

    def _build_media_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("page")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.art = Gtk.Image()
        self.art.set_size_request(56, 56)
        self.art.add_css_class("art")
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.media_title = Gtk.Label(label="Nothing playing")
        self.media_title.add_css_class("media-title")
        self.media_title.set_xalign(0.0)
        self.media_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.media_title.set_max_width_chars(26)
        self.media_artist = Gtk.Label(label="")
        self.media_artist.add_css_class("media-artist")
        self.media_artist.set_xalign(0.0)
        self.media_artist.set_ellipsize(Pango.EllipsizeMode.END)
        self.media_artist.set_max_width_chars(28)
        info.append(self.media_title)
        info.append(self.media_artist)
        top.append(self.art)
        top.append(info)
        box.append(top)

        self.progress = Gtk.ProgressBar()
        self.progress.add_css_class("media-progress")
        self.progress.set_show_text(False)
        box.append(self.progress)

        times = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.time_left = Gtk.Label(label="0:00")
        self.time_left.add_css_class("media-time")
        self.time_left.set_xalign(0.0)
        self.time_left.set_hexpand(True)
        self.time_total = Gtk.Label(label="0:00")
        self.time_total.add_css_class("media-time")
        self.time_total.set_xalign(1.0)
        times.append(self.time_left)
        times.append(self.time_total)
        box.append(times)

        transport = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        transport.set_halign(Gtk.Align.CENTER)
        transport.append(_action_button("\u23ee", "transport", self.mpris.previous))
        self.play_button = _action_button("\u25b6", "transport-primary", self.mpris.play_pause)
        transport.append(self.play_button)
        transport.append(_action_button("\u23ed", "transport", self.mpris.next))
        box.append(transport)

        seek = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        seek.set_halign(Gtk.Align.CENTER)
        seek.append(_action_button("\u2212 10s", "seek-btn", lambda: self.mpris.seek(-10_000_000)))
        seek.append(_action_button("+ 30s", "seek-btn", lambda: self.mpris.seek(30_000_000)))
        box.append(seek)
        return box

    # ------------------------------------------------------------------ #
    # System page
    # ------------------------------------------------------------------ #

    def _build_system_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("page")

        self.battery_row = Gtk.Label(label="Battery: n/a")
        self.battery_row.add_css_class("sys-row")
        self.battery_row.set_xalign(0.0)
        box.append(self.battery_row)

        vol_label = Gtk.Label(label="Volume")
        vol_label.add_css_class("sys-label")
        vol_label.set_xalign(0.0)
        box.append(vol_label)
        self.volume_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0.0, 1.0, 0.01
        )
        self.volume_scale.add_css_class("sys-slider")
        self.volume_scale.set_draw_value(False)
        self.volume_scale.connect("value-changed", self._on_volume_changed)
        box.append(self.volume_scale)

        bright_label = Gtk.Label(label="Brightness")
        bright_label.add_css_class("sys-label")
        bright_label.set_xalign(0.0)
        self.brightness_label = bright_label
        box.append(bright_label)
        self.brightness_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0.02, 1.0, 0.01
        )
        self.brightness_scale.add_css_class("sys-slider")
        self.brightness_scale.set_draw_value(False)
        self.brightness_scale.connect("value-changed", self._on_brightness_changed)
        box.append(self.brightness_scale)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.CENTER)
        actions.append(_action_button("Mute", "sys-btn", self.system.toggle_mute))
        actions.append(
            _action_button("Lock", "sys-btn", lambda: spawn_detached(["loginctl", "lock-session"]))
        )
        box.append(actions)
        return box

    def _on_volume_changed(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
        self.system.set_volume(scale.get_value())

    def _on_brightness_changed(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
        self.system.set_brightness(scale.get_value())

    # ------------------------------------------------------------------ #
    # Workspaces page
    # ------------------------------------------------------------------ #

    def _build_workspace_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("page")

        self.window_row = Gtk.Label(label="")
        self.window_row.add_css_class("sys-row")
        self.window_row.set_xalign(0.0)
        self.window_row.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(self.window_row)

        self.ws_grid = Gtk.FlowBox()
        self.ws_grid.set_selection_mode(Gtk.SelectionMode.NONE)
        self.ws_grid.set_max_children_per_line(5)
        self.ws_grid.set_min_children_per_line(2)
        self.ws_grid.set_row_spacing(6)
        self.ws_grid.set_column_spacing(6)
        self.ws_grid.add_css_class("ws-grid")
        box.append(self.ws_grid)

        self.ws_hint = Gtk.Label(label="Click a workspace to focus it")
        self.ws_hint.add_css_class("hint")
        box.append(self.ws_hint)
        return box

    def _rebuild_workspace_buttons(self, dots: list, active_id: int) -> None:
        child = self.ws_grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.ws_grid.remove(child)
            child = nxt

        for dot in dots:
            button = Gtk.Button(label=str(dot.id))
            button.add_css_class("ws-btn")
            if dot.id == active_id:
                button.add_css_class("active")
            elif dot.occupied:
                button.add_css_class("occupied")
            button.connect(
                "clicked", lambda _b, ws_id=dot.id: self.hypr.focus_workspace(ws_id)
            )
            self.ws_grid.append(button)

    # ------------------------------------------------------------------ #
    # Refresh
    # ------------------------------------------------------------------ #

    OWN_CLASS = "io.github.waynotch.Waynotch"

    def set_window(self, cls: str, title: str) -> None:
        self._window_cls = cls
        self._window_title = title
        label = window_label(cls, title, own_class=self.OWN_CLASS)
        self.window_row.set_label(truncate(label, 48))

    def refresh(self) -> None:
        self._refresh_media()
        self._refresh_system()

    def _refresh_media(self) -> None:
        player = getattr(self.mpris, "active", None)
        if player is None or not player.usable:
            self.media_title.set_label("Nothing playing")
            self.media_artist.set_label("")
            self.play_button.set_label("\u25b6")
            self.progress.set_fraction(0.0)
            self.time_left.set_label("0:00")
            self.time_total.set_label("0:00")
            self.art.clear()
            self._art_cache = None
            return

        self.media_title.set_label(truncate(player.title, 32))
        artist = truncate(player.artist or player.album, 34)
        self.media_artist.set_label(artist)
        self.play_button.set_label("\u23f8" if player.playing else "\u25b6")

        fraction, elapsed, total = media_progress(player)
        self.progress.set_fraction(fraction)
        self.time_left.set_label(elapsed)
        self.time_total.set_label(total)

        if player.art_url != self._art_cache:
            self._art_cache = player.art_url
            path = local_art_path(player.art_url)
            if path is not None:
                try:
                    self.art.set_from_file(str(path))
                except Exception:  # noqa: BLE001 - broken artwork must not crash
                    log.debug("cannot load artwork %s", path)
                    self.art.clear()
            else:
                self.art.clear()

    def _refresh_system(self) -> None:
        state = self.system.state
        self._syncing = True
        try:
            if state.has_battery:
                left = ""
                if not state.charging and state.battery_time_left > 0:
                    hours, rem = divmod(state.battery_time_left // 60, 60)
                    left = f" \u00b7 {hours}h {rem:02d}m left"
                elif state.charging:
                    left = " \u00b7 charging"
                self.battery_row.set_label(
                    f"Battery: {state.battery_percent:.0f}%{left}"
                )
            else:
                self.battery_row.set_label("Battery: not detected")

            self.volume_scale.set_value(state.volume)

            self.brightness_scale.set_sensitive(state.has_brightness)
            self.brightness_scale.set_value(state.brightness)
        finally:
            self._syncing = False

    def set_workspaces(self, dots: list, active_id: int) -> None:
        self._rebuild_workspace_buttons(dots, active_id)
