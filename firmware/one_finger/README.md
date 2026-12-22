# one_finger

Home for the single-servo test sketch. There is no firmware here yet.

The sketch should press and release one fretting servo so its real timing can be
measured. Put the results in `src/ghostfret/robot.toml`:

| Measure | Setting |
| --- | --- |
| Command sent until the string is held cleanly against the fret | `press_ms` |
| Command sent until the finger is fully clear of the string | `lift_ms` |
| Extra wait until the note stops buzzing | `settle_ms` |
| How long a finger can hold before the servo gets hot | `max_hold_ms` |

Filming at 240 frames per second gives about 4 ms of resolution. Measure many presses
and use the slowest, not the average.
