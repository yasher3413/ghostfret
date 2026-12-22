# Serial protocol, version 1

Status: design only. The host side is a stub that writes these messages and ignores replies.
There is no firmware. Expect changes once the first servo is on the bench.

## Principle

The host never says "press now". It sends every command ahead of time with a timestamp, and
the ESP32 runs them on its own clock. USB and operating system delays then cannot move a note,
as long as the queue does not run dry.

## Link

- USB serial at the `baud` in `robot.toml`, 8 data bits, no parity, 1 stop bit.
- ASCII lines: `BODY*HH` and a newline. `HH` is the XOR of all bytes in BODY, two hex digits.
- A line with a bad checksum is not run. The ESP32 answers `ERR SUM`.
- One exception: the single byte `!` is the emergency stop. It needs no newline or checksum and
  is acted on the moment it is received, even in the middle of another line. `!` never appears
  in a normal message.

## Clock

Event times are whole microseconds from song start. On `START` the ESP32 records its own
microsecond timer as song time zero. It uses a 64-bit timer (`esp_timer_get_time`), because a
32-bit microsecond counter wraps after about 71 minutes.

The host clock is only used to decide when to top up the queue. The host learns the robot's
position from `POS` replies, so the two clocks never need to agree.

## Host to ESP32

| Message | Meaning |
| --- | --- |
| `HELLO <version>` | Open a session. |
| `LIMIT <ms>` | Set the max hold time. Firmware also has its own fixed upper bound. |
| `BEAT <ms>` | Set the heartbeat timeout. |
| `CLEAR` | Empty the queue. Refused while running. |
| `EV <seq> <t_us> F <string> <fret>` | Press the finger at this string and fret. |
| `EV <seq> <t_us> R <string> <fret>` | Release that finger. |
| `EV <seq> <t_us> P <string> <D or U>` | Move that picker across its string, down or up. |
| `END <count>` | No more events. `count` is how many were sent in total. |
| `START` | Begin. Song time zero is now. |
| `PING` | Heartbeat. |
| `RESET` | Leave the stopped state with an empty queue. |
| `!` | Emergency stop. |

Strings are 6 (low E) to 1 (high E). `seq` starts at 0 and goes up by one. Times never go
down. `t_us` is when the servo command is issued, not when the note sounds: the host has
already subtracted the travel time.

## ESP32 to host

| Message | Meaning |
| --- | --- |
| `READY <version> <fingers> <pickers> <queue size>` | Answer to `HELLO`. |
| `OK <message>` | `LIMIT`, `BEAT`, `CLEAR`, `END` or `RESET` was accepted. |
| `ACK <seq> <free>` | Events up to `seq` are queued. `free` slots remain. |
| `STARTED <timer_us>` | Playback began at this value of the ESP32 timer. |
| `POS <t_us> <seq> <free>` | Answer to `PING`: song time, last event run, free slots. |
| `DONE` | The last event has run. |
| `STOPPED <reason>` | Everything was released. Reasons are listed below. |
| `ERR <reason>` | The message was refused and nothing changed. |

## Filling the queue

1. Send `HELLO`, `LIMIT`, `BEAT`, `CLEAR`.
2. Send events, never more than `free` allows, until the queue holds at least
   `queue_ahead_ms` of music or every event has been sent.
3. Send `START`.
4. Send `PING` at least four times per heartbeat timeout. Use each `POS` to top up the queue.
5. After the last event send `END`. The ESP32 answers `DONE` when it has run them all.

If `ACK` does not arrive, or `ERR SUM` or `ERR SEQ` does, resend from the first event that was
not acknowledged. The ESP32 ignores a `seq` it already has and acknowledges it again.

Nothing is dropped silently. If an event arrives after its time has passed, or the queue runs
dry before `END`, the ESP32 stops with `STOPPED LATE` or `STOPPED DRY`.

## Safety

An all-release turns every fretting servo to its released angle at once, empties the queue and
enters the stopped state. In that state everything except `HELLO` and `RESET` is refused.
All of these cause one:

| Reason | Cause |
| --- | --- |
| `HOST` | `!` was received. |
| `HOLD` | A finger was pressed for longer than `LIMIT`. |
| `BEAT` | Nothing was received for longer than `BEAT` while running. |
| `LATE` | An event arrived after its time. |
| `DRY` | The queue ran empty before `END`. |
| `BUTTON` | The physical stop button was pressed. |

- The hold time counts from the press command to the release command. The scheduler already
  keeps every hold within the same limit, so in normal playing this never fires.
- The hold, heartbeat and stop checks must not depend on the event queue or the serial parser.
  Run them in a separate high priority task and enable the hardware watchdog.
- On power-up and after a watchdog reset, release every finger before anything else.
- `!` depends on a working USB cable and a working ESP32. A real rig also needs a physical
  switch that cuts servo power. The linkage should spring open when power is lost.

## Example

`>` is host to ESP32, `<` is ESP32 to host.

```
> HELLO 1*53
< READY 1 12 6 512*79
> LIMIT 30000*46
< OK LIMIT*71
> BEAT 1000*33
< OK BEAT*36
> CLEAR*59
< OK CLEAR*7D
> EV 0 360000 F 6 3*45
> EV 1 370000 F 5 2*47
> EV 2 390000 F 1 3*4F
> EV 3 460000 P 6 D*20
< ACK 3 508*47
...
> START*40
< STARTED 73400112*63
> PING*10
< POS 1200345 118 377*56
```

`POS 1200345 118 377` would mean: 1.200345 s into the song, event 118 has run, 377 slots free.

## Open questions

- Queue size. 512 is only the number used in the example.
- What a second down stroke in a row means for a picker. The scheduler assumes the pick can
  return without touching the string within `pick_recovery_ms`.
- Servo angles per finger are calibration data and should live in the firmware.
