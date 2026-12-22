// Plays a timeline that Python already worked out. A new tempo means a new timeline from
// Python. This file only decides where the playhead is, never when a servo should move.

import { createGuitar, createStrip, fingerDepth, lastAt } from "./guitar.js";
import { midiToHz, renderPluck } from "./pluck.js";

const AUDIO_AHEAD_MS = 1500; // queued sound, long enough to survive a throttled background tab
const DAMP_S = 0.02; // fade when a moving finger or a new pick silences a string
const NOTE_S = 5;

const $ = (id) => document.getElementById(id);

let data = null; // the reply from /timeline
let tracks = null; // its events, grouped for drawing and sound
let drawGuitar = null;
let drawStrip = null;
let barButtons = [];

let audio = null;
let output = null;
const notes = new Map(); // midi note to AudioBuffer
let voices = [];
let nextSound = 0;

let playing = false;
let position = 0;
let anchor = 0; // audio clock time at which `position` was true
let request = 0;

// Group events. The only thing worked out here is which fret sounds, by looking at which
// finger is actually down when the picker lands.
function buildTracks({ rig, timeline }) {
  const perString = () => new Map(rig.strings.map((s) => [s.string, []]));
  const built = { fingers: new Map(), holds: perString(), picks: perString(), sounds: perString(), queue: [] };
  for (const event of timeline.events) {
    if (event.kind === "pick") {
      built.picks.get(event.string).push(event);
      continue;
    }
    const key = `${event.string}:${event.fret}`;
    if (!built.fingers.has(key)) built.fingers.set(key, []);
    const moves = built.fingers.get(key);
    moves.push(event);
    if (event.kind === "finger_up") built.holds.get(event.string).push({ down: moves.at(-2), up: event });
  }
  for (const event of timeline.events) {
    let sound;
    if (event.kind === "pick") {
      const down = rig.positions.filter(([string, fret]) =>
        string === event.string && fingerDepth(built.fingers.get(`${string}:${fret}`) ?? [], event.done_ms) === 1);
      sound = { at: event.done_ms, pick: true, fret: Math.max(0, ...down.map(([, fret]) => fret)) };
    } else {
      // Lifting silences the string as the finger leaves, pressing when it lands.
      sound = { at: event.kind === "finger_up" ? event.t_ms : event.done_ms, pick: false };
    }
    built.queue.push({ ...sound, string: event.string });
  }
  built.queue.sort((a, b) => a.at - b.at || a.pick - b.pick);
  for (const sound of built.queue) built.sounds.get(sound.string).push(sound);
  return built;
}

function startAudio() {
  if (audio) return;
  audio = new AudioContext();
  output = audio.createGain();
  output.gain.value = 0.32;
  // Two broad resonances stand in for the guitar body.
  let node = output;
  for (const [frequency, gain] of [[105, 5], [215, 4]]) {
    const body = new BiquadFilterNode(audio, { type: "peaking", frequency, gain, Q: 1.2 });
    node.connect(body);
    node = body;
  }
  const limiter = new DynamicsCompressorNode(audio, { threshold: -10, ratio: 8 });
  node.connect(limiter).connect(audio.destination);
}

function noteBuffer(midi) {
  if (!notes.has(midi)) {
    const samples = renderPluck(audio.sampleRate, midiToHz(midi), NOTE_S);
    const buffer = new AudioBuffer({ length: samples.length, sampleRate: audio.sampleRate });
    buffer.copyToChannel(samples, 0);
    notes.set(midi, buffer);
  }
  return notes.get(midi);
}

function silence(voice, when) {
  if (voice.ends) return;
  voice.ends = when;
  voice.gain.gain.setValueAtTime(1, when);
  voice.gain.gain.linearRampToValueAtTime(0, when + DAMP_S);
  voice.source.stop(when + DAMP_S);
}

function queueSounds() {
  if (!playing) return;
  const now = currentPosition();
  while (nextSound < tracks.queue.length && tracks.queue[nextSound].at < now + AUDIO_AHEAD_MS) {
    const sound = tracks.queue[nextSound++];
    const when = Math.max(audio.currentTime, anchor + (sound.at - position) / 1000);
    for (const voice of voices) if (voice.string === sound.string) silence(voice, when);
    if (!sound.pick) continue;
    const midi = data.rig.strings.find((s) => s.string === sound.string).midi + sound.fret;
    const source = new AudioBufferSourceNode(audio, { buffer: noteBuffer(midi) });
    const gain = audio.createGain();
    source.connect(gain).connect(output);
    source.start(when);
    const voice = { source, gain, string: sound.string, ends: 0 };
    source.onended = () => { voices = voices.filter((v) => v !== voice); };
    voices.push(voice);
  }
}

function currentPosition() {
  if (!playing) return position;
  return position + Math.max(0, audio.currentTime - anchor) * 1000;
}

async function play() {
  if (playing || !data) return;
  startAudio();
  if (position >= data.timeline.duration_ms) position = 0;
  const events = data.timeline.events;
  for (const s of data.rig.strings) noteBuffer(s.midi); // render before the clock starts
  for (const [string, fret] of data.rig.positions) {
    noteBuffer(data.rig.strings.find((s) => s.string === string).midi + fret);
  }
  if (audio.state !== "running") {
    await audio.resume();
    if (playing || data.timeline.events !== events) return;
  }
  anchor = audio.currentTime + 0.08;
  playing = true;
  nextSound = tracks.queue.findIndex((s) => s.at >= position);
  if (nextSound < 0) nextSound = tracks.queue.length;
  queueSounds();
  $("play").textContent = "Pause";
}

function pause() {
  if (!playing) return;
  position = Math.min(currentPosition(), data.timeline.duration_ms);
  playing = false;
  for (const voice of voices) {
    voice.gain.gain.cancelScheduledValues(0);
    voice.gain.gain.setTargetAtTime(0, audio.currentTime, 0.01);
    voice.source.stop(audio.currentTime + 0.06);
  }
  voices = [];
  $("play").textContent = "Play";
}

function seek(ms) {
  const resume = playing;
  pause();
  position = Math.min(Math.max(0, ms), data.timeline.duration_ms);
  if (resume) play();
}

// The same musical place in another timeline, found through its beat marks.
function samePlace(from, to, ms) {
  const after = from.beats.findIndex((beat) => beat.t_ms > ms);
  if (after === 0) return (ms / from.beats[0].t_ms) * to.beats[0].t_ms;
  const index = (after < 0 ? from.beats.length : after) - 1;
  const span = (beats, end) => (beats[index + 1]?.t_ms ?? end) - beats[index].t_ms;
  const part = (ms - from.beats[index].t_ms) / span(from.beats, from.duration_ms);
  return to.beats[index].t_ms + part * span(to.beats, to.duration_ms);
}

function showProblem(reply) {
  pause();
  $("problem").hidden = !reply;
  $("play").disabled = $("seek").disabled = Boolean(reply);
  for (const button of barButtons) button.disabled = Boolean(reply);
  if (!reply) return;
  $("problem-text").textContent = reply.error;
  $("problem-list").replaceChildren(...reply.problems.map((text) => {
    const item = document.createElement("li");
    item.textContent = text;
    return item;
  }));
  const bpm = Math.floor(reply.fastest_bpm ?? 0);
  $("problem-fix").hidden = !bpm;
  $("problem-fix").textContent = `Use ${bpm} bpm`;
  $("problem-fix").onclick = () => load(bpm);
}

async function load(bpm) {
  const mine = ++request;
  if (bpm !== undefined) $("tempo").value = $("bpm").value = bpm;
  let reply;
  let ok = false;
  try {
    const response = await fetch(bpm === undefined ? "timeline" : `timeline?bpm=${encodeURIComponent(bpm)}`);
    reply = await response.json();
    ok = response.ok;
  } catch {
    reply = { error: "Cannot reach ghostfret. Is it still running in the terminal?", problems: [], fastest_bpm: null };
  }
  if (mine !== request) return;
  if (!ok) return showProblem(reply);

  const resume = playing;
  showProblem(null);
  const old = data;
  data = reply;
  tracks = buildTracks(data);
  const { timeline, rig, song } = data;
  const sameSong = old && old.timeline.beats.length === timeline.beats.length;
  position = sameSong ? samePlace(old.timeline, timeline, position) : 0;
  drawGuitar = createGuitar($("guitar"), rig);
  drawStrip = createStrip($("strip"), rig);

  document.title = `${timeline.title}, ghostfret`;
  $("title").textContent = timeline.title;
  $("tempo").value = $("bpm").value = timeline.bpm;
  $("fastest").textContent = song.fastest_bpm ? `Fastest this song can go: ${song.fastest_bpm}` : "";
  $("seek").max = timeline.duration_ms;
  buildBars(timeline);
  if (resume) play();
}

function buildBars(timeline) {
  const bars = new Map();
  for (const mark of timeline.chords) {
    if (!bars.has(mark.bar)) bars.set(mark.bar, []);
    bars.get(mark.bar).push(mark);
  }
  barButtons = [...bars].map(([bar, marks]) => {
    const button = document.createElement("button");
    button.type = "button";
    const number = document.createElement("span");
    number.textContent = bar;
    button.append(number, marks.map((m) => m.chord).join(" "));
    button.setAttribute("aria-label", `Bar ${bar}, ${marks.map((m) => m.chord).join(" then ")}`);
    button.onclick = () => seek(bar === 1 ? 0 : marks[0].t_ms);
    return button;
  });
  $("bars").replaceChildren(...barButtons);
}

const time = (ms) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;

function frame() {
  requestAnimationFrame(frame);
  if (!data) return;
  const { timeline } = data;
  const now = currentPosition();
  if (playing && now >= timeline.duration_ms) pause();

  drawGuitar(tracks, now);
  drawStrip(tracks, timeline, now);
  const mark = lastAt(timeline.chords, "t_ms", now) ?? timeline.chords[0];
  const next = timeline.chords[timeline.chords.indexOf(mark) + 1];
  setText($("chord"), mark.chord);
  setText($("next"), next ? `then ${next.chord}` : "last chord");
  setText($("clock"), `${time(now)} of ${time(timeline.duration_ms)}`);
  $("seek").value = now;
  barButtons.forEach((button, i) => {
    const current = String(i + 1 === mark.bar);
    if (button.getAttribute("aria-current") !== current) button.setAttribute("aria-current", current);
  });
}

function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

$("play").onclick = () => (playing ? pause() : play());
$("seek").oninput = (event) => seek(Number(event.target.value));
$("tempo").oninput = (event) => { $("bpm").value = event.target.value; };
$("tempo").onchange = (event) => load(event.target.value);
$("bpm").onchange = (event) => load(event.target.value);
document.addEventListener("keydown", (event) => {
  if (event.code !== "Space" || event.target.closest("button, input[type=number]")) return;
  event.preventDefault();
  if (!$("play").disabled) $("play").click();
});
setInterval(queueSounds, 200);
load();
requestAnimationFrame(frame);
