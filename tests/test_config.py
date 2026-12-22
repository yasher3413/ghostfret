from __future__ import annotations

from pathlib import Path

import pytest

from ghostfret.config import ConfigError, load_config


def test_override_changes_only_named_settings(tmp_path: Path) -> None:
    path = tmp_path / "mine.toml"
    path.write_text("[timing]\npress_ms = 33\n[chords]\nenable_f = true\n")
    config = load_config(path)
    assert config.press_ms == 33
    assert config.enable_f is True
    assert config.lift_ms == load_config().lift_ms


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[timing]\npres_ms = 1", "unknown setting 'pres_ms'"),
        ("[speed]\nx = 1", "unknown section"),
        ("[timing]\npress_ms = -1", "zero or more"),
        ("[timing]\npress_ms = nan", "zero or more"),
        ('[timing]\npress_ms = "80"', "must be a number"),
        ("[timing]\npress_ms = 0", "more than zero"),
        ("[timing", "mine.toml"),
    ],
)
def test_bad_config(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "mine.toml"
    path.write_text(text)
    with pytest.raises(ConfigError, match=message):
        load_config(path)
