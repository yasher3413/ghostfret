"""Scheduler rules checked as invariants.

`check_invariants` replays a finished timeline the way hardware would and knows nothing
about how the scheduler works. It runs over every chord pair, tempo and pattern below.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import replace
from itertools import pairwise, product

import pytest

from ghostfret.chords import STRINGS, Shape, shapes
from ghostfret.config import RobotConfig, load_config
from ghostfret.scheduler import (
    Event,
    ScheduleError,
    Timeline,
    UnplayableChordError,
    fastest_bpm,
    schedule,
)
from ghostfret.song import Song, parse_song

CONFIG = replace(load_config(), enable_f=True)
CHORDS = tuple(shapes(enable_f=True))
TEMPOS = (40, 75, 120, 150, 190, 260)
PATTERNS = ("DDDD", "D-DU-UDU", "DUDUDUDU", "--D---U-", "DUDUDUDUDUDUDUDU")
MS = 0.01  # rounding tolerance


def make_song(bars: str, bpm: float = 100, strum: str = "D-DU-UDU", time: str = "4/4") -> Song:
    return parse_song(f"title: T\nbpm: {bpm}\ntime: {time}\nstrum: {strum}\n{bars}")


def check_invariants(song: Song, config: RobotConfig, timeline: Timeline) -> None:
    events = timeline.events
    spans, table = song.spans(), shapes(config.enable_f)
    zero = timeline.beats[0].t_ms
    beat_ms = 60_000 / song.bpm

    assert [e.t_ms for e in events] == sorted(e.t_ms for e in events)
    assert events[0].t_ms >= 0
    assert timeline.duration_ms >= max(e.done_ms for e in events)

    picks: dict[int, list[Event]] = defaultdict(list)
    moves: dict[int, list[Event]] = defaultdict(list)
    for event in events:
        (picks if event.kind == "pick" else moves)[event.string].append(event)

    # Every written note is played once, on time, in strum order, and nothing else is.
    expected: dict[int, list[tuple[float, str, int]]] = defaultdict(list)
    for strum in song.strums():
        order = [s for s in STRINGS if table[spans[strum.span].chord.name].frets[s] is not None]
        if strum.direction == "U":
            order.reverse()
        for index, string in enumerate(order):
            sound = zero + float(strum.at) * beat_ms + index * config.strum_spread_ms / 5
            expected[string].append((sound, strum.direction, strum.span))
    for string in STRINGS:
        assert len(picks[string]) == len(expected[string])
        for pick, (sound, direction, _) in zip(picks[string], expected[string], strict=True):
            assert pick.done_ms == pytest.approx(sound, abs=MS)
            assert pick.t_ms == pytest.approx(sound - config.pick_ms, abs=MS)
            assert pick.direction == direction

    for string in STRINGS:
        # Each finger goes down, up, down, up, and never gets a command while moving.
        fingers: dict[int, list[Event]] = defaultdict(list)
        for move in moves[string]:
            assert move.fret is not None
            length = config.press_ms if move.kind == "finger_down" else config.lift_ms
            assert move.done_ms - move.t_ms == pytest.approx(length, abs=MS)
            fingers[move.fret].append(move)
        for sequence in fingers.values():
            kinds = [m.kind for m in sequence]
            assert kinds == ["finger_down", "finger_up"] * (len(kinds) // 2)
            for first, second in pairwise(sequence):
                assert second.t_ms >= first.done_ms - MS
            for down, up in zip(sequence[::2], sequence[1::2], strict=True):
                assert up.t_ms - down.t_ms <= config.max_hold_ms + MS

        for pick, (_, _, span) in zip(picks[string], expected[string], strict=True):
            # Never pick a string while its finger is moving or still settling.
            for move in moves[string]:
                before = move.done_ms + config.settle_ms <= pick.t_ms + MS
                assert before or move.t_ms >= pick.done_ms - MS
            # The right finger, and only that one, is down when the string sounds.
            pressed = {
                fret
                for fret, sequence in fingers.items()
                if sum(1 if m.kind == "finger_down" else -1
                       for m in sequence if m.t_ms <= pick.t_ms) == 1
            }  # fmt: skip
            held = table[spans[span].chord.name].frets[string]
            assert pressed == ({held} if held else set())

        for first, second in pairwise(picks[string]):
            assert second.t_ms - first.done_ms >= config.pick_recovery_ms - MS


def check_shared_fingers_stay_down(song: Song, config: RobotConfig, timeline: Timeline) -> None:
    """Only valid when no hold is near the limit."""
    table = shapes(config.enable_f)
    fingers = [table[s.chord.name].fingers for s in song.spans()]
    for position in {p for f in fingers for p in f}:
        held = [position in f for f in fingers]
        presses = sum(now and not before for before, now in pairwise([False, *held]))
        downs = [e for e in timeline.events
                 if e.kind == "finger_down" and (e.string, e.fret) == position]  # fmt: skip
        assert len(downs) == presses, position


def check(song: Song, config: RobotConfig) -> bool:
    """Verify the timeline, or verify that the refusal is correct. Returns True if playable."""
    try:
        timeline = schedule(song, config)
    except ScheduleError as error:
        fastest = error.fastest_bpm
        assert fastest is not None
        assert 0 < fastest < song.bpm
        assert error.problems
        assert all(1 <= p.bar <= len(song.bars) for p in error.problems)
        check_invariants(song.with_bpm(fastest), config, schedule(song.with_bpm(fastest), config))
        with pytest.raises(ScheduleError):
            schedule(song.with_bpm(fastest + 0.2), config)
        return False
    check_invariants(song, config, timeline)
    check_shared_fingers_stay_down(song, config, timeline)
    fastest = fastest_bpm(song, config)
    assert fastest is not None
    assert fastest >= song.bpm - 0.1
    return True


@pytest.mark.parametrize("pattern", PATTERNS)
def test_all_chord_pairs_at_all_tempos(pattern: str) -> None:
    results = {
        check(make_song(f"| {a} | {b} |", bpm, pattern), CONFIG)
        for a, b, bpm in product(CHORDS, CHORDS, TEMPOS)
    }
    assert True in results


def test_all_chord_pairs_sharing_a_bar() -> None:
    for a, b, bpm in product(CHORDS, CHORDS, TEMPOS):
        check(make_song(f"| {a} {b} | {b} {a} |", bpm), CONFIG)
        check(make_song(f"| {a} {b} |", bpm, "D-DUDU", "3/4"), CONFIG)


def test_all_chord_triples() -> None:
    """Triples reach cases pairs cannot, like a finger lifting for one x string and returning."""
    for a, b, c in product(CHORDS, repeat=3):
        for bpm in (75, 150, 260):
            check(make_song(f"| {a} | {b} {c} |", bpm), CONFIG)


def test_finger_returns_to_a_string_after_one_short_x_chord(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Low E fret 3 lifts for a one-beat x chord and returns.

    In the real chord set other strings always run out of time first, so this uses two
    made-up shapes that leave the low E as the only string that matters.
    """

    def only_low_e(enable_f: bool = False) -> dict[str, Shape]:
        silent: dict[int, int | None] = dict.fromkeys(STRINGS)
        return {"G": Shape(silent | {6: 3}), "D": Shape(silent | {5: 0})}

    monkeypatch.setattr("ghostfret.scheduler.shapes", only_low_e)
    monkeypatch.setitem(globals(), "shapes", only_low_e)
    slow = replace(CONFIG, press_ms=300, lift_ms=300)
    song = make_song("| G | D G |", 100, "DUDU", "2/4")
    # From beat 2.5 of bar 1 to beat 2 of bar 2 is 1.5 beats, and the move needs
    # 300 lift + 300 press + 20 settle + 40 pick = 660 ms.
    fastest = fastest_bpm(song, slow)
    assert fastest == 136.3  # 90000 / 660, rounded down
    for bpm in (20, 60, 100, 136.3):
        check_invariants(song.with_bpm(bpm), slow, schedule(song.with_bpm(bpm), slow))
    with pytest.raises(ScheduleError):
        schedule(song.with_bpm(136.5), slow)

    # The returning chord starts with a rest, so there is time after the boundary. The press
    # must wait for the lift even though it would like to be ready on the boundary.
    late = make_song("| G | D G |", 130, "D-DU-U-U", "2/4")
    check_invariants(late, slow, schedule(late, slow))


def test_random_songs_and_configs() -> None:
    rng = random.Random(7)
    for _ in range(300):
        config = replace(
            CONFIG,
            press_ms=rng.uniform(5, 200),
            lift_ms=rng.uniform(5, 200),
            settle_ms=rng.uniform(0, 60),
            pick_ms=rng.uniform(5, 90),
            pick_recovery_ms=rng.uniform(0, 90),
            strum_spread_ms=rng.uniform(0, 150),
            lead_in_ms=rng.uniform(0, 600),
            max_hold_ms=1e6,
        )
        bars = " | ".join(" ".join(rng.choices(CHORDS, k=rng.choice((1, 2)))) for _ in range(6))
        check(make_song(f"| {bars} |", rng.uniform(30, 250), rng.choice(PATTERNS[:3])), config)


def test_reports_bar_beat_and_fastest_bpm() -> None:
    # G to C on the A string: finger 2 lifts, finger 3 presses, in one eighth note.
    # Up strum sounds A at +40, down strum sounds it at +0 (C starts on A).
    # Needs 80 press + 20 settle + 40 pick = 140 ms, plus those 40 ms: 180 ms.
    song = make_song("| G | G C |", 200, "DUDUDUDU")
    with pytest.raises(ScheduleError) as caught:
        schedule(song, CONFIG)
    assert [(p.bar, p.beat) for p in caught.value.problems] == [(2, 3)]
    assert caught.value.fastest_bpm == 166.6  # 30000 / 180
    assert "bar 2 beat 3: G to C is too fast on the A string" in str(caught.value)
    assert "fastest bpm that works: 166.6" in str(caught.value)


def test_reports_picker_that_cannot_keep_up() -> None:
    with pytest.raises(ScheduleError, match="picker cannot strike again"):
        schedule(make_song("| E |", 260, "DUDUDUDUDUDUDUDU"), CONFIG)


def test_unsupported_chords_are_named() -> None:
    with pytest.raises(UnplayableChordError, match=r"Bm, F$"):
        schedule(make_song("| G | Bm | F |"), load_config())


def test_long_hold_is_rested_at_a_chord_change() -> None:
    config = replace(CONFIG, max_hold_ms=8000)
    song = make_song("| Em | Am | C | Em | Am | C | Em | Am |", 100)  # D fret 2 in every chord
    timeline = schedule(song, config)
    check_invariants(song, config, timeline)
    presses = [e for e in timeline.events
               if e.kind == "finger_down" and (e.string, e.fret) == (4, 2)]  # fmt: skip
    assert len(presses) > 1
    assert all(e.beat == 1 for e in presses)


def test_long_hold_rests_inside_one_long_chord() -> None:
    config = replace(CONFIG, max_hold_ms=5000)
    song = make_song("|" + " E |" * 12, 100)
    check_invariants(song, config, schedule(song, config))


def test_impossible_hold_is_reported_not_dropped() -> None:
    config = replace(CONFIG, max_hold_ms=100)
    with pytest.raises(ScheduleError, match=r"over the 0\.1 s limit") as caught:
        schedule(make_song("| E | E |"), config)
    assert caught.value.fastest_bpm is None
    assert "no tempo works" in str(caught.value)


def test_a_slower_tempo_can_make_room_for_a_rest() -> None:
    # The strums alone fit up to about 230 bpm, but a rest needs a wider gap.
    config = replace(CONFIG, max_hold_ms=6000)
    song = make_song("|" + " E |" * 16, 210, "DUDUDUDU")
    with pytest.raises(ScheduleError) as caught:
        schedule(song, config)
    fastest = caught.value.fastest_bpm
    assert fastest is not None
    assert fastest < 210
    slower = song.with_bpm(fastest)
    check_invariants(slower, config, schedule(slower, config))


def test_all_fingers_are_up_at_the_end() -> None:
    timeline = schedule(make_song("| E | F |"), CONFIG)
    kinds = [e.kind for e in timeline.events if e.kind != "pick"]
    assert kinds.count("finger_down") == kinds.count("finger_up")
    assert timeline.events[-1].kind == "finger_up"


def test_schedule_is_pure() -> None:
    song = make_song("| G | D |")
    assert schedule(song, CONFIG) == schedule(song, CONFIG)
