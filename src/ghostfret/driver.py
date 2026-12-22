"""Where a timeline goes: the simulator, or the ESP32 over serial."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from ghostfret.chords import OPEN_MIDI, STRING_NAMES, STRINGS, positions
from ghostfret.config import RobotConfig
from ghostfret.scheduler import Event, Timeline

PROTOCOL_VERSION = 1


class DriverError(RuntimeError):
    """A command was sent in a state where the robot must refuse it."""


class Driver(ABC):
    """The states are the same for every driver.

    idle -> load -> loaded -> start -> running. `emergency_stop` works in any state and
    leads to stopped, where everything except `reset` is refused.
    """

    def __init__(self) -> None:
        self.state = "idle"

    def load(self, timeline: Timeline) -> None:
        """Replace whatever was queued with this timeline. Nothing moves yet."""
        if self.state not in ("idle", "loaded"):
            raise DriverError(f"cannot load while {self.state}")
        self._load(timeline)
        self.state = "loaded"

    def start(self) -> None:
        """Begin running the loaded timeline."""
        if self.state != "loaded":
            raise DriverError(f"cannot start while {self.state}, load a timeline first")
        self._start()
        self.state = "running"

    def emergency_stop(self) -> None:
        """Release every finger now, drop all queued events, and refuse to move until reset."""
        self.state = "stopped"
        self._emergency_stop()

    def reset(self) -> None:
        """Leave the stopped state. The queue stays empty."""
        self._reset()
        self.state = "idle"

    @abstractmethod
    def _load(self, timeline: Timeline) -> None: ...

    @abstractmethod
    def _start(self) -> None: ...

    @abstractmethod
    def _emergency_stop(self) -> None: ...

    @abstractmethod
    def _reset(self) -> None: ...


class SimDriver(Driver):
    """Logs every call and hands the loaded timeline to the web page unchanged."""

    def __init__(self, config: RobotConfig) -> None:
        super().__init__()
        self.config = config
        self.log: list[str] = []
        self.timeline: Timeline | None = None

    def _load(self, timeline: Timeline) -> None:
        self.timeline = timeline
        self.log.append(f"load {timeline.title!r}, {len(timeline.events)} events")
        self.log += [format_event(event) for event in timeline.events]

    def _start(self) -> None:
        self.log.append("start")

    def _emergency_stop(self) -> None:
        self.timeline = None
        self.log.append("emergency stop, all fingers released")

    def _reset(self) -> None:
        self.timeline = None
        self.log.append("reset")

    def payload(self) -> dict[str, Any]:
        """Everything the page needs: the rig, and the timeline exactly as received."""
        if self.timeline is None:
            raise DriverError("no timeline is loaded")
        return {
            "rig": {
                "strings": [
                    {"string": s, "name": STRING_NAMES[s], "midi": OPEN_MIDI[s]} for s in STRINGS
                ],
                "positions": [list(p) for p in positions(self.config.enable_f)],
            },
            "timeline": asdict(self.timeline),
        }


class SerialDriver(Driver):
    """STUB. Encodes docs/protocol.md but has never talked to an ESP32.

    It writes through `write`, so it can be tested without a port. It does not read replies,
    which means no flow control, no late-event handling and no heartbeat yet. Do not connect
    it to real servos until those exist.
    """

    def __init__(self, write: Callable[[bytes], object], config: RobotConfig) -> None:
        super().__init__()
        self._write = write
        self.config = config

    def _send(self, body: str) -> None:
        self._write(frame(body))

    def _load(self, timeline: Timeline) -> None:
        self._send(f"HELLO {PROTOCOL_VERSION}")
        self._send(f"LIMIT {round(self.config.max_hold_ms)}")
        self._send(f"BEAT {round(self.config.heartbeat_timeout_ms)}")
        self._send("CLEAR")
        for number, event in enumerate(timeline.events):
            self._send(encode_event(number, event))
        self._send(f"END {len(timeline.events)}")

    def _start(self) -> None:
        self._send("START")

    def _emergency_stop(self) -> None:
        self._write(b"!")

    def _reset(self) -> None:
        self._send("RESET")


def frame(body: str) -> bytes:
    """Add the checksum (XOR of all body bytes, two hex digits) and the newline."""
    data = body.encode("ascii")
    checksum = 0
    for byte in data:
        checksum ^= byte
    return data + f"*{checksum:02X}\n".encode("ascii")


def encode_event(number: int, event: Event) -> str:
    """One queued command, with its time in whole microseconds from song start."""
    if event.kind == "pick":
        action = f"P {event.string} {event.direction}"
    else:
        action = f"{'F' if event.kind == 'finger_down' else 'R'} {event.string} {event.fret}"
    return f"EV {number} {round(event.t_ms * 1000)} {action}"


def format_event(event: Event) -> str:
    """One readable line of the timeline."""
    if event.kind == "pick":
        action = f"pick         {STRING_NAMES[event.string]:<6} {event.direction}"
    else:
        action = f"{event.kind.replace('_', ' '):<12} {STRING_NAMES[event.string]:<6} {event.fret}"
    return (
        f"{event.t_ms:10.1f}  {event.done_ms:10.1f}  {action}   "
        f"bar {event.bar} beat {event.beat:g} {event.chord}"
    )
