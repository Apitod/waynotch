"""System state: battery (UPower), volume (PipeWire/Pulse), brightness (sysfs).

All three sources are optional. Each getter returns a neutral value when its
backend is missing so the island renders a consistent layout on machines
without a battery, without PipeWire, or without a backlight.
"""

from __future__ import annotations

import glob
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

from gi.repository import Gio, GLib, GObject

from ..parsers import battery_state, brightness_fraction, parse_wpctl_volume

log = logging.getLogger(__name__)

UPOWER_NAME = "org.freedesktop.UPower"
UPOWER_PATH = "/org/freedesktop/UPower"
UPOWER_DEVICE = "/org/freedesktop/UPower/devices/DisplayDevice"
BATTERY_TYPE = 2  # UPower Device.Type for batteries

VOLUME_CACHE_FILE = Path.home() / ".cache" / "waynotch" / "volume"


@dataclass
class SystemState:
    battery_percent: float = 0.0
    battery_time_left: int = 0
    battery_state: str = "normal"
    charging: bool = False
    has_battery: bool = False
    volume: float = 0.0
    muted: bool = False
    brightness: float = 0.0
    has_brightness: bool = False


def run(cmd: list[str], timeout: float = 0.8) -> str:
    """Run a short command, returning ``""`` on any failure."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def find_backlight() -> tuple[Path, Path] | None:
    """Return ``(brightness, max_brightness)`` paths for the first backlight."""
    for base in sorted(glob.glob("/sys/class/backlight/*")):
        brightness = Path(base) / "brightness"
        maximum = Path(base) / "max_brightness"
        if brightness.exists() and maximum.exists():
            return (brightness, maximum)
    return None


class SystemMonitor(GObject.Object):
    """Polls the cheap sources; reacts to UPower signals for the rest."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, bus: Gio.DBusConnection | None = None) -> None:
        super().__init__()
        self.state = SystemState()
        self._bus = bus
        self._upower: Gio.DBusProxy | None = None
        self._backlight = find_backlight()
        self.state.has_brightness = self._backlight is not None
        self._battery_proxy: Gio.DBusProxy | None = None
        self._battery_path: str | None = None
        self._setup_upower()
        self.poll()

    # -- UPower ------------------------------------------------------------ #

    def _setup_upower(self) -> None:
        try:
            bus = self._bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            return
        try:
            self._upower = Gio.DBusProxy.new_sync(
                bus,
                Gio.DBusProxyFlags.DO_NOT_AUTO_START,
                None,
                UPOWER_NAME,
                UPOWER_PATH,
                "org.freedesktop.UPower",
                None,
            )
        except GLib.Error:
            self._upower = None
            return
        path = self._pick_battery_path(bus)
        targets = [UPOWER_DEVICE] + ([path] if path else [])
        for target in targets:
            try:
                bus.signal_subscribe(
                    UPOWER_NAME,
                    "org.freedesktop.DBus.Properties",
                    "PropertiesChanged",
                    target,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    self._on_upower_signal,
                )
            except GLib.Error:
                log.debug("cannot subscribe to UPower signals on %s", target)

    def _pick_battery_path(self, bus: Gio.DBusConnection) -> str | None:
        """Find the real battery device path.

        ``DisplayDevice`` reports 0% on some firmware (and no battery at all on
        desktops), so we enumerate devices and prefer a genuine ``Type == 2``
        battery, falling back to DisplayDevice only when nothing else exists.
        """
        try:
            reply = bus.call_sync(
                UPOWER_NAME,
                UPOWER_PATH,
                UPOWER_NAME,
                "EnumerateDevices",
                None,
                GLib.VariantType.new("(ao)"),
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
        except GLib.Error as exc:
            log.debug("EnumerateDevices failed: %s", exc)
            return None
        paths = reply.unpack()[0] if reply else []
        fallback = None
        for path in paths:
            try:
                proxy = Gio.DBusProxy.new_sync(
                    bus,
                    Gio.DBusProxyFlags.DO_NOT_AUTO_START,
                    None,
                    UPOWER_NAME,
                    path,
                    "org.freedesktop.UPower.Device",
                    None,
                )
            except GLib.Error:
                continue
            raw_type = proxy.get_cached_property("Type")
            raw_present = proxy.get_cached_property("IsPresent")
            present = bool(raw_present.unpack()) if raw_present is not None else False
            if path.endswith("DisplayDevice"):
                fallback = path
                continue
            if raw_type is not None and int(raw_type.unpack()) == BATTERY_TYPE and present:
                self._battery_proxy = proxy
                self._battery_path = path
                return path
        return fallback

    def _on_upower_signal(self, *_args) -> None:
        self.poll()

    def _read_battery(self) -> None:
        source = self._battery_proxy or self._upower
        if source is None:
            return
        try:
            percent = source.get_cached_property("Percentage")
            state = source.get_cached_property("State")
            time_left = source.get_cached_property("TimeToEmpty")
            present = source.get_cached_property("IsPresent")
        except GLib.Error:
            return
        if present is not None and not present.unpack():
            self.state.has_battery = False
            return
        self.state.has_battery = True
        if percent is not None:
            self.state.battery_percent = float(percent.unpack())
        raw_state = int(state.unpack()) if state is not None else 2
        self.state.battery_state, self.state.charging = battery_state(
            self.state.battery_percent, raw_state
        )
        if time_left is not None:
            self.state.battery_time_left = int(time_left.unpack())

    # -- volume / brightness ----------------------------------------------- #

    def _read_volume(self) -> None:
        out = run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        if out:
            self.state.volume, self.state.muted = parse_wpctl_volume(out)
            return
        out = run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
        if out:
            self.state.volume, self.state.muted = parse_wpctl_volume(out)
            if self.state.muted:
                mute = run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
                self.state.muted = "yes" in mute.lower()

    def _read_brightness(self) -> None:
        if not self._backlight:
            self.state.has_brightness = False
            return
        current, maximum = self._backlight
        try:
            raw = int(current.read_text().strip())
            top = int(maximum.read_text().strip())
        except (OSError, ValueError):
            self.state.has_brightness = False
            return
        self.state.brightness = brightness_fraction(raw, top)

    # -- API --------------------------------------------------------------- #

    def poll(self) -> None:
        self._read_battery()
        self._read_volume()
        self._read_brightness()
        self.emit("changed")

    def set_volume(self, fraction: float) -> None:
        value = max(0.0, min(1.0, fraction))
        run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{value:.2f}"])
        self.state.volume = value
        if value > 0:
            self.state.muted = False
        self.emit("changed")

    def toggle_mute(self) -> None:
        run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
        self.poll()

    def set_brightness(self, fraction: float) -> None:
        value = max(0.02, min(1.0, fraction))
        wrote = run(["brightnessctl", "set", f"{int(value * 100)}%"])
        if not wrote and self._backlight:
            # Fall back to writing sysfs directly; works when the udev rule
            # grants the ``video`` group write access.
            current, maximum = self._backlight
            try:
                top = int(maximum.read_text().strip())
                current.write_text(str(int(value * top)))
            except (OSError, ValueError):
                log.debug("sysfs brightness write failed")
        self.state.brightness = value
        self.emit("changed")
