from __future__ import annotations

from ghostfret.chords import shapes
from ghostfret.song import Song, parse_song
from ghostfret.transpose import analyze_keys


def song(bars: str) -> Song:
    return parse_song(f"title: T\nbpm: 100\ntime: 4/4\nstrum: DDDD\n{bars}")


def test_playable_song_reports_no_failures() -> None:
    assert analyze_keys(song("| G | D | Em | C |"), shapes()).original.failing == ()


def test_suggests_closest_key_first() -> None:
    original = song("| B | F# | G#m | E |")
    report = analyze_keys(original, shapes())
    assert report.original.failing == ("B", "F#", "G#m")
    assert report.playable[0].semitones == -4
    assert report.playable[0].chords == ("G", "D", "Em", "C")
    distances = [abs(option.semitones) for option in report.playable]
    assert distances == sorted(distances)
    for option in report.playable:
        moved = original.transposed(option.semitones)
        assert all(c.shape_name in shapes() for bar in moved.bars for c in bar.chords)


def test_f_opens_up_more_keys() -> None:
    text = "| B | F# | G#m | E |"
    assert 1 not in [o.semitones for o in analyze_keys(song(text), shapes()).playable]
    assert analyze_keys(song(text), shapes(enable_f=True)).playable[0].semitones == 1


def test_names_failing_chords_when_no_key_works() -> None:
    report = analyze_keys(song("| G | D7 | C |"), shapes())
    assert report.playable == ()
    assert report.original.failing == ("D7",)
    assert report.nearest_miss[0].semitones == 0
    assert all(len(option.failing) == 1 for option in report.nearest_miss)


def test_every_shift_is_covered_once() -> None:
    report = analyze_keys(song("| D |"), shapes())
    shifts = {option.semitones % 12 for option in report.playable}
    assert shifts == {(root - 2) % 12 for root in (4, 9, 0, 7)}
