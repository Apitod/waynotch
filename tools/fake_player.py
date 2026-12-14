#!/usr/bin/env python3
"""Mock MPRIS player for development and screenshots.

Owns ``org.mpris.MediaPlayer2.waynotch.test`` on the session bus and publishes
one playing track with local artwork, so the island's media page can be
exercised without installing a real player.

Usage:
    python3 tools/fake_player.py [path/to/cover.png]
"""

from __future__ import annotations

import contextlib
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

BUS_NAME = "org.mpris.MediaPlayer2.waynotchtest"
OBJECT_PATH = "/org/mpris/MediaPlayer2"

XML = """
<node>
  <interface name="org.mpris.MediaPlayer2">
    <property name="Identity" type="s" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="PlayPause"/>
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Seek"><arg direction="in" type="x" name="Offset"/></method>
    <method name="SetPosition">
      <arg direction="in" type="o" name="TrackId"/>
      <arg direction="in" type="x" name="Position"/>
    </method>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Position" type="x" access="read"/>
  </interface>
</node>
"""

TRACK_ID = "/org/mpris/MediaPlayer2/TrackList/waynotch1"


class FakePlayer:
    def __init__(self, art_path: str = "") -> None:
        self.playing = True
        self.position = 42_000_000
        self.length = 214_000_000
        self.art_path = art_path
        self.connection = None
        self.registration_id = 0

    def metadata(self) -> GLib.Variant:
        art = f"file://{self.art_path}" if self.art_path else ""
        return GLib.Variant(
            "a{sv}",
            {
                "mpris:trackid": GLib.Variant("o", TRACK_ID),
                "mpris:length": GLib.Variant("x", self.length),
                "mpris:artUrl": GLib.Variant("s", art),
                "xesam:title": GLib.Variant("s", "Nothing Is Real"),
                "xesam:artist": GLib.Variant("as", ["Waynotch Test Signal"]),
                "xesam:album": GLib.Variant("s", "Signals"),
            },
        )

    # -- property getters -------------------------------------------------- #

    def on_get_property(self, _conn, _sender, _path, _iface, prop) -> GLib.Variant | None:
        if prop == "PlaybackStatus":
            return GLib.Variant("s", "Playing" if self.playing else "Paused")
        if prop == "Metadata":
            return self.metadata()
        if prop == "Position":
            return GLib.Variant("x", self.position)
        if prop == "Identity":
            return GLib.Variant("s", "waynotch test player")
        return None

    # -- methods ----------------------------------------------------------- #

    def on_method(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == "PlayPause":
            self.playing = not self.playing
            self.notify("PlaybackStatus")
        elif method in {"Next", "Previous"}:
            self.position = 0
        elif method == "Seek" and params is not None:
            self.position = max(0, self.position + params.unpack()[0])
        elif method == "SetPosition" and params is not None:
            self.position = params.unpack()[1]
        invocation.return_value(None)

    def notify(self, prop: str) -> None:
        if prop == "PlaybackStatus":
            value = GLib.Variant("s", "Playing" if self.playing else "Paused")
        elif prop == "Metadata":
            value = self.metadata()
        else:
            value = GLib.Variant("x", self.position)
        self.connection.emit_signal(
            None,
            OBJECT_PATH,
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            GLib.Variant("(sa{sv}as)", ("org.mpris.MediaPlayer2.Player", {prop: value}, [])),
        )

    # -- lifecycle --------------------------------------------------------- #

    def start(self) -> bool:
        self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.registration_id = self.connection.register_object(
            OBJECT_PATH,
            node.interfaces[1],
            self.on_method,
            self.on_get_property,
            None,
        )
        # Interface 0 is the root MPRIS interface; register it too so clients
        # that probe Identity do not get an error.
        self.connection.register_object(OBJECT_PATH, node.interfaces[0], None, self.on_get_property, None)

        return Gio.bus_own_name_on_connection(
            self.connection,
            BUS_NAME,
            Gio.BusNameOwnerFlags.NONE,
            None,
            None,
        ) is not None


def main() -> int:
    art = sys.argv[1] if len(sys.argv) > 1 else ""
    player = FakePlayer(art)
    if not player.start():
        print("failed to own bus name", file=sys.stderr)
        return 1
    print(f"fake player running as {BUS_NAME}", flush=True)
    loop = GLib.MainLoop()
    with contextlib.suppress(KeyboardInterrupt):
        loop.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
