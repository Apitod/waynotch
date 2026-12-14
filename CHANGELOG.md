# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Planned

- Notification interceptor (`org.freedesktop.Notifications`)
- Multi-monitor placement and hotplug handling
- Sway / niri backend adapters
- AUR package and Nix flake

## [0.1.0] - 2026-12-14

### Added

- Layer-shell surface (`zwlr_layer_shell_v1`) anchored to the top edge, with a
  plain-window fallback for non-Wayland desktops and `--preview` development.
- Spring-driven morph between the compact capsule and the expanded card, stepped
  from the compositor frame clock with delta clamping.
- Media page: MPRIS v2 discovery over D-Bus, transport control, ±10s/30s seek,
  local artwork, live progress.
- System page: UPower battery with time remaining, volume via `wpctl` (with
  `pactl` fallback), backlight via `brightnessctl` (with sysfs fallback).
- Workspaces page: occupied/active indicators parsed from Hyprland socket2
  events, click to switch, special workspaces filtered out.
- Configuration file with per-key fallback, `--print-config` to dump defaults.
- Mock MPRIS player (`tools/fake_player.py`) for development without a real one.
- Test suite (42 tests) covering the spring integrator, all parsers, config
  merging, and the Hyprland IPC client against a fake socket.

### Fixed during development

- Hyprland reports special workspaces without an `id`; these produced a phantom
  "workspace 0" dot.
- UPower `DisplayDevice` reports 0% on some laptops — the real battery device is
  enumerated instead.
- A Wayland surface resize emits a spurious pointer leave, which snapped the card
  shut immediately; pointer position is now verified before collapsing.
