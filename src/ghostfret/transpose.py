"""Find keys in which the robot can play every chord of a song."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from ghostfret.chords import Chord
from ghostfret.song import Song


@dataclass(frozen=True)
class KeyOption:
    """The song moved by `semitones`, with the chords the robot cannot play there."""

    semitones: int
    chords: tuple[str, ...]
    failing: tuple[str, ...]


@dataclass(frozen=True)
class KeyReport:
    original: KeyOption
    playable: tuple[KeyOption, ...]
    """Other keys where everything is playable, closest first."""
    nearest_miss: tuple[KeyOption, ...]
    """If nothing is playable: the shifts with the fewest failing chords, closest first."""


def _option(chords: list[Chord], semitones: int, supported: Collection[str]) -> KeyOption:
    moved = [c.transposed(semitones) for c in chords]
    names = tuple(dict.fromkeys(c.name for c in moved))
    failing = tuple(dict.fromkeys(c.name for c in moved if c.shape_name not in supported))
    return KeyOption(semitones, names, failing)


def analyze_keys(song: Song, supported: Collection[str]) -> KeyReport:
    """Check the song as written and in the 11 other keys.

    Shifts run from 5 down to 6 up, so each key appears once at its closest distance.
    When a shift up and a shift down are equally close, the one down comes first.
    """
    chords = list(dict.fromkeys(c for bar in song.bars for c in bar.chords))
    options = [_option(chords, n, supported) for n in range(-5, 7)]
    options.sort(key=lambda option: abs(option.semitones))
    original, others = options[0], options[1:]
    playable = tuple(option for option in others if not option.failing)
    nearest: tuple[KeyOption, ...] = ()
    if original.failing and not playable:
        fewest = min(len(option.failing) for option in options)
        nearest = tuple(option for option in options if len(option.failing) == fewest)
    return KeyReport(original, playable, nearest)
