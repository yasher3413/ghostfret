// Draws the rig at one moment. Everything shown is read from the timeline's own
// start and finish times.

const SVG = "http://www.w3.org/2000/svg";
const NUT = 70;
const WIRES = [NUT, 260, 439, 608, 768]; // real fret spacing ratio, 2^(-1/12)
const BOARD_END = 800;
const BRIDGE = 1200;
const PICK_X = 1000;
const TOP = 50;
const GAP = 46;
const still = window.matchMedia("(prefers-reduced-motion: reduce)");

const clamp = (v) => Math.min(1, Math.max(0, v));

// Last item with item[key] <= t, or undefined. Items are sorted by key.
export function lastAt(items, key, t) {
  let low = 0, high = items.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (items[mid][key] <= t) low = mid + 1; else high = mid;
  }
  return items[low - 1];
}

// 0 is fully up, 1 is fully pressed.
export function fingerDepth(moves, t) {
  const move = lastAt(moves, "t_ms", t);
  if (!move) return 0;
  const progress = clamp((t - move.t_ms) / (move.done_ms - move.t_ms));
  return move.kind === "finger_down" ? progress : 1 - progress;
}

function add(parent, name, attributes, text) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}

export function createGuitar(svg, rig) {
  svg.replaceChildren();
  const y = new Map(rig.strings.map((s, i) => [s.string, TOP + i * GAP]));
  const bottom = TOP + 5 * GAP;

  add(svg, "rect", { x: 830, y: 0, width: 370, height: 330, fill: "var(--spruce)" });
  add(svg, "circle", { cx: PICK_X, cy: 165, r: 152, fill: "none", stroke: "#2a1a14", "stroke-width": 3 });
  add(svg, "circle", { cx: PICK_X, cy: 165, r: 143, fill: "none", stroke: "#8a5a34", "stroke-width": 5 });
  add(svg, "circle", { cx: PICK_X, cy: 165, r: 132, fill: "#1b110d" });
  add(svg, "rect", { x: NUT, y: TOP - 28, width: BOARD_END - NUT, height: bottom - TOP + 56, fill: "var(--board)" });
  add(svg, "rect", { x: NUT - 9, y: TOP - 28, width: 9, height: bottom - TOP + 56, fill: "#f3ecd8" });
  WIRES.slice(1).forEach((x, i) => {
    add(svg, "rect", { x: x - 3, y: TOP - 28, width: 6, height: bottom - TOP + 56, fill: "#c9c6bd" });
    if (i < 3) add(svg, "text", { x: (WIRES[i] + x) / 2, y: bottom + 48, "text-anchor": "middle", fill: "var(--print-soft)", "font-size": 18 }, `Fret ${i + 1}`);
  });
  add(svg, "circle", { cx: (WIRES[2] + WIRES[3]) / 2, cy: 165, r: 9, fill: "#efe6cf" });

  const strings = new Map();
  rig.strings.forEach((s, i) => {
    add(svg, "text", { x: 26, y: y.get(s.string) + 7, "text-anchor": "middle", fill: "var(--print)", "font-size": 21, "font-weight": 600 }, s.name.at(-1));
    strings.set(s.string, add(svg, "path", { fill: "none", "stroke-width": 5 - i * 0.65 }));
  });

  const fingers = rig.positions.map(([string, fret]) => {
    const at = { cx: WIRES[fret] - 36, cy: y.get(string) };
    add(svg, "circle", { ...at, r: 17, fill: "#241612", stroke: "#a58f80", "stroke-width": 2 });
    const pad = add(svg, "circle", { ...at, r: 17, fill: "var(--signal)" });
    const label = add(svg, "text", { x: at.cx, y: at.cy + 7, "text-anchor": "middle", "font-size": 20, "font-weight": 700 }, fret);
    return { key: `${string}:${fret}`, pad, label };
  });

  const pickers = rig.strings.map((s) => ({
    string: s.string,
    node: add(svg, "path", { d: "M-15,-9 Q0,-13 15,-9 Q12,4 0,13 Q-12,4 -15,-9Z", stroke: "#1b110d", "stroke-width": 1.5 }),
  }));

  return function draw(tracks, t) {
    for (const { key, pad, label } of fingers) {
      const depth = fingerDepth(tracks.fingers.get(key) ?? [], t);
      pad.setAttribute("r", 17 * depth);
      label.setAttribute("fill", depth > 0.6 ? "#1c1a10" : "#c9b5a6");
    }

    for (const [string, path] of strings) {
      const row = y.get(string);
      const cue = lastAt(tracks.sounds.get(string), "at", t);
      const age = cue?.pick ? t - cue.at : Infinity;
      const strength = Math.exp(-age / 700);
      const from = cue?.pick && cue.fret ? WIRES[cue.fret] : NUT;
      const swing = still.matches || !cue?.pick ? 0 : 13 * strength * Math.cos(age * 0.11);
      path.setAttribute("d", `M${NUT - 9},${row}L${from},${row}Q${(from + BRIDGE) / 2},${row + swing} ${BRIDGE},${row}`);
      path.setAttribute("stroke", `color-mix(in srgb, #fff6cf ${Math.round(strength * 100)}%, #a89f8c)`);
    }

    for (const { string, node } of pickers) {
      const pick = lastAt(tracks.picks.get(string), "t_ms", t);
      const row = y.get(string);
      let offset = -17, busy = 0;
      if (pick) {
        const sign = pick.direction === "D" ? 1 : -1;
        const progress = (t - pick.t_ms) / (pick.done_ms - pick.t_ms); // 1 when it meets the string
        offset = sign * 17 * (Math.min(progress, 2) - 1);
        busy = progress < 1 ? 1 : Math.exp(-(t - pick.done_ms) / 120);
      }
      node.setAttribute("transform", `translate(${PICK_X},${row + offset})`);
      node.setAttribute("fill", `color-mix(in srgb, var(--signal) ${Math.round(busy * 100)}%, #e4e4dc)`);
    }
  };
}

const BEHIND_MS = 700;
const AHEAD_MS = 3300;

// A scrolling view of the raw command list, one row per string.
export function createStrip(canvas, rig) {
  const context = canvas.getContext("2d");
  const style = getComputedStyle(document.documentElement);
  const color = (name) => style.getPropertyValue(name).trim();
  const signal = color("--signal"), print = color("--print"), soft = color("--print-soft"), line = color("--mat-line");
  const family = getComputedStyle(document.body).fontFamily;

  return function draw(tracks, timeline, t) {
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);

    const left = 62, head = 32, row = (height - head - 8) / 6;
    const x = (ms) => left + ((ms - t + BEHIND_MS) / (BEHIND_MS + AHEAD_MS)) * (width - left);
    const visible = (from, to) => to >= t - BEHIND_MS && from <= t + AHEAD_MS;

    context.save();
    context.beginPath();
    context.rect(left, 0, width - left, height);
    context.clip();
    context.textBaseline = "middle";
    for (const beat of timeline.beats) {
      if (!visible(beat.t_ms, beat.t_ms)) continue;
      context.fillStyle = beat.beat === 1 ? soft : line;
      context.fillRect(x(beat.t_ms), head, 1, height);
    }
    context.font = `600 16px ${family}`;
    context.fillStyle = print;
    for (const mark of timeline.chords) {
      if (visible(mark.t_ms, mark.t_ms + 400)) context.fillText(mark.chord, x(mark.t_ms) + 1, head / 2);
    }

    rig.strings.forEach(({ string }, i) => {
      const top = head + i * row + 5, base = head + (i + 1) * row - 5, middle = (top + base) / 2;
      for (const hold of tracks.holds.get(string)) {
        const [a, b, c, d] = [hold.down.t_ms, hold.down.done_ms, hold.up.t_ms, hold.up.done_ms];
        if (!visible(a, d)) continue;
        context.fillStyle = signal;
        context.beginPath();
        context.moveTo(x(a), base);
        context.lineTo(x(b), top);
        context.lineTo(x(c), top);
        context.lineTo(x(d), base);
        context.fill();
        context.fillStyle = "#1c1a10";
        // Sit just after the first pick, so its mark does not cover the number.
        const first = tracks.picks.get(string).find((pick) => pick.done_ms >= b);
        const labelX = Math.max(x(first.done_ms) + 9, left + 6);
        if (labelX < x(c) - 10) {
          context.font = `700 13px ${family}`;
          context.fillText(hold.down.fret, labelX, middle + 1);
        }
      }
      for (const pick of tracks.picks.get(string)) {
        if (!visible(pick.t_ms, pick.done_ms)) continue;
        const [from, to] = pick.direction === "D" ? [top, middle] : [base, middle];
        context.lineCap = "round";
        for (const [stroke, thickness, radius] of [["#143731", 5, 5.5], [print, 2, 3.8]]) {
          context.strokeStyle = context.fillStyle = stroke;
          context.lineWidth = thickness;
          context.beginPath();
          context.moveTo(x(pick.t_ms), from);
          context.lineTo(x(pick.done_ms), to);
          context.stroke();
          context.beginPath();
          context.arc(x(pick.done_ms), to, radius, 0, 7);
          context.fill();
        }
      }
    });
    context.restore();

    context.font = `15px ${family}`;
    context.fillStyle = soft;
    context.textBaseline = "middle";
    rig.strings.forEach(({ name }, i) => context.fillText(name, 8, head + (i + 0.5) * row));
    context.fillStyle = "#ffffff";
    context.fillRect(x(t) - 1, 6, 2, height - 6);
  };
}
