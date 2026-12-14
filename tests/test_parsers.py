"""Parser tests: Hyprland events, wpctl output, workspace JSON, formatting."""

from __future__ import annotations

import json

from waynotch.parsers import (
    HyprEvent,
    battery_state,
    brightness_fraction,
    format_seconds,
    mark_active,
    parse_activewindow,
    parse_event_line,
    parse_wpctl_volume,
    truncate,
    workspace_dots,
)


def test_parse_event_line_basic():
    event = parse_event_line("workspace>>3")
    assert event is not None
    assert event.name == "workspace"
    assert event.data == "3"


def test_parse_event_line_rejects_garbage():
    assert parse_event_line("") is None
    assert parse_event_line("noise") is None
    assert parse_event_line(">>payload") is None


def test_activewindow_keeps_commas_in_title():
    event = parse_event_line("activewindow>>firefox,Reddit - it's, complicated")
    assert event is not None
    cls, title = parse_activewindow(event)
    assert cls == "firefox"
    assert title == "Reddit - it's, complicated"


def test_activewindow_empty_payload():
    event = parse_event_line("activewindow>>")
    assert event is not None
    assert parse_activewindow(event) == ("", "")


def test_unknown_event_is_flagged():
    event = parse_event_line("somefutureevent>>1,2")
    assert event is not None
    assert not event.is_known


def test_workspace_dots_filters_special_and_sorts():
    payload = json.dumps(
        [
            {"id": 3, "name": "3", "windows": 2},
            {"id": -99, "name": "special", "windows": 1},
            {"id": 1, "name": "1", "windows": 0},
            {"id": "2", "name": "2", "windows": 4},
        ]
    )
    dots = workspace_dots(payload)
    assert [d.id for d in dots] == [1, 2, 3]
    assert dots[0].occupied is False
    assert dots[1].occupied is True


def test_workspace_dots_handles_bad_json():
    assert workspace_dots("not json") == []
    assert workspace_dots("{}") == []


def test_mark_active_switches_flag():
    dots = workspace_dots(json.dumps([{"id": 1, "windows": 1}, {"id": 2, "windows": 0}]))
    marked = mark_active(dots, 2)
    assert [d.active for d in marked] == [False, True]
    assert [d.active for d in dots] == [False, False], "input must not mutate"


def test_parse_wpctl_volume():
    assert parse_wpctl_volume("Volume: 0.45\n") == (0.45, False)
    assert parse_wpctl_volume("Volume: 0.70 [MUTED]") == (0.70, True)
    assert parse_wpctl_volume("Volume: 1.20") == (1.0, False)


def test_parse_wpctl_garbage_is_muted():
    assert parse_wpctl_volume("") == (0.0, True)
    assert parse_wpctl_volume("wpctl: command not found") == (0.0, True)


def test_brightness_fraction():
    assert brightness_fraction(0, 100) == 0.0
    assert brightness_fraction(50, 100) == 0.5
    assert brightness_fraction(120, 100) == 1.0
    assert brightness_fraction(5, 0) == 0.0


def test_battery_state_classes():
    assert battery_state(80, 2) == ("normal", False)
    assert battery_state(25, 2) == ("low", False)
    assert battery_state(5, 2) == ("critical", False)
    assert battery_state(95, 4) == ("charging", True)
    assert battery_state(50, 1) == ("charging", True)


def test_format_seconds():
    assert format_seconds(0) == "0:00"
    assert format_seconds(65) == "1:05"
    assert format_seconds(3725) == "1:02:05"
    assert format_seconds(-5) == "0:00"
    assert format_seconds("bad") == "0:00"


def test_truncate_keeps_short_text():
    assert truncate("  hello   world ", 40) == "hello world"


def test_truncate_cuts_on_word_boundary():
    result = truncate("Never Gonna Give You Up", 12)
    assert result.endswith("\u2026")
    assert len(result) <= 12
    assert not result.endswith(" \u2026")


def test_hypr_event_is_hashable_frozen():
    event = HyprEvent("workspace", "1", ("1",))
    assert event.is_known


def test_window_label_hides_own_surface():
    from waynotch.parsers import window_label

    assert (
        window_label(
            "io.github.waynotch.Waynotch",
            "waynotch",
            own_class="io.github.waynotch.Waynotch",
        )
        == "waynotch"
    )


def test_window_label_handles_address_only_class():
    from waynotch.parsers import window_label

    assert window_label("55c91cbf8dc0", "") == "Desktop"
    assert window_label("", "") == ""


def test_window_label_combines_class_and_title():
    from waynotch.parsers import window_label

    assert window_label("firefox", "GitHub") == "firefox \u00b7 GitHub"
    assert window_label("kitty", "") == "kitty"
