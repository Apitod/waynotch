"""Wayland layer-shell surface setup with a graceful fallback.

On Wayland compositors that implement ``zwlr_layer_shell_v1`` (Hyprland, Sway,
river, KDE, …) the island becomes a real top-layer surface: no window
decoration, no taskbar entry, correct stacking above tiled windows.

When ``Gtk4LayerShell`` is not installed the caller gets ``False`` and can fall
back to a borderless window, which is what ``--preview`` uses and what makes
the app runnable on desktops that are not Wayland at all.
"""

from __future__ import annotations

import logging

import gi

log = logging.getLogger(__name__)


def layer_shell_available() -> bool:
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
    except ValueError:
        return False
    try:
        from gi.repository import Gtk4LayerShell  # noqa: F401
    except ImportError:
        return False
    return True


def setup_layer_surface(
    window,
    *,
    namespace: str = "waynotch",
    monitor=None,
    margin_top: int = 8,
    keyboard: str = "on-demand",
) -> bool:
    """Turn ``window`` into a top-anchored layer surface.

    Anchoring only to ``TOP`` makes the compositor centre the surface
    horizontally, which is exactly the notch behaviour we want: no manual
    x-offset maths, and the island stays centred when the surface resizes
    during the expand animation.

    Returns ``True`` when layer-shell was configured.
    """
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as LayerShell
    except (ValueError, ImportError):
        return False

    try:
        LayerShell.init_for_window(window)
        LayerShell.set_namespace(window, namespace)
        LayerShell.set_layer(window, LayerShell.Layer.TOP)
        LayerShell.set_anchor(window, LayerShell.Edge.TOP, True)
        LayerShell.set_margin(window, LayerShell.Edge.TOP, int(margin_top))
        # 0 = take no space from the workspace; -1 would reserve exclusive
        # space, which we explicitly do not want for a floating pill.
        LayerShell.set_exclusive_zone(window, 0)
        if monitor is not None:
            LayerShell.set_monitor(window, monitor)
        modes = {
            "none": LayerShell.KeyboardMode.NONE,
            "exclusive": LayerShell.KeyboardMode.EXCLUSIVE,
            "on-demand": LayerShell.KeyboardMode.ON_DEMAND,
        }
        LayerShell.set_keyboard_mode(
            window, modes.get(keyboard, LayerShell.KeyboardMode.ON_DEMAND)
        )
    except Exception:  # noqa: BLE001 - surface setup must never crash the app
        log.exception("layer-shell setup failed")
        return False
    return True
