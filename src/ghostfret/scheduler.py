"""Turn a song into the exact list of servo commands.

`schedule` is a pure function: same song and config in, same timeline out.

Every string is scheduled on its own, since no servo touches two strings. Between two
consecutive picks on a string, all finger movement on it must fit inside this window:

    first pick sounds | lift and press | settle | picker moves | second pick sounds

See docs/plan.md for the reasoning behind the rules.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from ghostfret.chords import STRING_NAMES, STRINGS, Shape, shapes
from ghostfret.config import RobotConfig
from ghostfret.song import ChordSpan, Song, Strum

Kind = Literal["finger_up", "finger_down", "pick"]

_KIND_ORDER: dict[str, int] = {"finger_up": 0, "finger_down": 1, "pick": 2}
_EPSILON_MS = 1e-6
_LOWEST_BPM = 10.0


@dataclass(frozen=True)
class Event:
    """One servo command, sent at `t_ms` and physically finished at `done_ms`.

    For a pick, `done_ms` is when the string sounds. `bar`, `beat` and `chord` say
    what the command is for, so they can be later in the song than the command itself.
    """

    t_ms: float
    done_ms: float
    kind: Kind
    string: int
    fret: int | None
    direction: str | None
    bar: int
    beat: float
    chord: str


@dataclass(frozen=True)
class Mark:
    """A beat or a chord start, for display."""

    t_ms: float
    bar: int
    beat: float
    chord: str


@dataclass(frozen=True)
class Timeline:
    title: str
    bpm: float
    events: tuple[Event, ...]
    beats: tuple[Mark, ...]
    chords: tuple[Mark, ...]
    duration_ms: float


@dataclass(frozen=True)
class Problem:
    """Something the robot cannot physically do at this tempo."""

    bar: int
    beat: float
    message: str
    max_bpm: float | None
    """Fastest bpm that clears this problem, if slowing down is known to help."""

    def __str__(self) -> str:
        return f"bar {self.bar} beat {self.beat:g}: {self.message}"


class UnplayableChordError(ValueError):
    """The song uses chords the robot has no shape for."""

    def __init__(self, chords: tuple[str, ...]) -> None:
        super().__init__(f"unsupported chords: {', '.join(chords)}")
        self.chords = chords


class ScheduleError(ValueError):
    """The song cannot be played as written. Nothing is dropped to make it fit."""

    def __init__(self, bpm: float, problems: tuple[Problem, ...], fastest: float | None) -> None:
        self.bpm = bpm
        self.problems = problems
        self.fastest_bpm = fastest
        lines = [f"cannot be played at {bpm:g} bpm", *(f"  {p}" for p in problems)]
        lines.append(
            f"  fastest bpm that works: {fastest:g}"
            if fastest is not None
            else "  no tempo works with these settings"
        )
        super().__init__("\n".join(lines))


@dataclass(frozen=True)
class _Pick:
    strum: Strum
    offset_ms: float
    """Delay after the beat, from the strum spread."""


@dataclass
class _Hold:
    """A finger resting on a string from the command to press until the command to lift."""

    string: int
    fret: int
    down_ms: float
    down_for: ChordSpan
    up_ms: float = math.inf
    up_for: ChordSpan | None = None


class _Planner:
    """Shared state for scheduling one song at one tempo."""

    def __init__(self, song: Song, config: RobotConfig) -> None:
        self.song = song
        self.config = config
        self.spans = song.spans()
        self.strums = song.strums()
        table = shapes(config.enable_f)
        missing = dict.fromkeys(s.chord.name for s in self.spans if s.chord.shape_name not in table)
        if missing:
            raise UnplayableChordError(tuple(missing))
        self.shapes: list[Shape] = [table[s.chord.shape_name] for s in self.spans]
        self.beat_ms = 60_000 / song.bpm
        self.first_beat_ms = max(
            config.lead_in_ms, config.press_ms + config.settle_ms + config.pick_ms
        )
        self.picks = {string: self._picks_on(string) for string in STRINGS}

    def _picks_on(self, string: int) -> list[_Pick]:
        picks = []
        for strum in self.strums:
            order = self.shapes[strum.span].sounded
            if strum.direction == "U":
                order = order[::-1]
            if string in order:
                picks.append(_Pick(strum, order.index(string) * self.config.string_gap_ms))
        return picks

    def at(self, beats: float) -> float:
        return self.first_beat_ms + beats * self.beat_ms

    def sound(self, pick: _Pick) -> float:
        return self.at(float(pick.strum.at)) + pick.offset_ms

    def command(self, pick: _Pick) -> float:
        return self.sound(pick) - self.config.pick_ms

    def ready_by(self, pick: _Pick) -> float:
        """When every finger on the string must have stopped moving."""
        return self.command(pick) - self.config.settle_ms

    def finger(self, string: int, span: int) -> int | None:
        return self.shapes[span].finger_on(string)

    def _finger_move_ms(self, string: int, before: _Pick, after: _Pick) -> float:
        """Time the fingers on this string need between two consecutive picks."""
        first, last = before.strum.span, after.strum.span
        old, new = self.finger(string, first), self.finger(string, last)
        if old == new:
            # The string can be x in a chord between the two, which lifts the finger.
            lifted = old and any(self.finger(string, i) != old for i in range(first + 1, last))
            return self.config.lift_ms + self.config.press_ms if lifted else 0
        return max(self.config.lift_ms if old else 0, self.config.press_ms if new else 0)

    def tempo_problems(self) -> tuple[list[Problem], float]:
        """Moves that do not fit, and the fastest bpm at which every move fits."""
        config = self.config
        worst: dict[tuple[int, float, bool], tuple[float, Problem]] = {}
        fastest = math.inf
        for string in STRINGS:
            for before, after in pairwise(self.picks[string]):
                move = self._finger_move_ms(string, before, after)
                need = config.pick_ms + max(
                    config.pick_recovery_ms, move + config.settle_ms if move else 0
                )
                beats = float(after.strum.at - before.strum.at)
                # beats * 60000 / bpm + (after.offset - before.offset) >= need
                need_beats_ms = need - (after.offset_ms - before.offset_ms)
                if need_beats_ms <= 0:
                    continue
                max_bpm = beats * 60_000 / need_beats_ms
                fastest = min(fastest, max_bpm)
                have = self.sound(after) - self.sound(before)
                if have >= need - _EPSILON_MS:
                    continue
                fingers = move and move + config.settle_ms > config.pick_recovery_ms
                span = self.spans[after.strum.span]
                if fingers:
                    bar, beat = span.bar, float(span.beat)
                    old = self.spans[before.strum.span].chord.name
                    what = f"{old} to {span.chord.name} is too fast on the {STRING_NAMES[string]}"
                    what += " string"
                else:
                    bar, beat = after.strum.bar, float(after.strum.beat)
                    what = f"the {STRING_NAMES[string]} picker cannot strike again in time"
                message = (
                    f"{what} (needs {need:.0f} ms between picks, has {have:.0f} ms, "
                    f"works up to {_round_down(max_bpm):g} bpm)"
                )
                key = (bar, beat, bool(fingers))
                if key not in worst or max_bpm < worst[key][0]:
                    worst[key] = max_bpm, Problem(bar, beat, message, max_bpm)
        problems = sorted((p for _, p in worst.values()), key=lambda p: (p.bar, p.beat))
        return problems, fastest

    def holds(self) -> tuple[list[_Hold], list[Problem]]:
        """Every press and lift. Only valid if there are no tempo problems."""
        holds: list[_Hold] = []
        problems: list[Problem] = []
        end_ms = max(
            self.at(len(self.song.bars) * self.song.beats_per_bar),
            max(self.sound(p) for picks in self.picks.values() for p in picks)
            + self.config.ring_out_ms,
        )
        for string in STRINGS:
            for hold in self._holds_on(string, end_ms):
                rested, problem = self._with_rests(hold)
                holds += rested
                if problem:
                    problems.append(problem)
        return holds, problems

    def _holds_on(self, string: int, end_ms: float) -> Iterable[_Hold]:
        config = self.config
        current: _Hold | None = None
        previous: _Pick | None = None
        for pick in self.picks[string]:
            if previous is not None and previous.strum.span == pick.strum.span:
                previous = pick
                continue
            span = pick.strum.span
            fret = self.finger(string, span)
            earliest = self.sound(previous) if previous else 0.0
            ready = self.ready_by(pick)

            if current is not None and previous is not None:
                after = previous.strum.span + 1
                if self.finger(string, after) == current.fret:
                    previous = pick
                    continue
                again = config.press_ms if fret == current.fret else 0
                latest = min(self.at(float(self.spans[after].start)), ready - again)
                current.up_ms = max(earliest, latest - config.lift_ms)
                current.up_for = self.spans[after]
                yield current
                if fret == current.fret:
                    earliest = current.up_ms + config.lift_ms
                current = None

            if fret is not None:
                target = min(self.at(float(self.spans[span].start)), ready)
                down = max(earliest, target - config.press_ms)
                current = _Hold(string, fret, down, self.spans[span])
            previous = pick

        if current is not None and previous is not None:
            after = previous.strum.span + 1
            current.up_ms, current.up_for = end_ms, self.spans[-1]
            if after < len(self.spans):
                change = self.at(float(self.spans[after].start))
                current.up_ms = max(self.sound(previous), change - config.lift_ms)
                current.up_for = self.spans[after]
            yield current

    def _with_rests(self, hold: _Hold) -> tuple[list[_Hold], Problem | None]:
        """Split a hold longer than the safety limit by re-pressing between two strums."""
        config = self.config
        picks = [p for p in self.picks[hold.string] if hold.down_ms < self.sound(p) <= hold.up_ms]
        parts = []
        while hold.up_ms - hold.down_ms > config.max_hold_ms:
            best: tuple[bool, float, _Pick] | None = None
            for before, after in pairwise(picks):
                up = self.ready_by(after) - config.press_ms - config.lift_ms
                if up < self.sound(before) or self.sound(before) < hold.down_ms:
                    continue
                if up - hold.down_ms > config.max_hold_ms:
                    break
                # A rest is least noticeable at a chord change, so prefer the latest of those.
                best = max(
                    best or (False, -1.0, after),
                    (before.strum.span != after.strum.span, up, after),
                    key=lambda option: option[:2],
                )
            if best is None:
                span = hold.down_for
                message = (
                    f"the finger on {STRING_NAMES[hold.string]} fret {hold.fret} stays down for "
                    f"{(hold.up_ms - hold.down_ms) / 1000:.1f} s, over the "
                    f"{config.max_hold_ms / 1000:g} s limit, with no gap long enough to rest it"
                )
                return [], Problem(span.bar, float(span.beat), message, None)
            _, up, after = best
            span = self.spans[after.strum.span]
            parts.append(_Hold(hold.string, hold.fret, hold.down_ms, hold.down_for, up, span))
            hold = _Hold(hold.string, hold.fret, up + config.lift_ms, span, hold.up_ms, hold.up_for)
        return [*parts, hold], None

    def timeline(self, holds: list[_Hold]) -> Timeline:
        config = self.config
        events = []
        for hold in holds:
            assert hold.up_for is not None
            moves: tuple[tuple[Kind, float, float, ChordSpan], ...] = (
                ("finger_down", hold.down_ms, config.press_ms, hold.down_for),
                ("finger_up", hold.up_ms, config.lift_ms, hold.up_for),
            )
            for kind, t_ms, length, span in moves:
                place = (span.bar, float(span.beat), span.chord.name)
                events.append(
                    Event(
                        round(t_ms, 3),
                        round(t_ms + length, 3),
                        kind,
                        hold.string,
                        hold.fret,
                        None,
                        *place,
                    )
                )
        for string, picks in self.picks.items():
            for pick in picks:
                strum = pick.strum
                events.append(
                    Event(
                        round(self.command(pick), 3),
                        round(self.sound(pick), 3),
                        "pick",
                        string,
                        None,
                        strum.direction,
                        strum.bar,
                        float(strum.beat),
                        self.spans[strum.span].chord.name,
                    )
                )
        events.sort(key=lambda e: (e.t_ms, _KIND_ORDER[e.kind], -e.string, e.fret or 0))
        chords = tuple(
            Mark(round(self.at(float(s.start)), 3), s.bar, float(s.beat), s.chord.name)
            for s in self.spans
        )
        beats = []
        for index in range(len(self.song.bars) * self.song.beats_per_bar):
            bar, beat = divmod(index, self.song.beats_per_bar)
            chord = [s.chord.name for s in self.spans if s.start <= index][-1]
            beats.append(Mark(round(self.at(index), 3), bar + 1, beat + 1, chord))
        end = self.at(len(self.song.bars) * self.song.beats_per_bar)
        duration = max(end, *(e.done_ms for e in events))
        return Timeline(
            self.song.title,
            self.song.bpm,
            tuple(events),
            tuple(beats),
            chords,
            round(duration, 3),
        )


def _round_down(bpm: float) -> float:
    return math.floor(bpm * 10 + _EPSILON_MS) / 10


def schedule(song: Song, config: RobotConfig) -> Timeline:
    """Return the sorted timeline, or raise with every place the song cannot be played."""
    planner = _Planner(song, config)
    problems, _ = planner.tempo_problems()
    if not problems:
        holds, problems = planner.holds()
        if not problems:
            return planner.timeline(holds)
    raise ScheduleError(song.bpm, tuple(problems), fastest_bpm(song, config))


def fastest_bpm(song: Song, config: RobotConfig) -> float | None:
    """Fastest bpm, to 0.1, at which the whole song can be scheduled.

    Returns None if no tempo works, and infinity if tempo never matters (a single strum).
    """
    _, limit = _Planner(song, config).tempo_problems()
    if math.isinf(limit):
        return limit
    bpm = _round_down(limit)
    # Holding limits are not linear in tempo, so search downward if they get in the way.
    while bpm > 0:
        planner = _Planner(song.with_bpm(bpm), config)
        if not planner.tempo_problems()[0] and not planner.holds()[1]:
            return bpm
        if bpm <= _LOWEST_BPM:
            break
        bpm = max(_LOWEST_BPM, _round_down(bpm - 1))
    return None
