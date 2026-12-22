# ghostfret

Software for a robot that plays chords on an acoustic guitar (a Yamaha FG800). You write a
song as a small text file. ghostfret works out every servo command the robot would need, tells
you if a change is physically too fast, and shows and plays the result in your browser.

**The robot does not exist yet.** See [what is real](#what-is-simulated-and-what-is-real).

![The simulator playing a G chord](docs/simulator.png)

## Run it

You need [uv](https://docs.astral.sh/uv/). It fetches Python 3.11 or newer if you lack it.

```bash
uv run ghostfret sim songs/porch_light.txt
```

This opens the simulator at `http://127.0.0.1:8000`. Space plays and pauses. Edit the song file
and reload the page to hear the change.

| Command | What it does |
| --- | --- |
| `ghostfret check <song>` | Says if the robot can play it, how fast, and which keys work if not |
| `ghostfret sim <song>` | Shows and plays it in the browser |
| `ghostfret timeline <song>` | Prints every command with its time (`--json` for programs) |

Put `uv run` in front of each. All three accept `--bpm 100`, `--transpose -4` and `--config my_robot.toml`.

## Song files

```
title: Porch Light
bpm: 92
time: 4/4
strum: D-DU-UDU

| G | D | Em | C |
| G D | C |          # two chords share the bar
```

- `strum` covers one bar and repeats. `D` is down, `U` is up, `-` is a rest. Its length must be
  a multiple of the beats per bar.
- `bpm` counts the bottom number of the time signature, so in 6/8 it counts eighth notes.
- Two chords split the bar in half. In 3/4 the first gets two beats and the second gets one.
- `#` starts a comment when it follows a space or starts the line.

Playable chords: E, Em, A, Am, C, D, Dm, G. They need 12 fretting servos. F needs two more and
is off until you set `enable_f = true`. For any other chord, `check` suggests another key.

## Settings

Every robot number is in [`src/ghostfret/robot.toml`](src/ghostfret/robot.toml). **All of them
are guesses until measured.** The fastest playable tempo depends directly on them. Edit the file,
or pass `--config` with a file that holds only the settings you want to change.

## What is simulated and what is real

| Part | Status |
| --- | --- |
| Song format, transposer, scheduler | Real. This is the code the robot will use. |
| Simulator | Draws and plays the scheduler's timeline exactly. The timing numbers in it are guesses. |
| Sound | Synthesized (Karplus-Strong). It is not a recording or a model of an FG800. |
| Serial driver | Stub. It writes the messages in [docs/protocol.md](docs/protocol.md) and reads no replies. Not safe for real servos. |
| Firmware, servos, wiring | Do not exist. [firmware/one_finger](firmware/one_finger/README.md) is a placeholder. |

Things the simulator cannot tell you: whether a servo presses hard enough, whether notes buzz,
how loud the servos are, or whether 12 of them fit around the neck.

The rig has no way to mute a string. When a chord does not use a string that was already
ringing, it keeps ringing, on the robot and in the simulator.

## Development

```bash
uv run pytest
```

```bash
uv run ruff check && uv run ruff format --check && uv run mypy
```

The browser check opens the simulator in Chromium, plays it, and compares every note with the
scheduler's timeline. It needs Playwright for Node.

```bash
node tests/browser/sim_check.cjs
```

Design notes are in [docs/plan.md](docs/plan.md).
