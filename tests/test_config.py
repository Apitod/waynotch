"""Config tests: defaults survive missing files, bad types, and typos."""

from __future__ import annotations

import tomllib

from waynotch.config import (
    Config,
    default_config_text,
    load_config,
    merge_into,
    parse_config,
)


def test_defaults_are_complete():
    cfg = Config()
    assert cfg.appearance.capsule_width > 0
    assert cfg.behaviour.animate is True
    assert cfg.modules.media is True


def test_missing_file_returns_defaults(tmp_path):
    cfg = load_config(tmp_path / "nope.toml")
    assert cfg.appearance.card_width == Config().appearance.card_width


def test_broken_toml_returns_defaults(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("this is not = = toml")
    assert load_config(path).appearance.margin_top == Config().appearance.margin_top


def test_partial_config_merges():
    cfg = parse_config({"appearance": {"card_width": 420}, "behaviour": {"animate": False}})
    assert cfg.appearance.card_width == 420
    assert cfg.behaviour.animate is False
    assert cfg.appearance.capsule_width == Config().appearance.capsule_width


def test_unknown_keys_are_ignored():
    cfg = parse_config({"appearance": {"nonsense": 1}, "nope": {"x": 2}})
    assert not hasattr(cfg.appearance, "nonsense")


def test_wrong_types_do_not_break_int_fields():
    cfg = parse_config({"appearance": {"card_width": "wide"}})
    assert cfg.appearance.card_width == Config().appearance.card_width


def test_bool_field_rejects_int():
    cfg = parse_config({"behaviour": {"animate": 0}})
    assert cfg.behaviour.animate is True


def test_merge_into_ignores_non_dict():
    cfg = Config()
    merge_into(cfg.appearance, ["not", "a", "dict"])  # type: ignore[arg-type]
    assert cfg.appearance.margin_top == 8


def test_printed_config_round_trips_through_tomllib():
    text = default_config_text()
    parsed = tomllib.loads(text)
    assert parsed["appearance"]["capsule_width"] == Config().appearance.capsule_width
    assert parse_config(parsed).to_dict() == Config().to_dict()
