"""Robot configuration. Defaults live in robot.toml, never in code."""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, fields
from importlib import resources
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """The config file has a missing, unknown or impossible setting."""


@dataclass(frozen=True)
class RobotConfig:
    press_ms: float
    lift_ms: float
    settle_ms: float
    pick_ms: float
    pick_recovery_ms: float
    strum_spread_ms: float
    lead_in_ms: float
    ring_out_ms: float
    max_hold_ms: float
    baud: int
    queue_ahead_ms: float
    heartbeat_timeout_ms: float
    enable_f: bool

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if field.name == "enable_f":
                if not isinstance(value, bool):
                    raise ConfigError("enable_f must be true or false")
                continue
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ConfigError(f"{field.name} must be a number, got {value!r}")
            if not math.isfinite(value) or value < 0:
                raise ConfigError(f"{field.name} must be zero or more, got {value}")
        for name in ("press_ms", "lift_ms", "pick_ms", "max_hold_ms", "baud"):
            if getattr(self, name) == 0:
                raise ConfigError(f"{name} must be more than zero")

    @property
    def string_gap_ms(self) -> float:
        """Delay between neighbouring strings in a strum."""
        return self.strum_spread_ms / 5


SECTIONS: dict[str, tuple[str, ...]] = {
    "timing": (
        "press_ms",
        "lift_ms",
        "settle_ms",
        "pick_ms",
        "pick_recovery_ms",
        "strum_spread_ms",
        "lead_in_ms",
        "ring_out_ms",
    ),
    "safety": ("max_hold_ms",),
    "serial": ("baud", "queue_ahead_ms", "heartbeat_timeout_ms"),
    "chords": ("enable_f",),
}


def _flatten(text: str, source: str) -> dict[str, Any]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{source}: {error}") from error
    values: dict[str, Any] = {}
    for section, settings in data.items():
        if section not in SECTIONS or not isinstance(settings, dict):
            raise ConfigError(f"{source}: unknown section or setting {section!r}")
        for name, value in settings.items():
            if name not in SECTIONS[section]:
                raise ConfigError(f"{source}: unknown setting {name!r} in [{section}]")
            values[name] = value
    return values


def load_config(path: Path | None = None) -> RobotConfig:
    """Load robot.toml, then apply the settings in `path` on top if given."""
    default = resources.files("ghostfret").joinpath("robot.toml").read_text(encoding="utf-8")
    values = _flatten(default, "robot.toml")
    if path is not None:
        values |= _flatten(path.read_text(encoding="utf-8"), str(path))
    return RobotConfig(**values)
