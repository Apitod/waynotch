"""MPRIS v2 media integration over the session bus.

Deliberately self-contained: no ``playerctl`` subprocess, no polling of
external binaries. A :class:`Gio.DBusProxy` is kept alive per player and we
react to ``g-properties-changed`` so the island updates the instant a track
changes.

Only local artwork (``file://``) is rendered. Remote ``http(s)`` artwork is
ignored on purpose so the island never blocks the UI thread on the network.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import unquote, urlparse

from gi.repository import Gio, GLib, GObject

log = logging.getLogger(__name__)

DBUS_NAME = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"
MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PROPS_IFACE = "org.freedesktop.DBus.Properties"

#: Players we prefer when several are running. Browser players are ranked
#: below native apps because they linger with stale metadata.
PREFERRED = (
    "spotify",
    "vlc",
    "mpv",
    "mpd",
    "audacious",
    "rhythmbox",
    "firefox",
    "chromium",
    "brave",
)


def local_art_path(url: str) -> Path | None:
    """Return a filesystem path for ``file://`` artwork URLs only."""
    if not url or not url.startswith("file://"):
        return None
    try:
        path = Path(unquote(urlparse(url).path))
    except (ValueError, OSError):
        return None
    return path if path.is_file() else None


class MprisPlayer(GObject.Object):
    """One discovered player."""

    __gsignals__ = {
        "updated": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "gone": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, bus: Gio.DBusConnection, name: str) -> None:
        super().__init__()
        self.bus = bus
        self.name = name
        self.proxy: Gio.DBusProxy | None = None
        # Public state mirrored into the UI.
        self.title = ""
        self.artist = ""
        self.album = ""
        self.art_url = ""
        self.status = "Stopped"
        self.length_us = 0
        self.track_id = "/org/mpris/MediaPlayer2/TrackList/NoTrack"
        self._build_proxy()

    # -- construction ------------------------------------------------------ #

    def _build_proxy(self) -> None:
        try:
            self.proxy = Gio.DBusProxy.new_sync(
                self.bus,
                Gio.DBusProxyFlags.DO_NOT_AUTO_START
                | Gio.DBusProxyFlags.DO_NOT_CONNECT_SIGNALS,
                None,
                self.name,
                MPRIS_PATH,
                PLAYER_IFACE,
                None,
            )
        except GLib.Error as exc:
            log.debug("proxy for %s failed: %s", self.name, exc)
            self.proxy = None
            return
        self.proxy.connect("g-properties-changed", self._on_properties_changed)
        self.refresh()

    # -- state ------------------------------------------------------------- #

    @property
    def playing(self) -> bool:
        return self.status == "Playing"

    @property
    def usable(self) -> bool:
        return self.proxy is not None and bool(self.title)

    def _get(self, key: str):
        if self.proxy is None:
            return None
        cached = self.proxy.get_cached_property(key)
        return cached.unpack() if cached is not None else None

    def refresh(self) -> None:
        """Re-read the properties we render and emit ``updated``."""
        if self.proxy is None:
            return
        status = self._get("PlaybackStatus")
        if isinstance(status, str):
            self.status = status

        meta = self._get("Metadata")
        if isinstance(meta, dict):
            self.title = _first(meta.get("xesam:title")) or ""
            artists = meta.get("xesam:artist")
            if isinstance(artists, (list, tuple)):
                self.artist = ", ".join(str(a) for a in artists)
            else:
                self.artist = str(artists or "")
            self.album = _first(meta.get("xesam:album")) or ""
            self.art_url = _first(meta.get("mpris:artUrl")) or ""
            try:
                self.length_us = int(_first(meta.get("mpris:length")) or 0)
            except (TypeError, ValueError):
                self.length_us = 0
            tid = meta.get("mpris:trackid")
            if isinstance(tid, str):
                self.track_id = tid
            elif hasattr(tid, "get_string"):
                self.track_id = tid.get_string() or self.track_id
        elif status is None and not self.title:
            self.emit("gone")
            return
        self.emit("updated")

    def _on_properties_changed(self, _proxy, changed, _invalidated) -> None:
        try:
            keys = set(changed.keys())
        except AttributeError:
            keys = set()
        if keys & {"PlaybackStatus", "Metadata"} or not keys:
            self.refresh()

    # -- transport --------------------------------------------------------- #

    def _call(self, method: str, params: GLib.Variant | None = None) -> bool:
        if self.proxy is None:
            return False
        try:
            self.proxy.call_sync(
                method, params, Gio.DBusCallFlags.NONE, 1500, None
            )
            return True
        except GLib.Error as exc:
            log.debug("%s.%s failed: %s", self.name, method, exc)
            return False

    def play_pause(self) -> None:
        self._call("PlayPause")

    def next(self) -> None:
        self._call("Next")

    def previous(self) -> None:
        self._call("Previous")

    def seek(self, offset_us: int) -> None:
        self._call("Seek", GLib.Variant("(x)", (int(offset_us),)))

    def set_position(self, position_us: int) -> None:
        self._call(
            "SetPosition",
            GLib.Variant("(ox)", (self.track_id, int(position_us))),
        )

    def position_us(self) -> int:
        value = self._get("Position")
        return int(value) if isinstance(value, (int, float)) else 0


def _first(value):
    """Unwrap D-Bus variants / singleton tuples down to a scalar."""
    while isinstance(value, tuple) and len(value) == 1:
        value = value[0]
    if hasattr(value, "unpack") and not isinstance(value, (str, int, float)):
        try:
            return value.unpack()
        except (TypeError, ValueError):
            return None
    return value


class MprisWatcher(GObject.Object):
    """Discovers players, exposes the active one, republishes its updates."""

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "list-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, bus: Gio.DBusConnection | None = None) -> None:
        super().__init__()
        try:
            self.bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            log.warning("no session bus, media disabled: %s", exc)
            self.bus = None
        self.players: dict[str, MprisPlayer] = {}
        self.active: MprisPlayer | None = None
        if self.bus is not None:
            self.bus.signal_subscribe(
                DBUS_NAME,
                DBUS_NAME,
                "NameOwnerChanged",
                DBUS_PATH,
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_name_owner_changed,
            )
            self.rescan()

    # -- discovery --------------------------------------------------------- #

    def _list_names(self) -> list[str]:
        if self.bus is None:
            return []
        try:
            reply = self.bus.call_sync(
                DBUS_NAME,
                DBUS_PATH,
                DBUS_NAME,
                "ListNames",
                None,
                GLib.VariantType.new("(as)"),
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
        except GLib.Error:
            return []
        names = reply.unpack()[0] if reply else []
        return [n for n in names if n.startswith(MPRIS_PREFIX)]

    def rescan(self) -> None:
        for name in self._list_names():
            self._add(name)
        for name in list(self.players):
            if name not in self._list_names():
                self._remove(name)
        self._pick_active()

    def _add(self, name: str) -> None:
        if name in self.players:
            return
        player = MprisPlayer(self.bus, name)
        if player.proxy is None:
            return
        player.connect("updated", self._on_player_updated)
        player.connect("gone", self._on_player_gone)
        self.players[name] = player
        self.emit("list-changed")

    def _remove(self, name: str) -> None:
        self.players.pop(name, None)
        self.emit("list-changed")

    def _rank(self, player: MprisPlayer) -> tuple[int, int]:
        tail = player.name[len(MPRIS_PREFIX):].lower()
        try:
            preference = PREFERRED.index(tail)
        except ValueError:
            preference = len(PREFERRED)
        return (0 if player.playing else 1, preference)

    def _pick_active(self) -> None:
        usable = [p for p in self.players.values() if p.usable]
        if not usable:
            if self.active is not None:
                self.active = None
                self.emit("changed")
            return
        best = sorted(usable, key=self._rank)[0]
        if best is not self.active:
            self.active = best
            self.emit("changed")

    # -- signals ----------------------------------------------------------- #

    def _on_name_owner_changed(self, _c, _s, _p, _i, _sig, params) -> None:
        try:
            name, _old, new = params.unpack()
        except (TypeError, ValueError):
            return
        if not str(name).startswith(MPRIS_PREFIX):
            return
        if new:
            self._add(name)
        else:
            self._remove(name)
        self._pick_active()

    def _on_player_updated(self, player: MprisPlayer) -> None:
        if player is self.active:
            self.emit("changed")
        elif player.playing:
            self._pick_active()

    def _on_player_gone(self, player: MprisPlayer) -> None:
        self._remove(player.name)
        self._pick_active()

    # -- passthrough ------------------------------------------------------- #

    def play_pause(self) -> None:
        if self.active:
            self.active.play_pause()

    def next(self) -> None:
        if self.active:
            self.active.next()

    def previous(self) -> None:
        if self.active:
            self.active.previous()

    def seek(self, offset_us: int) -> None:
        if self.active:
            self.active.seek(offset_us)
