from __future__ import annotations

import pytest

from ghostfret.chords import Chord, positions, shapes


def test_default_chords_use_exactly_twelve_positions() -> None:
    assert len(positions()) == 12
    assert set(positions()) == {
        (6, 3), (5, 2), (5, 3), (4, 2), (3, 1), (3, 2),
        (2, 1), (2, 2), (2, 3), (1, 1), (1, 2), (1, 3),
    }  # fmt: skip


def test_f_adds_two_positions() -> None:
    assert len(positions(enable_f=True)) == 14
    assert set(positions(enable_f=True)) - set(positions()) == {(6, 1), (4, 3)}
    assert "F" not in shapes()
    assert "F" in shapes(enable_f=True)


@pytest.mark.parametrize(
    ("name", "sounded"),
    [
        ("E", (6, 5, 4, 3, 2, 1)),
        ("A", (5, 4, 3, 2, 1)),
        ("D", (4, 3, 2, 1)),
        ("G", (6, 5, 4, 3, 2, 1)),
    ],
)
def test_sounded_strings_skip_x(name: str, sounded: tuple[int, ...]) -> None:
    assert shapes()[name].sounded == sounded


@pytest.mark.parametrize(
    ("text", "shift", "expected"),
    [("B", 1, "C"), ("F#", 1, "G"), ("Bbm", -1, "Am"), ("G7", 2, "A7"), ("G/B", 2, "A/C#")],
)
def test_transpose_names(text: str, shift: int, expected: str) -> None:
    assert Chord.parse(text).transposed(shift).name == expected


@pytest.mark.parametrize("text", ["H", "g", "", "Gx", "|", "D-"])
def test_bad_names(text: str) -> None:
    with pytest.raises(ValueError, match="not a chord name"):
        Chord.parse(text)


def test_spellings_find_the_same_shape() -> None:
    assert Chord.parse("Fb").shape_name == "E"
    assert Chord.parse("Amin").shape_name == "Am"
    assert Chord.parse("Cmaj").shape_name == "C"
    assert Chord.parse("Cmaj7").shape_name == "Cmaj7"
