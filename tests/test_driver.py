from __future__ import annotations

import json

import pytest

from ghostfret.config import load_config
from ghostfret.driver import Driver, DriverError, SerialDriver, SimDriver, frame
from ghostfret.scheduler import Timeline, schedule
from ghostfret.song import parse_song

CONFIG = load_config()


@pytest.fixture
def timeline() -> Timeline:
    text = "title: T\nbpm: 100\ntime: 4/4\nstrum: D-DU-UDU\n| G | D |"
    return schedule(parse_song(text), CONFIG)


def test_sim_payload_is_the_timeline_unchanged(timeline: Timeline) -> None:
    driver = SimDriver(CONFIG)
    driver.load(timeline)
    payload = json.loads(json.dumps(driver.payload()))
    events = payload["timeline"]["events"]
    assert [(e["t_ms"], e["done_ms"], e["kind"], e["string"]) for e in events] == [
        (e.t_ms, e.done_ms, e.kind, e.string) for e in timeline.events
    ]
    assert len(payload["rig"]["positions"]) == 12
    assert len(driver.log) == 1 + len(timeline.events)


@pytest.mark.parametrize("kind", ["sim", "serial"])
def test_emergency_stop_blocks_everything_until_reset(kind: str, timeline: Timeline) -> None:
    driver: Driver = SimDriver(CONFIG) if kind == "sim" else SerialDriver(lambda _: None, CONFIG)
    with pytest.raises(DriverError):
        driver.start()
    driver.load(timeline)
    driver.start()
    driver.emergency_stop()
    for call in (driver.start, lambda: driver.load(timeline)):
        with pytest.raises(DriverError):
            call()
    driver.reset()
    with pytest.raises(DriverError):
        driver.start()  # the old timeline must not survive a stop
    driver.load(timeline)
    driver.start()


def test_serial_bytes_follow_the_protocol(timeline: Timeline) -> None:
    sent: list[bytes] = []
    driver = SerialDriver(sent.append, CONFIG)
    driver.load(timeline)
    driver.start()
    driver.emergency_stop()
    bodies = [line.split(b"*")[0].decode() for line in sent[:-1]]
    assert bodies[:4] == ["HELLO 1", "LIMIT 30000", "BEAT 1000", "CLEAR"]
    assert bodies[-2:] == [f"END {len(timeline.events)}", "START"]
    assert sent[-1] == b"!"

    events = [body.split() for body in bodies if body.startswith("EV")]
    assert [int(e[1]) for e in events] == list(range(len(timeline.events)))
    times = [int(e[2]) for e in events]
    assert times == sorted(times)
    # G: low E fret 3 goes down first, then the A string, then it all gets strummed.
    assert events[0][3:] == ["F", "6", "3"]
    assert ["P", "6", "D"] in [e[3:] for e in events]
    assert ["R", "6", "3"] in [e[3:] for e in events]


def test_checksum() -> None:
    assert frame("START") == b"START*%02X\n" % (0x53 ^ 0x54 ^ 0x41 ^ 0x52 ^ 0x54)


def test_protocol_document_example_is_correct() -> None:
    from pathlib import Path

    text = (Path(__file__).parent.parent / "docs" / "protocol.md").read_text(encoding="utf-8")
    examples = [line for line in text.splitlines() if "*" in line and line[-3:-2] == "*"]
    assert len(examples) >= 5
    for line in examples:
        body = line[:-3].removeprefix("> ").removeprefix("< ")
        assert frame(body).decode().strip() == line.removeprefix("> ").removeprefix("< ")
