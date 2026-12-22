from __future__ import annotations

from fractions import Fraction

import pytest

from ghostfret.song import SongError, parse_song

HEAD = "title: T\nbpm: 100\ntime: 4/4\nstrum: D-DU-UDU\n"


def test_parses_a_song() -> None:
    song = parse_song(HEAD + "\n# note\n| G | D C | # two\n| F#m |\n")
    assert (song.title, song.bpm, song.beats_per_bar) == ("T", 100, 4)
    assert [[c.name for c in bar.chords] for bar in song.bars] == [["G"], ["D", "C"], ["F#m"]]


def test_spans_and_strums() -> None:
    song = parse_song(HEAD + "| G | D C |")
    assert [(s.chord.name, s.bar, int(s.beat), int(s.start)) for s in song.spans()] == [
        ("G", 1, 1, 0), ("D", 2, 1, 4), ("C", 2, 3, 6),
    ]  # fmt: skip
    strums = song.strums()
    assert "".join(s.direction for s in strums) == "DDUUDU" * 2
    assert [s.beat for s in strums[:6]] == [1, 2, Fraction(5, 2), Fraction(7, 2), 4, Fraction(9, 2)]
    assert [s.span for s in strums] == [0] * 6 + [1, 1, 1, 2, 2, 2]


def test_odd_meter_gives_first_chord_the_extra_beat() -> None:
    song = parse_song("title: T\nbpm: 100\ntime: 3/4\nstrum: DDD\n| G C |")
    assert [s.beat for s in song.spans()] == [1, 3]


@pytest.mark.parametrize(
    ("text", "line", "message"),
    [
        (HEAD + "| G | H |", 5, "'H' is not a chord"),
        (HEAD + "| G |\n| D", 6, "start and end"),
        (HEAD + "| G || D |", 5, "bar 2 on this line is empty"),
        (HEAD + "| G D C |", 5, "limit is 2"),
        (HEAD + "|", 5, "start and end"),
        (HEAD, 4, "without any bars"),
        (HEAD + "bpm: 90\n| G |", 5, "already set on line 2"),
        (HEAD + "key: G\n| G |", 5, "unknown setting 'key'"),
        (HEAD + "G D\n", 5, "expected"),
        ("title: T\nbpm: fast\n", 2, "must be a number"),
        ("title: T\nbpm: 0\n", 2, "more than zero"),
        ("title: T\nbpm: inf\n", 2, "more than zero"),
        ("title:\n", 1, "title is empty"),
        ("time: 4/5\n", 1, "time signature"),
        ("time: 0/4\n", 1, "time signature"),
        ("strum: D-X-\n", 1, "got 'X'"),
        ("strum: ----\n", 1, "no D or U"),
        ("title: T\nbpm: 9\n| G |", 3, "'time:'"),
        ("", 1, "'title:'"),
        ("title: T\nbpm: 100\ntime: 3/4\nstrum: D-DU\n| G |", 4, "divide evenly"),
        ("title: T\nbpm: 100\ntime: 4/4\nstrum: DD--\n| G |\n| G C |", 6, "C would never sound"),
        ("title: T\nbpm: 100\ntime: 1/4\nstrum: DD\n| G C |", 5, "too short"),
    ],
)
def test_errors_carry_line_numbers(text: str, line: int, message: str) -> None:
    with pytest.raises(SongError, match=message) as caught:
        parse_song(text)
    assert caught.value.line == line
    assert str(caught.value).startswith(f"line {line}: ")
