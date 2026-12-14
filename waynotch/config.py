"""Configuration loading with sane defaults and no hard failures.

Config lives at ``$XDG_CONFIG_HOME/waynotch/config.toml``. A missing or broken
file never stops the daemon: we fall back per-key so one typo cannot take the
whole island down.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_NAME = "waynotch"


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME / "config.toml"


@dataclass
class Appearance:
    margin_top: int = 8
    capsule_width: int = 150
    capsule_height: int = 30
    card_width: int = 380
    card_height: int = 300
    corner_radius: int = 18
    monitor: int = -1


@dataclass
class Behaviour:
    hover_delay_ms: int = 120
    collapse_delay_ms: int = 420
    spring_stiffness: float = 420.0
    spring_damping: float = 40.0
    animate: bool = True


@dataclass
class Modules:
    clock: bool = True
    media: bool = True
    battery: bool = True
    workspaces: bool = True
    volume: bool = True
    brightness: bool = True
    notifications: bool = True


@dataclass
class Config:
    appearance: Appearance = field(default_factory=Appearance)
    behaviour: Behaviour = field(default_factory=Behaviour)
    modules: Modules = field(default_factory=Modules)

    def to_dict(self) -> dict[str, Any]:
        return {
            "appearance": vars(self.appearance),
            "behaviour": vars(self.behaviour),
            "modules": vars(self.modules),
        }


def _coerce(current: Any, incoming: Any) -> Any:
    """Coerce an incoming TOML value to the type of the current default.

    Booleans need explicit handling because ``bool`` is a subclass of ``int``.
    """
    if isinstance(current, bool):
        return incoming if isinstance(incoming, bool) else current
    if isinstance(current, int) and not isinstance(incoming, bool):
        try:
            return int(incoming)
        except (TypeError, ValueError):
            return current
    if isinstance(current, float):
        try:
            return float(incoming)
        except (TypeError, ValueError):
            return current
    if isinstance(current, str):
        return incoming if isinstance(incoming, str) else current
    return current


def merge_into(target: Any, values: dict[str, Any]) -> None:
    """Overwrite dataclass fields from a dict, ignoring unknown keys and
    values of the wrong type."""
    if not isinstance(values, dict):
        return
    for key, value in values.items():
        if not hasattr(target, key):
            continue
        current = getattr(target, key)
        if isinstance(current, (int, float, str, bool)):
            setattr(target, key, _coerce(current, value))
        else:  # nested dataclass
            merge_into(current, value)


def parse_config(raw: dict[str, Any]) -> Config:
    """Build a :class:`Config` from an already-parsed TOML mapping."""
    cfg = Config()
    merge_into(cfg.appearance, raw.get("appearance", {}))
    merge_into(cfg.behaviour, raw.get("behaviour", {}))
    merge_into(cfg.modules, raw.get("modules", {}))
    return cfg


def load_config(path: Path | None = None) -> Config:
    """Read the config file if present; return defaults on any failure."""
    target = path or config_path()
    try:
        with target.open("rb") as handle:
            return parse_config(tomllib.load(handle))
    except (OSError, tomllib.TOMLDecodeError, ValueError):
        return Config()


def default_config_text(cfg: Config | None = None) -> str:
    """Render a fully commented starter config (used by ``--print-config``)."""
    cfg = cfg or Config()
    lines = [
        "# waynotch configuration",
        "# Docs: https://github.com/waynotch/waynotch#configuration",
        "",
        "[appearance]",
        f"margin_top = {cfg.appearance.margin_top}",
        f"capsule_width = {cfg.appearance.capsule_width}   # minimum; grows with content",
        f"capsule_height = {cfg.appearance.capsule_height}",
        f"card_width = {cfg.appearance.card_width}",
        f"card_height = {cfg.appearance.card_height}",
        f"corner_radius = {cfg.appearance.corner_radius}",
        f"monitor = {cfg.appearance.monitor}   # -1 = focused monitor",
        "",
        "[behaviour]",
        f"hover_delay_ms = {cfg.behaviour.hover_delay_ms}",
        f"collapse_delay_ms = {cfg.behaviour.collapse_delay_ms}",
        f"spring_stiffness = {cfg.behaviour.spring_stiffness}",
        f"spring_damping = {cfg.behaviour.spring_damping}",
        f"animate = {str(cfg.behaviour.animate).lower()}",
        "",
        "[modules]",
    ]
    lines.extend(
        f"{key} = {str(value).lower()}" for key, value in vars(cfg.modules).items()
    )
    return "\n".join(lines) + "\n"
