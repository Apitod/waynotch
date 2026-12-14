"""Hyprland IPC client (socket based, no external binaries required).

Two sockets matter:

* ``$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket.sock``  -> commands
* ``.../.socket2.sock``                                               -> events

This module deliberately avoids importing GTK. The event reader runs on a
plain thread and hands raw lines to a callback; the UI decides how to get back
onto the main loop (``GLib.idle_add``).
"""

from __future__ import annotations

import contextlib
import logging
import os
import socket
import threading
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 2.0

#: Sentinel so ``HyprlandIPC(None, None)`` means "no sockets" while
#: ``HyprlandIPC()`` means "discover from the environment".
_UNSET: object = object()


def socket_paths(
    runtime_dir: str | None = None, instance: str | None = None
) -> tuple[Path | None, Path | None]:
    """Resolve ``(command_socket, event_socket)`` from the environment.

    Returns ``(None, None)`` when not running inside Hyprland, so callers can
    degrade to "no compositor integration" instead of crashing.
    """
    runtime = runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or ""
    signature = instance or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or ""
    if not runtime or not signature:
        return (None, None)
    base = Path(runtime) / "hypr" / signature
    cmd = base / ".socket.sock"
    evt = base / ".socket2.sock"
    if not cmd.exists():
        return (None, None)
    return (cmd, evt if evt.exists() else None)


class HyprlandIPC:
    """Thin, resilient wrapper around the Hyprland sockets."""

    def __init__(
        self,
        command_socket: Path | None | object = _UNSET,
        event_socket: Path | None | object = _UNSET,
        *,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if command_socket is _UNSET and event_socket is _UNSET:
            command_socket, event_socket = socket_paths()
        command_socket = None if command_socket is _UNSET else command_socket
        event_socket = None if event_socket is _UNSET else event_socket
        self.command_socket = command_socket
        self.event_socket = event_socket
        self.timeout = timeout
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._conn: socket.socket | None = None

    @property
    def available(self) -> bool:
        return self.command_socket is not None

    # -- commands ---------------------------------------------------------- #

    def command(self, cmd: str) -> str:
        """Send a command and return its raw reply (``""`` on any failure)."""
        if not self.command_socket:
            return ""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self.timeout)
                sock.connect(str(self.command_socket))
                sock.sendall(cmd.encode("utf-8"))
                chunks: list[bytes] = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks).decode("utf-8", "replace")
        except OSError as exc:
            log.debug("hyprctl command failed (%s): %s", cmd, exc)
            return ""

    def json(self, cmd: str) -> str:
        return self.command(f"j/{cmd}")

    def dispatch(self, cmd: str) -> None:
        self.command(f"dispatch {cmd}")

    def focus_workspace(self, workspace_id: int) -> None:
        self.dispatch(f"workspace {int(workspace_id)}")

    def toggle_special(self, name: str = "magic") -> None:
        self.dispatch(f"togglespecialworkspace {name}")

    # -- events ------------------------------------------------------------ #

    def start(self, on_line: Callable[[str], None]) -> bool:
        """Start the background event reader.

        ``on_line`` is called with every raw socket line from the reader
        thread. Returns ``False`` when no event socket is available.
        """
        if not self.event_socket or self._thread is not None:
            return False
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._read_loop, args=(on_line,), name="waynotch-hypr-events", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        conn = self._conn
        if conn is not None:
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                conn.close()
        self._conn = None
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def _read_loop(self, on_line: Callable[[str], None]) -> None:
        assert self.event_socket is not None
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(1.0)
            sock.connect(str(self.event_socket))
        except OSError as exc:
            log.debug("cannot connect to Hyprland event socket: %s", exc)
            return
        self._conn = sock
        buffer = b""
        while not self._stop.is_set():
            try:
                chunk = sock.recv(4096)
            except TimeoutError:
                continue
            except OSError:
                break
            if not chunk:
                break
            buffer += chunk
            while b"\n" in buffer:
                line, _, buffer = buffer.partition(b"\n")
                self._safe_emit(on_line, line.decode("utf-8", "replace"))
        with contextlib.suppress(OSError):
            sock.close()
        self._conn = None

    @staticmethod
    def _safe_emit(on_line: Callable[[str], None], line: str) -> None:
        try:
            on_line(line)
        except Exception:  # a bad consumer must not kill the reader
            log.exception("event callback raised")
