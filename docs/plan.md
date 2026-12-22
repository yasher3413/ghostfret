# Plan

## Goal

Turn a small text song file into the exact list of servo commands a guitar robot
would run, and show and play that list in a browser before any hardware exists.

## Shape

```
song file -> song.py -> transpose.py -> scheduler.py -> Timeline -> driver
                                             ^                       |- SimDriver -> web page
                                             |                       |- SerialDriver -> ESP32 (stub)
                                       robot.toml (all numbers)
```

- `chords.py`: chord shapes and the finger positions they need.
- `song.py`: parser. Every error carries a line number.
- `transpose.py`: finds keys where every chord is playable.
- `config.py` and `robot.toml`: the only home for timing numbers.
- `scheduler.py`: pure function, song + config to a sorted timeline.
- `driver.py`: driver interface, simulator/log driver, serial stub.
- `server.py` and `web/`: serves the page and the timeline to it.
- `cli.py`: `check`, `sim`, `timeline`.

## Scheduling decisions

1. An event has a command time (`t_ms`) and a finish time (`done_ms`). For a pick,
   `done_ms` is the moment the string sounds. The page needs no servo numbers.
2. The first string of a strum sounds exactly on the beat. The rest follow, spaced
   by the strum spread. Strings marked x are skipped and leave no gap.
3. Each string is scheduled on its own, because no servo touches two strings. For two
   consecutive picks on a string, any finger movement must start after the first one
   sounds and settle before the picker starts moving for the second.
4. Fingers aim to be ready on the chord boundary. If the previous strum is too close,
   they move later, as long as they still settle before that string's next pick.
5. Two fingers on the same string may move at the same time (one lifts, one presses).
6. Every limit is linear in beat length, so the fastest bpm is solved directly and
   then checked by scheduling the song again at that tempo.
7. A finger that would exceed the max hold time is lifted and pressed again between
   two strums. This is the only exception to "keep a shared finger down". Without
   it the firmware safety limit would release the finger in the middle of a song.

## Tempo in the simulator

Servos do not get faster when the song does, so playback speed cannot simply be
scaled. A tempo change asks Python for a new timeline. This is why `ghostfret sim`
runs a tiny local server instead of opening the HTML file directly.

## Order of work

1. Chords, config, song format
2. Transposer
3. Scheduler, with invariant tests over all chord pairs and tempos
4. Drivers and `docs/protocol.md`
5. CLI
6. Simulator, checked in a real browser
7. README

Out of scope: live listening, chord extraction from audio, machine learning, ESP32 firmware.
