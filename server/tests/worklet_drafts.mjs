import { pathToFileURL } from 'node:url';

let Processor = null;
globalThis.sampleRate = 16000;
globalThis.AudioWorkletProcessor = class {
  constructor() {
    this.port = { messages: [], postMessage(msg) { this.messages.push({ ...msg, at: clock }); }, onmessage: null };
  }
};
globalThis.registerProcessor = (name, cls) => { Processor = cls; };
await import(pathToFileURL(process.argv[2]).href);

const RATE = 16000;
let clock = 0;
let seed = 7;
const random = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648) * 2 - 1;

function segment(seconds, rms) {
  const n = Math.round(seconds * RATE);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const t = i / RATE;
    let v = 0;
    for (let k = 1; k <= 6; k++) v += Math.sin(2 * Math.PI * 140 * k * t) / k;
    out[i] = (rms ? v * rms / 0.9 : 0) + random() * 0.005 * 1.73;
  }
  return out;
}

function feed(p, samples, at = []) {
  const start = clock;
  const pending = [...at];
  for (let i = 0; i < samples.length; i += 128) {
    while (pending.length && clock - start >= pending[0][0]) p.onCommand(pending.shift()[1](p));
    p.process([[samples.subarray(i, i + 128)]]);
    clock += (128 / RATE) * 1000;
  }
}

function rig(cfg = {}, mode = 'normal') {
  const p = new Processor();
  p.onCommand({ type: 'config', threshold: 0.08, silenceMs: 650, minSpeechMs: 250, maxUtteranceS: 30, nearFactor: 2.5,
    nearMaxMs: 1500, earlyPauseMs: 280, adviceWaitMs: 1200, ...cfg });
  p.onCommand({ type: 'mode', mode: 'normal' });
  clock = 0;
  feed(p, segment(3, 0));
  p.port.messages.length = 0;
  p.onCommand({ type: 'mode', mode });
  return p;
}

const events = (p) => p.port.messages.filter((m) => m.type !== 'level');
const brief = (p, from) => events(p).map((m) => `${m.type}${m.draft ? `#${m.draft}` : ''}`
  + `${m.pcm ? `:${m.pcm.length}` : ''}@${Math.round(m.at - from)}`);
const near = (value, target, slack = 45) => Math.abs(value - target) <= slack;
const find = (p, type) => events(p).find((m) => m.type === type);
const all = (p, type) => events(p).filter((m) => m.type === type);
const results = {};

function check(name, fn) {
  try {
    const [ok, detail] = fn();
    results[name] = { ok, events: detail };
  } catch (error) {
    results[name] = { ok: false, events: String(error.stack || error) };
  }
}

check('without early pauses: as before, the end after 650 ms of silence', () => {
  const p = rig({ earlyPauseMs: 0 });
  feed(p, segment(1.2, 0.2));
  const end = clock;
  feed(p, segment(1.5, 0));
  const out = find(p, 'speech-end');
  return [!find(p, 'speech-pause') && out && out.draft === 0 && near(out.at - end, 650), brief(p, end)];
});

check('a draft at the first pause, and without advice the end after adviceWaitMs, confirming it', () => {
  const p = rig();
  feed(p, segment(1.2, 0.2));
  const end = clock;
  feed(p, segment(1.6, 0));
  const pause = find(p, 'speech-pause');
  const out = find(p, 'speech-end');
  return [pause && near(pause.at - end, 280) && out && near(out.at - end, 1200) && out.draft === pause.draft
    && out.pcm.length === pause.pcm.length, brief(p, end)];
});

check('an early pause shorter than the kept tail still confirms with the same audio', () => {
  const p = rig({ earlyPauseMs: 200 });
  feed(p, segment(1.2, 0.2));
  const end = clock;
  feed(p, segment(1.0, 0), [[300, (w) => ({ type: 'endpoint', draft: w.drafts, silenceMs: 480 })]]);
  const pause = find(p, 'speech-pause');
  const out = find(p, 'speech-end');
  return [pause && near(pause.at - end, 200) && out && out.draft === pause.draft
    && out.pcm.length === pause.pcm.length, brief(p, end)];
});

check('advice of 480 ms that comes at 400 ms of silence ends it at 480 ms', () => {
  const p = rig();
  feed(p, segment(1.2, 0.2));
  const end = clock;
  feed(p, segment(1.0, 0), [[400, (w) => ({ type: 'endpoint', draft: w.drafts, silenceMs: 480 })]]);
  const out = find(p, 'speech-end');
  return [out && near(out.at - end, 480) && out.draft === 1, brief(p, end)];
});

check('advice that comes after its silence has passed ends it at once', () => {
  const p = rig();
  feed(p, segment(1.2, 0.2));
  const end = clock;
  feed(p, segment(1.0, 0), [[700, (w) => ({ type: 'endpoint', draft: w.drafts, silenceMs: 480 })]]);
  const out = find(p, 'speech-end');
  return [out && near(out.at - end, 700, 25), brief(p, end)];
});

check('advice to wait longer (1200 ms) keeps a pause in the middle of a sentence open', () => {
  const p = rig();
  feed(p, segment(1.0, 0.2));
  const end = clock;
  feed(p, segment(0.9, 0), [[350, (w) => ({ type: 'endpoint', draft: w.drafts, silenceMs: 1200 })]]);
  feed(p, segment(0.8, 0.2));
  const end2 = clock;
  feed(p, segment(1.6, 0), [[300, (w) => ({ type: 'endpoint', draft: w.drafts, silenceMs: 480 })]]);
  const pauses = all(p, 'speech-pause');
  const resume = find(p, 'speech-resume');
  const ends = all(p, 'speech-end');
  return [pauses.length === 2 && resume && resume.draft === pauses[0].draft && ends.length === 1
    && ends[0].draft === pauses[1].draft && ends[0].pcm.length > pauses[0].pcm.length
    && near(ends[0].at - end2, 480), brief(p, end)];
});

check('stale advice for an earlier draft is ignored', () => {
  const p = rig();
  feed(p, segment(1.0, 0.2));
  feed(p, segment(0.4, 0));
  feed(p, segment(0.6, 0.2));
  const end = clock;
  feed(p, segment(1.6, 0), [[300, () => ({ type: 'endpoint', draft: 1, silenceMs: 300 })]]);
  const out = find(p, 'speech-end');
  return [out && out.draft === 2 && near(out.at - end, 1200), brief(p, end)];
});

check('near mode (a character answers): a short «no» is never provisional', () => {
  const p = rig({}, 'near');
  feed(p, segment(0.3, 0.35));
  const end = clock;
  feed(p, segment(1.0, 0));
  const out = find(p, 'speech-end');
  return [!find(p, 'speech-pause') && out && out.reason === 'near' && out.draft === 0, brief(p, end)];
});

check('a reply that starts after the draft voids it', () => {
  const p = rig();
  feed(p, segment(1.0, 0.2));
  const end = clock;
  feed(p, segment(0.3, 0));
  p.onCommand({ type: 'mode', mode: 'near' });
  feed(p, segment(1.6, 0));
  const resume = find(p, 'speech-resume');
  const out = find(p, 'speech-end');
  return [resume && resume.draft === 1 && out && out.draft === 0 && out.reason === 'near', brief(p, end)];
});

check('push-to-talk is sent on release, whole, never provisional', () => {
  const p = rig();
  p.onCommand({ type: 'ptt', down: true });
  feed(p, segment(1.0, 0.2));
  feed(p, segment(0.6, 0));
  feed(p, segment(0.5, 0.2));
  p.onCommand({ type: 'ptt', down: false });
  const end = clock;
  return [!find(p, 'speech-pause') && find(p, 'speech-end')?.reason === 'ptt', brief(p, end)];
});

check('holding push-to-talk after a draft voids the draft', () => {
  const p = rig();
  feed(p, segment(1.0, 0.2));
  feed(p, segment(0.3, 0));
  p.onCommand({ type: 'ptt', down: true });
  feed(p, segment(0.5, 0.2));
  p.onCommand({ type: 'ptt', down: false });
  const out = find(p, 'speech-end');
  return [find(p, 'speech-resume')?.draft === 1 && out?.reason === 'ptt' && out.draft === 0, brief(p, 0)];
});

check('an utterance aborted (muted) reports its draft', () => {
  const p = rig();
  feed(p, segment(1.0, 0.2));
  feed(p, segment(0.3, 0));
  p.onCommand({ type: 'mute', muted: true });
  const abort = find(p, 'speech-abort');
  return [abort && abort.draft === 1, brief(p, 0)];
});

console.log(JSON.stringify(results, null, 1));
