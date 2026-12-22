// Opens the simulator in real Chromium and checks that it plays the scheduler's timeline.
// Run from the repo root: node tests/browser/sim_check.cjs [screenshot folder]
// Needs Playwright for Node: npm install playwright && npx playwright install chromium

const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright");

const shots = process.argv[2];
const SONG = "songs/porch_light.txt";

// Record what the page sends to the speakers without adding hooks to the page itself.
function spy() {
  window.spy = { starts: [], peak: 0 };
  const start = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (when) {
    window.spy.starts.push({ when, buffer: this.buffer });
    return start.call(this, when);
  };
  const connect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (target, ...rest) {
    if (target instanceof AudioDestinationNode) {
      const meter = target.context.createAnalyser();
      connect.call(this, meter);
      const samples = new Float32Array(meter.fftSize);
      setInterval(() => {
        meter.getFloatTimeDomainData(samples);
        for (const v of samples) window.spy.peak = Math.max(window.spy.peak, Math.abs(v));
      }, 20);
    }
    return connect.call(this, target, ...rest);
  };
}

const pressed = (page) => page.$$eval("#guitar circle[fill='var(--signal)']", (pads) =>
  pads.filter((pad) => Number(pad.getAttribute("r")) === 17).length);
const seekValue = (page) => page.$eval("#seek", (e) => Number(e.value));

async function main() {
  const server = spawn("uv", ["run", "ghostfret", "sim", SONG, "--port", "0", "--no-open"], { detached: true });
  let browser;
  try {
    const url = await new Promise((resolve, reject) => {
      let text = "";
      server.stdout.on("data", (chunk) => {
        text += chunk;
        const match = text.match(/http:\S+/);
        if (match) resolve(match[0]);
      });
      server.on("exit", () => reject(new Error("the simulator server exited")));
    });
    browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
    const page = await browser.newPage({ viewport: { width: 1280, height: 1000 }, deviceScaleFactor: shots ? 2 : 1 });
    const errors = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
    await page.addInitScript(spy);
    await page.goto(url);
    await page.waitForSelector("#play:enabled");
    const { timeline } = await (await fetch(`${url}timeline`)).json();
    assert.equal(await pressed(page), 0, "all fingers start up");

    // Play through the change from G (bar 1) to D (bar 2).
    await page.click("#play");
    await page.waitForFunction(() => Number(document.querySelector("#seek").value) > 2000);
    assert.equal(await page.textContent("#chord"), "G");
    assert.equal(await pressed(page), 3, "G holds three fingers");
    if (shots) await page.screenshot({ path: `${shots}/playing.png` });
    await page.waitForFunction(() => Number(document.querySelector("#seek").value) > 5200);
    assert.equal(await page.textContent("#chord"), "D");
    assert.equal(await pressed(page), 3, "D holds three fingers");
    await page.keyboard.press("Space");

    // Every note was queued at the scheduler's time, on one constant clock offset.
    const heard = await page.evaluate(() => window.spy.starts.map((s) => s.when * 1000));
    const picks = timeline.events.filter((e) => e.kind === "pick").sort((a, b) => a.done_ms - b.done_ms);
    assert.ok(heard.length > 60, `only ${heard.length} notes`);
    const offset = heard[0] - picks[0].done_ms;
    heard.forEach((when, i) => assert.ok(Math.abs(when - picks[i].done_ms - offset) < 0.1, `note ${i} is off`));
    const peak = await page.evaluate(() => window.spy.peak);
    assert.ok(peak > 0.05 && peak <= 1, `peak level is ${peak}`);
    console.log(`ok: ${heard.length} notes on time, peak level ${peak.toFixed(2)}`);

    // Every note the rig can play is in tune.
    const cents = await page.evaluate(async () => {
      const { renderPluck, midiToHz } = await import("/pluck.js");
      const worst = [];
      for (const midi of [40, 43, 45, 47, 48, 50, 52, 55, 56, 57, 59, 60, 61, 62, 64, 65, 66, 67]) {
        const rate = 48000, wave = renderPluck(rate, midiToHz(midi), 1.5).subarray(9600);
        const score = (lag) => { let sum = 0; for (let i = 0; i < 40000; i++) sum += wave[i] * wave[i + lag]; return sum; };
        // Look at the tenth period so that one sample is a small error.
        const guess = Math.round((10 * rate) / midiToHz(midi));
        let best = guess;
        for (let lag = guess - 12; lag <= guess + 12; lag++) if (score(lag) > score(best)) best = lag;
        const [a, b, c] = [score(best - 1), score(best), score(best + 1)];
        const period = (best + (a - c) / (2 * (a - 2 * b + c))) / 10;
        worst.push(Math.abs(1200 * Math.log2(rate / period / midiToHz(midi))));
      }
      return Math.max(...worst);
    });
    assert.ok(cents < 1, `worst note is ${cents} cents out`);
    console.log(`ok: tuning within ${cents.toFixed(3)} cents`);

    // Pause holds still and stops new notes.
    const paused = await seekValue(page);
    const count = await page.evaluate(() => window.spy.starts.length);
    await page.waitForTimeout(500);
    assert.equal(await seekValue(page), paused);
    assert.equal(await page.evaluate(() => window.spy.starts.length), count);

    // Seek with the slider and by bar, then keep playing from there.
    await page.$eval("#seek", (e) => { e.value = 20000; e.dispatchEvent(new Event("input")); });
    await page.waitForTimeout(100);
    assert.ok(Math.abs((await seekValue(page)) - 20000) < 2);
    await page.click("#play");
    await page.click("#bars button:nth-child(4)");
    await page.waitForTimeout(600);
    assert.equal(await page.textContent("#chord"), "C");
    const bar4 = timeline.events.filter((e) => e.kind === "pick" && e.bar === 4 && e.beat === 1).length;
    const queued = await page.evaluate((n) => window.spy.starts.slice(n).length, count);
    assert.ok(queued >= bar4, "jumping to a bar plays its whole first strum");
    assert.equal(await page.textContent("#play"), "Pause");

    // A new tempo keeps the place, keeps playing, and uses a newly scheduled timeline.
    const barNow = () => page.textContent("#bars [aria-current=true] span");
    await page.fill("#bpm", "120");
    await page.press("#bpm", "Enter");
    await page.waitForFunction(() => Number(document.querySelector("#seek").max) < 50000);
    assert.equal(await barNow(), "4");
    assert.equal(await page.textContent("#play"), "Pause");
    console.log("ok: pause, seek and tempo");

    // Too fast: says where and offers the tempo that works.
    await page.fill("#bpm", "200");
    await page.press("#bpm", "Enter");
    await page.waitForSelector("#problem:not([hidden])");
    assert.match(await page.textContent("#problem"), /bar 4 beat 1: Em to C is too fast/);
    assert.ok(await page.isDisabled("#play"));
    if (shots) await page.screenshot({ path: `${shots}/too_fast.png` });
    await page.click("#problem-fix");
    await page.waitForSelector("#play:enabled");
    assert.equal(await page.inputValue("#bpm"), "166");
    console.log("ok: impossible tempo is explained");

    // The end of the song stops playback with every finger up.
    await page.$eval("#seek", (e) => { e.value = e.max - 300; e.dispatchEvent(new Event("input")); });
    await page.click("#play");
    await page.waitForFunction(() => document.querySelector("#play").textContent === "Play");
    await page.waitForTimeout(100);
    assert.equal(await pressed(page), 0, "all fingers end up");

    if (shots) {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.click("#bars button:nth-child(2)");
      await page.waitForTimeout(200);
      await page.screenshot({ path: `${shots}/phone.png`, fullPage: true });
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    assert.equal(overflow, false, "page scrolls sideways");
    // The browser itself logs the 422 reply to the impossible tempo.
    assert.deepEqual([...new Set(errors)].filter((e) => !e.includes("422")).slice(0, 3), []);
    console.log("ok: all browser checks passed");
  } finally {
    await browser?.close();
    process.kill(-server.pid);
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
