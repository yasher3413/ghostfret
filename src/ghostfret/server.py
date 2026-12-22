"""Local web server for the simulator. It only listens on this machine."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ghostfret.config import RobotConfig
from ghostfret.driver import SimDriver
from ghostfret.scheduler import ScheduleError, fastest_bpm, schedule
from ghostfret.song import Song

SongLoader = Callable[[], tuple[Song, RobotConfig]]

_PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/guitar.js": ("guitar.js", "text/javascript; charset=utf-8"),
    "/pluck.js": ("pluck.js", "text/javascript; charset=utf-8"),
}


def simulate(song: Song, config: RobotConfig) -> dict[str, Any]:
    """Run the song through the simulator driver and describe the result for the page."""
    driver = SimDriver(config)
    driver.load(schedule(song, config))
    fastest = fastest_bpm(song, config)
    return driver.payload() | {
        "song": {
            "beats_per_bar": song.beats_per_bar,
            "fastest_bpm": fastest if fastest and math.isfinite(fastest) else None,
        }
    }


def respond(load: SongLoader, query: str) -> tuple[HTTPStatus, dict[str, Any]]:
    """Answer /timeline. The song is read again each time, so edits show up on reload."""
    try:
        song, config = load()
        values = parse_qs(query).get("bpm")
        if values:
            song = song.with_bpm(float(values[0]))
        return HTTPStatus.OK, simulate(song, config)
    except ScheduleError as error:
        return HTTPStatus.UNPROCESSABLE_ENTITY, {
            "error": f"The robot cannot play this at {error.bpm:g} bpm.",
            "problems": [str(problem) for problem in error.problems],
            "fastest_bpm": error.fastest_bpm,
        }
    except (ValueError, OSError) as error:
        return HTTPStatus.BAD_REQUEST, {
            "error": str(error),
            "problems": [],
            "fastest_bpm": None,
        }


def make_server(load: SongLoader, port: int) -> ThreadingHTTPServer:
    web = resources.files("ghostfret").joinpath("web")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path == "/timeline":
                status, payload = respond(load, url.query)
                body = json.dumps(payload).encode()
                self._reply(status, "application/json", body)
            elif url.path in _PAGES:
                name, content_type = _PAGES[url.path]
                self._reply(HTTPStatus.OK, content_type, web.joinpath(name).read_bytes())
            else:
                self._reply(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found\n")

        def _reply(self, status: HTTPStatus, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
