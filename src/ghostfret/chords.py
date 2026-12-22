"""Chord names, shapes, and the finger positions they need.

Strings use guitar numbering everywhere: 6 is low E, 1 is high E.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

STRINGS: tuple[int, ...] = (6, 5, 4, 3, 2, 1)
STRING_NAMES: dict[int, str] = {6: "low E", 5: "A", 4: "D", 3: "G", 2: "B", 1: "high E"}
OPEN_MIDI: dict[int, int] = {6: 40, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64}

_SHAPES: dict[str, str] = {
    "E": "022100",
    "Em": "022000",
    "A": "x02220",
    "Am": "x02210",
    "C": "x32010",
    "D": "xx0232",
    "Dm": "xx0231",
    "G": "320003",
}
_F_SHAPE = {"F": "133211"}

_NATURALS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_CHORD_RE = re.compile(
    r"([A-G])([#b]?)((?:maj|min|dim|aug|sus|add|m|M|\+)?(?:\d{1,2})?"
    r"(?:(?:sus|add|b|#)\d{1,2})*(?:/[A-G][#b]?)?)"
)

Position = tuple[int, int]
"""(string, fret) of one fretting servo."""


@dataclass(frozen=True)
class Shape:
    """Fret per string: 0 is open, None is an x string that must not be picked."""

    frets: dict[int, int | None]

    @property
    def sounded(self) -> tuple[int, ...]:
        """Strings to pick, low to high."""
        return tuple(s for s in STRINGS if self.frets[s] is not None)

    @property
    def fingers(self) -> frozenset[Position]:
        return frozenset((s, f) for s, f in self.frets.items() if f)

    def finger_on(self, string: int) -> int | None:
        """Fret held on this string, or None if it is open or x."""
        return self.frets[string] or None


def _parse_shape(text: str) -> Shape:
    return Shape({s: None if c == "x" else int(c) for s, c in zip(STRINGS, text, strict=True)})


def shapes(enable_f: bool = False) -> dict[str, Shape]:
    """All playable chords by name."""
    table = _SHAPES | (_F_SHAPE if enable_f else {})
    return {name: _parse_shape(text) for name, text in table.items()}


def positions(enable_f: bool = False) -> tuple[Position, ...]:
    """Every fretting servo on the rig, sorted from low E and the lowest fret."""
    found = {p for shape in shapes(enable_f).values() for p in shape.fingers}
    return tuple(sorted(found, key=lambda p: (-p[0], p[1])))


@dataclass(frozen=True)
class Chord:
    """A chord symbol. `quality` is '' for major, 'm' for minor, or the raw suffix."""

    root: int
    quality: str
    name: str

    @classmethod
    def parse(cls, text: str) -> Chord:
        match = _CHORD_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"{text!r} is not a chord name")
        letter, accidental, quality = match.groups()
        quality = {"min": "m", "maj": "", "M": ""}.get(quality, quality)
        root = (_NATURALS[letter] + {"#": 1, "b": -1, "": 0}[accidental]) % 12
        return cls(root, quality, text)

    @property
    def shape_name(self) -> str:
        """Spelling used by the shape table, so Fb finds E and Amin finds Am."""
        return _SHARP_NAMES[self.root] + self.quality

    def transposed(self, semitones: int) -> Chord:
        """Shift the chord. A slash bass moves with it. Black keys are named as sharps."""
        if semitones % 12 == 0:
            return self
        suffix, slash, bass = self.quality.partition("/")
        if slash:
            suffix += "/" + Chord.parse(bass).transposed(semitones).name
        root = (self.root + semitones) % 12
        return Chord(root, suffix, _SHARP_NAMES[root] + suffix)
