"""The island surface: a micro pill that morphs into a control centre.

Rendering strategy
------------------
One widget tree, animated size. The pill and the card live in the same
``Gtk.Box``; expanding flips visibility and retargets two springs. Because the
surface is anchored to the top edge only (see :mod:`waynotch.surface`), the
compositor keeps it centred while the width animates - no manual x maths, no
per-frame IPC.

Frame pacing comes from ``Gtk.Widget.add_tick_callback`` which is driven by the
compositor's frame clock, so the animation matches the refresh rate instead of
a hardcoded timer.
"""

from __future__ import annotations

import logging

from gi.repository import Gdk, GLib, Gtk, Pango

from ..anim import Spring, Spring2D
from ..parsers import truncate
from .pages import Card

log = logging.getLogger(__name__)


class Island(Gtk.Box):
    def __init__(self, cfg, mpris, system, hypr) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.cfg = cfg
        self.mpris = mpris
        self.system = system
        self.hypr = hypr

        self.add_css_class("island")
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.START)

        self.springs = Spring2D(
            width=Spring(
                stiffness=cfg.behaviour.spring_stiffness,
                damping=cfg.behaviour.spring_damping,
                pos=float(cfg.appearance.capsule_width),
                target=float(cfg.appearance.capsule_width),
            ),
            height=Spring(
                stiffness=cfg.behaviour.spring_stiffness,
                damping=cfg.behaviour.spring_damping,
                pos=float(cfg.appearance.capsule_height),
                target=float(cfg.appearance.capsule_height),
            ),
        )

        self.expanded = False
        self._tick_id: int | None = None
        self._last_frame_us: int | None = None
        self._expand_timer: int | None = None
        self._collapse_timer: int | None = None
        self._pointer_inside = False
        self._workspace_id = 1
        self._dots: list = []

        self.capsule = self._build_capsule()
        self.card = Card(cfg, mpris, system, hypr, on_collapse=self.collapse)
        self.card.set_visible(False)
        self.append(self.capsule)
        self.append(self.card)

        self._apply_geometry(snap=True)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_pointer_enter)
        motion.connect("leave", self._on_pointer_leave)
        self.add_controller(motion)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        GLib.timeout_add(1000, self._on_second)
        self.refresh_media()
        self.refresh_system()
        self.refresh_workspaces()

    # ------------------------------------------------------------------ #
    # Construction
    # ------------------------------------------------------------------ #

    def _build_capsule(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.add_css_class("capsule")
        box.set_size_request(-1, self.cfg.appearance.capsule_height)

        self.ws_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        self.ws_box.set_valign(Gtk.Align.CENTER)
        self.ws_box.add_css_class("ws-box")

        self.pill_label = Gtk.Label(label="")
        self.pill_label.set_ellipsize(Pango.EllipsizeMode.END)
        # A fixed character budget keeps the capsule from growing to the width
        # of a long track title; the label ellipsises instead.
        self.pill_label.set_width_chars(11)
        self.pill_label.set_max_width_chars(11)
        self.pill_label.set_hexpand(True)
        self.pill_label.add_css_class("pill-label")

        self.battery_label = Gtk.Label(label="")
        self.battery_label.add_css_class("pill-battery")

        if self.cfg.modules.workspaces:
            box.append(self.ws_box)
        box.append(self.pill_label)
        if self.cfg.modules.battery:
            box.append(self.battery_label)
        return box

    # ------------------------------------------------------------------ #
    # Geometry / animation
    # ------------------------------------------------------------------ #

    def _target_size(self) -> tuple[int, int]:
        a = self.cfg.appearance
        if self.expanded:
            return (a.card_width, a.card_height)
        return (a.capsule_width, a.capsule_height)

    def _apply_geometry(self, *, snap: bool = False) -> None:
        width, height = self._target_size()
        if snap or not self.cfg.behaviour.animate:
            self.springs.retarget(width, height, snap=True)
            self.set_size_request(width, height)
            return
        self.springs.retarget(width, height)
        self._start_tick()

    def _start_tick(self) -> None:
        if self._tick_id is None:
            self._last_frame_us = None
            self._tick_id = self.add_tick_callback(self._on_tick)

    def _on_tick(self, _widget, frame_clock) -> bool:
        now = frame_clock.get_frame_time()
        previous = self._last_frame_us
        dt = 1.0 / 60.0 if previous is None else (now - previous) / 1_000_000.0
        self._last_frame_us = now

        width, height = self.springs.step(dt)
        self.set_size_request(max(1, width), max(1, height))

        if self.springs.settled:
            self._tick_id = None
            return False
        return True

    # ------------------------------------------------------------------ #
    # Expand / collapse
    # ------------------------------------------------------------------ #

    def expand(self) -> None:
        if self.expanded:
            return
        self.expanded = True
        self.capsule.set_visible(False)
        self.card.set_visible(True)
        self.card.refresh()
        self._apply_geometry()

    def collapse(self) -> None:
        if not self.expanded:
            return
        self.expanded = False
        self.card.set_visible(False)
        self.capsule.set_visible(True)
        self.refresh_media()
        self._apply_geometry()

    def toggle(self) -> None:
        self.collapse() if self.expanded else self.expand()

    # ------------------------------------------------------------------ #
    # Pointer
    # ------------------------------------------------------------------ #

    def _on_pointer_enter(self, *_args) -> None:
        self._pointer_inside = True
        if self._collapse_timer is not None:
            GLib.source_remove(self._collapse_timer)
            self._collapse_timer = None
        if self._expand_timer is None and not self.expanded:
            self._expand_timer = GLib.timeout_add(
                self.cfg.behaviour.hover_delay_ms, self._delayed_expand
            )

    def _delayed_expand(self) -> bool:
        self._expand_timer = None
        self.expand()
        return False

    def _on_pointer_leave(self, *_args) -> None:
        self._pointer_inside = False
        # Resizing a surface under Wayland can emit a spurious leave/enter
        # pair, which would make the card snap shut the instant it opens.
        # Verify against the real pointer position before arming the timer.
        if self._pointer_over_self():
            self._pointer_inside = True
            return
        if self._expand_timer is not None:
            GLib.source_remove(self._expand_timer)
            self._expand_timer = None
        if self._collapse_timer is None:
            self._collapse_timer = GLib.timeout_add(
                self.cfg.behaviour.collapse_delay_ms, self._delayed_collapse
            )

    def _delayed_collapse(self) -> bool:
        self._collapse_timer = None
        if self._pointer_inside or self._pointer_over_self():
            return False
        self.collapse()
        return False

    def _pointer_over_self(self) -> bool:
        """Ask the seat where the pointer really is.

        Cheaper and more reliable than trusting a single leave event, which
        Wayland may deliver while a surface is being resized.
        """
        try:
            native = self.get_native()
            surface = native.get_surface() if native is not None else None
            display = self.get_display()
            seat = display.get_default_seat() if display is not None else None
            pointer = seat.get_pointer() if seat is not None else None
            if surface is None or pointer is None:
                return False
            ok, x, y = surface.get_device_position(pointer)
            if not ok:
                return False
            return 0 <= x <= self.get_width() and 0 <= y <= self.get_height()
        except (AttributeError, TypeError, RuntimeError):
            return False

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape and self.expanded:
            self.collapse()
            return True
        return False

    # ------------------------------------------------------------------ #
    # Updates
    # ------------------------------------------------------------------ #

    def _on_second(self) -> bool:
        if not self.expanded:
            self.refresh_media()
            self.refresh_system()
        return True

    def refresh_media(self) -> None:
        if self.expanded:
            self.card.refresh()
            return
        player = getattr(self.mpris, "active", None)
        if self.cfg.modules.media and player is not None and player.usable:
            icon = "\u25b6" if player.playing else "\u23f8"
            text = f"{icon} {truncate(player.title, 11)}"
        else:
            text = GLib.DateTime.new_now_local().format("%H:%M")
        self.pill_label.set_label(text)

    def refresh_system(self) -> None:
        state = self.system.state
        if self.cfg.modules.battery and state.has_battery:
            self.battery_label.set_label(f"{state.battery_percent:.0f}%")
            for css in ("normal", "low", "critical", "charging"):
                self.battery_label.remove_css_class(css)
            self.battery_label.add_css_class(state.battery_state)
        else:
            self.battery_label.set_label("")
        if self.expanded:
            self.card.refresh()

    def refresh_workspaces(self) -> None:
        if not self.cfg.modules.workspaces:
            return
        child = self.ws_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.ws_box.remove(child)
            child = nxt
        for dot in self._dots[:6]:
            label = Gtk.Label(label=str(dot.id))
            label.add_css_class("ws-dot")
            if dot.active:
                label.add_css_class("active")
            elif dot.occupied:
                label.add_css_class("occupied")
            self.ws_box.append(label)
        self.ws_box.set_visible(bool(self._dots))
        if self.expanded:
            self.card.refresh()

    def set_workspaces(self, dots: list, active_id: int) -> None:
        self._dots = dots
        self._workspace_id = active_id
        self.refresh_workspaces()
        self.card.set_workspaces(dots, active_id)

    def set_active_window(self, cls: str, title: str) -> None:
        self.card.set_window(cls, title)
