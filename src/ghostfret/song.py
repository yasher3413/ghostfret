"""Song file parser.

title: Porch Light
bpm: 92
time: 4/4
strum: D-DU-UDU

| G | D | Em | C |
| G D | C |        # two chords share the bar
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

from ghostfret.chords import Chord

HEADERS = ("title", "bpm", "time", "strum")
_COMMENT_RE = re.compile(r"(^|\s)#.*$")


class SongError(ValueError):
    """A problem in a song file. `line` is 1-based."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line


@dataclass(frozen=True)
class Bar:
    chords: tuple[Chord, ...]
    line: int


@dataclass(frozen=True)
class ChordSpan:
    """One chord and the beats it covers. `start` counts beats from the top of the song."""

    chord: Chord
    bar: int
    beat: Fraction
    start: Fraction


@dataclass(frozen=True)
class Strum:
    """One strum. `span` indexes Song.spans(). `at` counts beats from the top of the song."""

    direction: str
    span: int
    bar: int
    beat: Fraction
    at: Fraction


@dataclass(frozen=True)
class Song:
    title: str
    bpm: float
    beats_per_bar: int
    beat_unit: int
    strum: str
    bars: tuple[Bar, ...]

    def spans(self) -> list[ChordSpan]:
        spans = []
        for index, bar in enumerate(self.bars):
            for slot, chord in enumerate(bar.chords):
                offset = Fraction(split_beat(self.beats_per_bar) if slot else 0)
                start = index * self.beats_per_bar + offset
                spans.append(ChordSpan(chord, index + 1, offset + 1, start))
        return spans

    def strums(self) -> list[Strum]:
        step = Fraction(self.beats_per_bar, len(self.strum))
        strums = []
        spans_before = 0
        for index, bar in enumerate(self.bars):
            for slot, direction in enumerate(self.strum):
                if direction == "-":
                    continue
                offset = slot * step
                second = len(bar.chords) == 2 and offset >= split_beat(self.beats_per_bar)
                at = index * self.beats_per_bar + offset
                strums.append(Strum(direction, spans_before + second, index + 1, offset + 1, at))
            spans_before += len(bar.chords)
        return strums

    def chord_names(self) -> list[str]:
        """Distinct chord names in order of appearance."""
        return list(dict.fromkeys(c.name for bar in self.bars for c in bar.chords))

    def with_bpm(self, bpm: float) -> Song:
        if not math.isfinite(bpm) or bpm <= 0:
            raise ValueError(f"bpm must be more than zero, got {bpm}")
        return replace(self, bpm=bpm)

    def transposed(self, semitones: int) -> Song:
        bars = tuple(
            replace(bar, chords=tuple(c.transposed(semitones) for c in bar.chords))
            for bar in self.bars
        )
        return replace(self, bars=bars)


def split_beat(beats_per_bar: int) -> int:
    """Beats the first of two chords gets. In odd meters it gets the extra beat."""
    return (beats_per_bar + 1) // 2


def _parse_header(name: str, value: str, line: int) -> str | float | tuple[int, int]:
    if not value:
        raise SongError(line, f"{name} is empty")
    if name == "bpm":
        try:
            bpm = float(value)
        except ValueError:
            raise SongError(line, f"bpm must be a number, got {value!r}") from None
        if not math.isfinite(bpm) or bpm <= 0:
            raise SongError(line, f"bpm must be more than zero, got {value!r}")
        return bpm
    if name == "time":
        match = re.fullmatch(r"(\d{1,2})/(1|2|4|8|16)", value)
        if match is None or int(match[1]) == 0:
            raise SongError(line, f"time signature must look like 4/4 or 6/8, got {value!r}")
        return int(match[1]), int(match[2])
    if name == "strum":
        pattern = "".join(value.split())
        for char in pattern:
            if char not in "DU-":
                raise SongError(line, f"strum may only contain D, U and -, got {char!r}")
        if set(pattern) == {"-"}:
            raise SongError(line, "strum has no D or U, so nothing would play")
        return pattern
    return value


def _parse_bars(text: str, line: int) -> list[Bar]:
    if len(text) < 2 or not (text.startswith("|") and text.endswith("|")):
        raise SongError(line, "a line of bars must start and end with |")
    bars = []
    for number, cell in enumerate(text[1:-1].split("|"), start=1):
        names = cell.split()
        if not names:
            raise SongError(line, f"bar {number} on this line is empty")
        if len(names) > 2:
            raise SongError(line, f"bar {number} on this line has {len(names)} chords, limit is 2")
        try:
            chords = tuple(Chord.parse(name) for name in names)
        except ValueError as error:
            raise SongError(line, str(error)) from None
        bars.append(Bar(chords, line))
    return bars


def parse_song(text: str) -> Song:
    headers: dict[str, tuple[int, str | float | tuple[int, int]]] = {}
    bars: list[Bar] = []
    number = 0
    for number, raw in enumerate(text.splitlines(), start=1):
        line = _COMMENT_RE.sub("", raw).strip()
        if not line:
            continue
        if line.startswith("|"):
            bars += _parse_bars(line, number)
            continue
        name, colon, value = line.partition(":")
        name = name.strip().lower()
        if not colon:
            raise SongError(number, f"expected 'name: value' or a line of bars, got {line!r}")
        if name not in HEADERS:
            raise SongError(number, f"unknown setting {name!r}, use one of {', '.join(HEADERS)}")
        if name in headers:
            raise SongError(number, f"{name} was already set on line {headers[name][0]}")
        headers[name] = (number, _parse_header(name, value.strip(), number))

    last = max(number, 1)
    for name in HEADERS:
        if name not in headers:
            raise SongError(last, f"reached the end of the file without a '{name}:' line")
    if not bars:
        raise SongError(last, "reached the end of the file without any bars, like | G | D |")

    title, bpm, time, strum = (headers[name][1] for name in HEADERS)
    assert isinstance(title, str) and isinstance(bpm, float)
    assert isinstance(time, tuple) and isinstance(strum, str)
    song = Song(title, bpm, time[0], time[1], strum, tuple(bars))
    _check_pattern(song, headers["strum"][0])
    return song


def _check_pattern(song: Song, strum_line: int) -> None:
    if len(song.strum) % song.beats_per_bar:
        raise SongError(
            strum_line,
            f"strum has {len(song.strum)} steps, which does not divide evenly over "
            f"{song.beats_per_bar} beats",
        )
    played = {strum.span for strum in song.strums()}
    index = 0
    for number, bar in enumerate(song.bars, start=1):
        for chord in bar.chords:
            if song.beats_per_bar == 1 and len(bar.chords) == 2:
                raise SongError(bar.line, f"bar {number} has one beat, too short for two chords")
            if index not in played:
                raise SongError(
                    bar.line,
                    f"bar {number}: {chord.name} would never sound, because the strum pattern "
                    f"{song.strum} has no strum in its part of the bar",
                )
            index += 1


def load_song(path: Path) -> Song:
    return parse_song(path.read_text(encoding="utf-8-sig"))
