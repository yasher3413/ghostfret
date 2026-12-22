// Karplus-Strong plucked string. Pure function, no Web Audio, so it can be measured in tests.
// The numbers here only shape the sound. None of them describe the robot.

const PICK_POINT = 0.18; // where along the string it is plucked
const BRIGHTNESS = 0.35; // loop filter mix: 0.5 dulls fastest, 0 never dulls

export function renderPluck(sampleRate, frequency, seconds) {
  const out = new Float32Array(Math.floor(sampleRate * seconds));
  const period = sampleRate / frequency;

  // The loop is an integer delay, a low-pass (BRIGHTNESS samples of delay) and an
  // all-pass that supplies the leftover fraction, which keeps every fret in tune.
  const target = period - BRIGHTNESS;
  const delay = Math.floor(target - 0.1);
  const fraction = target - delay;
  const allpass = (1 - fraction) / (1 + fraction);
  const ring = 6.5 - 3.5 * Math.min(1, frequency / 600); // seconds to fade by 60 dB
  const loss = 10 ** (-3 / (frequency * ring));

  // Excitation: one period of soft noise, with a notch pattern set by the pluck point.
  let seed = 22222;
  let soft = 0;
  const noise = Array.from({ length: delay }, () => {
    seed = (seed * 16807) % 2147483647;
    soft += 0.55 * ((seed / 2147483647) * 2 - 1 - soft);
    return soft;
  });
  const back = Math.max(1, Math.round(delay * PICK_POINT));
  const line = noise.map((v, i) => v - noise[(i - back + delay) % delay]);
  const mean = line.reduce((a, b) => a + b, 0) / delay;
  for (let i = 0; i < delay; i++) line[i] -= mean;

  let index = 0, lastIn = 0, apIn = 0, apOut = 0, peak = 0;
  for (let n = 0; n < out.length; n++) {
    const value = line[index];
    const filtered = loss * ((1 - BRIGHTNESS) * value + BRIGHTNESS * lastIn);
    lastIn = value;
    apOut = allpass * filtered + apIn - allpass * apOut;
    apIn = filtered;
    line[index] = apOut;
    index = (index + 1) % delay;
    out[n] = value;
    peak = Math.max(peak, Math.abs(value));
  }
  const fade = Math.floor(sampleRate * 0.1);
  for (let n = 0; n < out.length; n++) {
    out[n] *= Math.min(1, (out.length - n) / fade) / peak;
  }
  return out;
}

export const midiToHz = (midi) => 440 * 2 ** ((midi - 69) / 12);
