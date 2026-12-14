"""Hyprland IPC tests using a throwaway unix socket (no compositor needed)."""

from __future__ import annotations

import contextlib
import socket
import threading
import time

import pytest

from waynotch.backends.hyprland import HyprlandIPC, socket_paths


def test_socket_paths_without_env(monkeypatch):
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    assert socket_paths(runtime_dir="/tmp", instance="") == (None, None)


def test_socket_paths_missing_files(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "abc")
    assert socket_paths() == (None, None)


@pytest.fixture
def fake_hyprland(tmp_path):
    """Fake compositor: a command socket plus a broadcasting event hub."""
    cmd_path = tmp_path / "cmd.sock"
    evt_path = tmp_path / "evt.sock"

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(cmd_path))
    server.listen(4)

    hub = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    hub.bind(str(evt_path))
    hub.listen(8)

    replies = {b"j/workspaces": b'[{"id": 1, "windows": 2}]'}
    conns: list[socket.socket] = []
    lock = threading.Lock()

    def serve_commands():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                data = conn.recv(1024)
                conn.sendall(replies.get(data, b"ok"))

    def pump(conn: socket.socket):
        """Relay everything this client sends to every other subscriber."""
        with lock:
            conns.append(conn)
        try:
            while True:
                data = conn.recv(4096)
                if not data:
                    return
                with lock:
                    for other in conns:
                        if other is conn:
                            continue
                        with contextlib.suppress(OSError):
                            other.sendall(data)
        except OSError:
            return

    def serve_events():
        while True:
            try:
                conn, _ = hub.accept()
            except OSError:
                return
            threading.Thread(target=pump, args=(conn,), daemon=True).start()

    for target in (serve_commands, serve_events):
        threading.Thread(target=target, daemon=True).start()

    ipc = HyprlandIPC(cmd_path, evt_path)
    ipc.connections = conns  # type: ignore[attr-defined] - test introspection
    yield ipc

    server.close()
    hub.close()


def test_command_returns_reply(fake_hyprland):
    assert fake_hyprland.available
    assert fake_hyprland.json("workspaces") == '[{"id": 1, "windows": 2}]'


def test_unmatched_command_falls_back(fake_hyprland):
    assert fake_hyprland.command("dispatch workspace 2") == "ok"


def test_command_without_socket_is_safe():
    ipc = HyprlandIPC(command_socket=None, event_socket=None)
    assert ipc.available is False
    assert ipc.command("anything") == ""


def test_event_reader_delivers_lines(fake_hyprland, tmp_path):
    received: list[str] = []
    done = threading.Event()

    def on_line(line: str) -> None:
        received.append(line)
        if len(received) == 2:
            done.set()

    assert fake_hyprland.start(on_line) is True

    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.connect(str(fake_hyprland.event_socket))

    # The reader runs on its own thread; give the hub time to register both
    # subscribers before publishing, otherwise the broadcast has no listeners.
    deadline = time.monotonic() + 2.0
    subscribers = fake_hyprland.connections
    while len(subscribers) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(subscribers) == 2, "subscribers did not register"

    client.sendall(b"workspace>>2\nactivewindow>>kitty,prompt\n")
    client.close()

    assert done.wait(2.0), f"only received {received}"
    fake_hyprland.stop()
    assert received == ["workspace>>2", "activewindow>>kitty,prompt"]


def test_stop_is_idempotent(fake_hyprland):
    fake_hyprland.start(lambda _line: None)
    fake_hyprland.stop()
    fake_hyprland.stop()
