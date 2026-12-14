"""Pure parsing helpers for every external data source.

Everything in this module is side-effect free and GTK free so the interesting
logic (Hyprland event syntax, wpctl output, UPower floats, workspace ordering)
is covered by tests that run on a headless CI runner.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

# --------------------------------------------------------------------------- #
# Hyprland event socket
# --------------------------------------------------------------------------- #

# Events we care about. The socket uses ``NAME>>payload`` one-per-line.
KNOWN_EVENTS = frozenset(
    {
        "workspace",
        "workspacev2",
        "focusedmon",
        "activewindow",
        "activewindowv2",
        "openwindow",
        "closewindow",
        "movewindow",
        "urgent",
        "fullscreen",
        "monitorremoved",
    }
)


@dataclass(frozen=True)
class HyprEvent:
    name: str
    data: str
    fields: tuple[str, ...]

    @property
    def is_known(self) -> bool:
        return self.name in KNOWN_EVENTS


def parse_event_line(line: str) -> HyprEvent | None:
    """Parse one ``socket2`` line into a :class:`HyprEvent`.

    Hyprland emits ``name>>payload``; some payloads embed commas. We split the
    payload on commas but never the event name, then keep the raw payload so
    callers that need the original text (window titles with commas) still get
    it intact.
    """
    line = line.strip()
    if not line or ">>" not in line:
        return None
    name, _, data = line.partition(">>")
    name = name.strip()
    if not name:
        return None
    fields = tuple(part for part in data.split(","))
    return HyprEvent(name=name, data=data, fields=fields)


def parse_activewindow(event: HyprEvent) -> tuple[str, str]:
    """Return ``(class, title)`` from an ``activewindow`` event.

    An empty payload means focus moved to nothing (e.g. workspace with no
    windows), which we surface as two empty strings rather than raising.
    """
    if not event.data:
        return ("", "")
    cls = event.fields[0] if event.fields else ""
    title = event.data.split(",", 1)[1] if "," in event.data else ""
    return (cls, title)


# --------------------------------------------------------------------------- #
# Workspaces
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class WorkspaceDot:
    id: int
    name: str
    active: bool
    occupied: bool
    urgent: bool


def workspace_dots(payload: str) -> list[WorkspaceDot]:
    """Convert ``hyprctl -j workspaces`` JSON into a sorted dot model.

    Special workspaces (scratchpads, negative ids) are dropped so the indicator
    only reflects real numbered/desktop workspaces.
    """
    try:
        raw = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if not isinstance(raw, list):
        return []
    dots: list[WorkspaceDot] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        # Special/scratchpad workspaces are reported without an ``id`` and
        # must not turn into a phantom "workspace 0" dot.
        if str(item.get("type", "normal")) != "normal":
            continue
        if "id" not in item:
            continue
        try:
            ws_id = int(item["id"])
        except (TypeError, ValueError):
            continue
        if ws_id < 0:
            continue
        dots.append(
            WorkspaceDot(
                id=ws_id,
                name=str(item.get("name") or ws_id),
                # ``active`` is owned by :func:`mark_active`; the compositor
                # payload has no notion of "focused", only occupied/urgent.
                active=False,
                occupied=int(item.get("windows", 0) or 0) > 0,
                urgent=bool(item.get("urgent", False)),
            )
        )
    dots.sort(key=lambda d: d.id)
    return dots


def mark_active(dots: list[WorkspaceDot], active_id: int) -> list[WorkspaceDot]:
    """Re-mark which dot is focused without re-querying the compositor."""
    return [
        WorkspaceDot(
            id=d.id,
            name=d.name,
            active=d.id == active_id,
            occupied=d.occupied,
            urgent=d.urgent,
        )
        for d in dots
    ]


# --------------------------------------------------------------------------- #
# Volume / brightness / battery
# --------------------------------------------------------------------------- #

_VOLUME_RE = re.compile(r"Volume:\s*([0-9]*\.?[0-9]+)")


def parse_wpctl_volume(output: str) -> tuple[float, bool]:
    """Parse ``wpctl get-volume`` output.

    ``Volume: 0.45`` -> ``(0.45, False)``; a ``[MUTED]`` suffix flips the flag.
    Unparseable output returns ``(0.0, True)`` so the UI shows muted instead of
    claiming a real level.
    """
    match = _VOLUME_RE.search(output or "")
    if not match:
        return (0.0, True)
    try:
        level = float(match.group(1))
    except ValueError:
        return (0.0, True)
    return (max(0.0, min(1.0, level)), "[MUTED]" in output)


def parse_pactl_volume(output: str) -> tuple[float, bool]:
    """Fallback parser for ``pactl get-sink-volume`` style output."""
    match = re.search(r"(\d+)%", output or "")
    if not match:
        return (0.0, True)
    return (min(1.0, int(match.group(1)) / 100.0), False)


def brightness_fraction(raw: int, maximum: int) -> float:
    """Normalise a ``/sys/class/backlight/*/brightness`` pair to 0..1."""
    if maximum <= 0:
        return 0.0
    return max(0.0, min(1.0, raw / maximum))


def battery_state(percentage: float, state: int) -> tuple[str, bool]:
    """Map UPower percentage + state enum to ``(css class, is_charging)``.

    UPower states: 1 charging, 2 discharging, 4 fully charged, 5 pending.
    """
    charging = state in (1, 4, 5)
    if charging:
        return ("charging", True)
    if percentage <= 10:
        return ("critical", False)
    if percentage <= 30:
        return ("low", False)
    return ("normal", False)


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #


def format_seconds(seconds: float) -> str:
    """Format a media position as ``m:ss`` or ``h:mm:ss``."""
    try:
        total = max(0, int(seconds))
    except (TypeError, ValueError):
        total = 0
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def truncate(text: str, limit: int) -> str:
    """Collapse whitespace and cut on a word boundary for the micro pill."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit - 1].rsplit(" ", 1)[0]
    return (cut or cleaned[: limit - 1]) + "\u2026"


_HEX_ADDRESS = re.compile(r"^[0-9a-f]{8,16}$")


def window_label(cls: str, title: str, *, own_class: str = "") -> str:
    """Build a human label for the focused window.

    Hyprland reports windows without a class as their raw address, and the
    island's own surface shows up as focused while it is on screen. Neither is
    worth showing, so both collapse to a neutral label.
    """
    cls = (cls or "").strip()
    title = (title or "").strip()
    if cls and own_class and cls.lower() == own_class.lower():
        return "waynotch"
    if _HEX_ADDRESS.match(cls.lower()):
        return "Desktop"
    if not cls:
        return "Desktop" if title else ""
    return f"{cls} \u00b7 {title}" if title else cls


def any_to_str(value: Any) -> str:
    """Best-effort stringification for D-Bus variants that arrive as tuples."""
    if isinstance(value, tuple) and len(value) == 1:
        return str(value[0])
    return "" if value is None else str(value)
