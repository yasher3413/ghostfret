from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from ghostfret.cli import main
from ghostfret.config import load_config
from ghostfret.server import make_server
from ghostfret.song import load_song

SONGS = Path(__file__).parent.parent / "songs"


@pytest.mark.parametrize("name", ["porch_light", "paper_boats"])
def test_example_songs_are_playable(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(SONGS / f"{name}.txt")]) == 0
    assert "Playable. Fastest bpm that works:" in capsys.readouterr().out


def test_check_suggests_a_key_that_then_works(capsys: pytest.CaptureFixture[str]) -> None:
    song = str(SONGS / "needs_transpose.txt")
    assert main(["check", song]) == 1
    err = capsys.readouterr().err
    assert "unsupported chords: B, F#, G#m" in err
    assert "add: --transpose -4" in err
    assert "up 1 semitone: C G Am F" in err  # the F shape would allow a closer key
    assert main(["check", song, "--transpose", "-4"]) == 0


def test_no_key_works(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "song.txt"
    path.write_text("title: T\nbpm: 90\ntime: 4/4\nstrum: DDDD\n| G | D7 |\n")
    assert main(["check", str(path)]) == 1
    assert "as written: G D7  (fails: D7)" in capsys.readouterr().err


def test_errors_name_the_file_and_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "song.txt"
    path.write_text("title: T\nbpm: x\n")
    assert main(["timeline", str(path)]) == 1
    assert "song.txt, line 2: bpm must be a number" in capsys.readouterr().err
    assert main(["check", str(tmp_path / "missing.txt")]) == 1


def test_too_fast_is_reported(capsys: pytest.CaptureFixture[str]) -> None:
    song = str(SONGS / "porch_light.txt")
    assert main(["check", song, "--bpm", "300"]) == 1
    assert "fastest bpm that works" in capsys.readouterr().err


def test_timeline_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["timeline", str(SONGS / "porch_light.txt"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["events"]


@pytest.fixture
def url() -> Iterator[str]:
    server = make_server(lambda: (load_song(SONGS / "porch_light.txt"), load_config()), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_server(url: str) -> None:
    for page in ("/", "/style.css", "/app.js", "/guitar.js", "/pluck.js"):
        assert urllib.request.urlopen(url + page).status == 200
    data = json.load(urllib.request.urlopen(url + "/timeline?bpm=70"))
    assert data["timeline"]["bpm"] == 70
    for query, status in (("bpm=300", 422), ("bpm=abc", 400), ("bpm=nan", 400), ("bpm=0", 400)):
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(f"{url}/timeline?{query}")
        assert caught.value.code == status
        assert json.load(caught.value)["error"]
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(url + "/../cli.py")
