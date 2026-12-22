"""Command line: ghostfret check, sim and timeline."""

from __future__ import annotations

import argparse
import json
import math
import sys
import webbrowser
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from ghostfret.chords import positions, shapes
from ghostfret.config import ConfigError, RobotConfig, load_config
from ghostfret.driver import format_event
from ghostfret.scheduler import ScheduleError, UnplayableChordError, fastest_bpm, schedule
from ghostfret.server import make_server
from ghostfret.song import Song, SongError, load_song
from ghostfret.transpose import KeyOption, analyze_keys


def _shift_name(semitones: int) -> str:
    if semitones == 0:
        return "as written"
    plural = "" if abs(semitones) == 1 else "s"
    return f"{'up' if semitones > 0 else 'down'} {abs(semitones)} semitone{plural}"


def key_advice(song: Song, config: RobotConfig) -> str:
    """Explain which chords are unsupported and which keys would work."""
    report = analyze_keys(song, shapes(config.enable_f))
    lines = [f"unsupported chords: {', '.join(report.original.failing)}"]
    if report.playable:
        lines.append("Every chord is playable if you move the song:")
        for index, option in enumerate(report.playable):
            note = "  (closest)" if index == 0 else ""
            lines.append(f"  {_shift_name(option.semitones)}: {' '.join(option.chords)}{note}")
        lines.append(f"To use the closest, add: --transpose {report.playable[0].semitones}")
    else:
        lines.append("No key makes every chord playable. The nearest misses:")
        for option in report.nearest_miss:
            lines.append(
                f"  {_shift_name(option.semitones)}: {' '.join(option.chords)}"
                f"  (fails: {', '.join(option.failing)})"
            )
    if not config.enable_f:
        with_f: Sequence[KeyOption] = analyze_keys(song, shapes(enable_f=True)).playable
        if with_f and (
            not report.playable or abs(with_f[0].semitones) < abs(report.playable[0].semitones)
        ):
            lines.append(
                f"With the optional F shape (enable_f = true): "
                f"{_shift_name(with_f[0].semitones)}: {' '.join(with_f[0].chords)}"
            )
    return "\n".join(lines)


def _load(args: argparse.Namespace) -> tuple[Song, RobotConfig]:
    config = load_config(args.config)
    song = load_song(args.song).transposed(args.transpose)
    if args.bpm is not None:
        song = song.with_bpm(args.bpm)
    return song, config


def _check(args: argparse.Namespace) -> None:
    song, config = _load(args)
    print(
        f"{song.title}: {len(song.bars)} bars, {song.beats_per_bar}/{song.beat_unit}, "
        f"{song.bpm:g} bpm, strum {song.strum}"
    )
    print(f"Chords: {' '.join(song.chord_names())}")
    timeline = schedule(song, config)
    used = {(e.string, e.fret) for e in timeline.events if e.kind == "finger_down"}
    print(f"Fingers used: {len(used)} of {len(positions(config.enable_f))}")
    fastest = fastest_bpm(song, config)
    if fastest is not None and math.isfinite(fastest):
        print(f"Playable. Fastest bpm that works: {fastest:g}")
    else:
        print("Playable at any bpm.")


def _timeline(args: argparse.Namespace) -> None:
    timeline = schedule(*_load(args))
    if args.json:
        print(json.dumps(asdict(timeline), indent=1))
        return
    print(f"{timeline.title}, {timeline.bpm:g} bpm, {timeline.duration_ms / 1000:.1f} s")
    print("   send ms     done ms  command")
    for event in timeline.events:
        print(format_event(event))


def _sim(args: argparse.Namespace) -> None:
    schedule(*_load(args))  # fail here, in the terminal, before opening a page
    server = make_server(lambda: _load(args), args.port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Simulator running at {url}  (Ctrl+C to quit)", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ghostfret", description="Guitar robot chord player.")
    commands = parser.add_subparsers(required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("song", type=Path, help="song file")
    common.add_argument("--config", type=Path, help="TOML file with settings to override")
    common.add_argument("--bpm", type=float, help="use this tempo instead of the song's")
    common.add_argument(
        "--transpose", type=int, default=0, metavar="N", help="shift every chord by N semitones"
    )

    check = commands.add_parser("check", parents=[common], help="can the robot play this song?")
    check.set_defaults(run=_check)
    sim = commands.add_parser("sim", parents=[common], help="watch and hear it in the browser")
    sim.add_argument("--port", type=int, default=8000, help="0 picks a free port")
    sim.add_argument("--no-open", action="store_true", help="do not open a browser")
    sim.set_defaults(run=_sim)
    timeline = commands.add_parser("timeline", parents=[common], help="print every command")
    timeline.add_argument("--json", action="store_true", help="machine readable output")
    timeline.set_defaults(run=_timeline)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        args.run(args)
    except BrokenPipeError:
        sys.stderr.close()  # piped into head or similar
        return 0
    except UnplayableChordError:
        song, config = _load(args)
        print(key_advice(song, config), file=sys.stderr)
        return 1
    except SongError as error:
        print(f"{args.song}, {error}", file=sys.stderr)
        return 1
    except (ConfigError, ScheduleError, ValueError, OSError) as error:
        print(f"ghostfret: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
