const OUT_RATE = 16000;
const FRAME = 320;
const FRAME_MS = 20;
const PRE_ROLL_FRAMES = 15;
const HISTORY_FRAMES = 165;
const TAIL_FRAMES = 12;
const CANDIDATE_GAP_FRAMES = 8;
const FLOOR_WINDOW_FRAMES = 250;
const FLOOR_FACTOR = 3;
const STRICT_FACTOR = 2.5;
const STRICT_MIN_SPEECH_MS = 450;
const NEAR_MIN_SPEECH_MS = 120;
const NEAR_SILENCE_MS = 300;
const MIN_PTT_FRAMES = 10;
const ZERO_CROSSINGS = 8;
const TABLE_STEPS = 256;

class Resampler {
  constructor(inRate, outRate) {
    this.step = inRate / outRate;
    const cutoff = (0.45 * Math.min(inRate, outRate)) / inRate;
    this.half = Math.ceil(ZERO_CROSSINGS / (2 * cutoff));
    this.table = kernelTable(cutoff, this.half);
    let size = 1;
    while (size < 2 * this.half + 4096) size <<= 1;
    this.ring = new Float32Array(size);
    this.mask = size - 1;
    this.written = 0;
    this.pos = 0;
  }

  push(input, emit) {
    for (let i = 0; i < input.length; i++) this.ring[(this.written + i) & this.mask] = input[i];
    this.written += input.length;
    while (this.pos + this.half < this.written) {
      emit(this.sampleAt(this.pos));
      this.pos += this.step;
    }
  }

  sampleAt(t) {
    const last = Math.floor(t + this.half);
    let acc = 0;
    for (let n = Math.ceil(t - this.half); n <= last; n++) {
      const d = Math.abs(t - n) * TABLE_STEPS;
      const i = Math.trunc(d);
      const k = this.table[i] + (this.table[i + 1] - this.table[i]) * (d - i);
      acc += this.ring[n & this.mask] * k;
    }
    return acc;
  }
}

function kernelTable(cutoff, half) {
  const table = new Float32Array(half * TABLE_STEPS + 2);
  for (let i = 0; i < table.length; i++) {
    const d = i / TABLE_STEPS;
    if (d >= half) break;
    const x = 2 * cutoff * d;
    const sinc = x === 0 ? 1 : Math.sin(Math.PI * x) / (Math.PI * x);
    const blackman = 0.42 + 0.5 * Math.cos((Math.PI * d) / half) + 0.08 * Math.cos((2 * Math.PI * d) / half);
    table[i] = 2 * cutoff * sinc * blackman;
  }
  return table;
}

function rmsOf(frame) {
  let sum = 0;
  for (const s of frame) sum += s * s;
  return Math.sqrt(sum / frame.length);
}

function toLevel(rms) {
  const db = 20 * Math.log10(Math.max(rms, 1e-6));
  return Math.min(1, Math.max(0, (db + 60) / 50));
}

function toInt16(frames) {
  const out = new Int16Array(frames.length * FRAME);
  let o = 0;
  for (const frame of frames) {
    for (let i = 0; i < FRAME; i++) {
      const s = Math.max(-1, Math.min(1, frame[i]));
      out[o++] = Math.round(s < 0 ? s * 32768 : s * 32767);
    }
  }
  return out;
}

class VadProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.resampler = new Resampler(sampleRate, OUT_RATE);
    this.frame = new Float32Array(FRAME);
    this.fill = 0;
    this.cfg = { threshold: 0.015, silenceMs: 650, minSpeechMs: 250, maxUtteranceS: 30, nearFactor: 2.5,
      nearMaxMs: 1500, earlyPauseMs: 0, adviceWaitMs: 1200 };
    this.mode = 'normal';
    this.muted = false;
    this.floorWindow = new Float32Array(FLOOR_WINDOW_FRAMES).fill(this.cfg.threshold / FLOOR_FACTOR);
    this.floorIndex = 0;
    this.floor = this.cfg.threshold / FLOOR_FACTOR;
    this.history = [];
    this.waitPause = 0;
    this.state = 'idle';
    this.candidate = null;
    this.utterance = null;
    this.drafts = 0;
    this.emit = (sample) => {
      this.frame[this.fill++] = sample;
      if (this.fill === FRAME) {
        this.fill = 0;
        this.onFrame(this.frame.slice());
      }
    };
    this.port.onmessage = (event) => this.onCommand(event.data);
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel && !this.muted) this.resampler.push(channel, this.emit);
    return true;
  }

  onCommand(msg) {
    switch (msg.type) {
      case 'config':
        for (const key of Object.keys(this.cfg)) {
          if (Number.isFinite(msg[key])) this.cfg[key] = msg[key];
        }
        break;
      case 'mode':
        this.mode = msg.mode;
        if (this.mode === 'gated' && this.state !== 'ptt') this.abort();
        else if (this.state === 'speech') this.retag();
        break;
      case 'ptt':
        if (msg.down) this.pressPtt();
        else this.releasePtt();
        break;
      case 'endpoint': {
        const u = this.utterance;
        if (!u || !u.draft || u.draft !== msg.draft || !Number.isFinite(msg.silenceMs)) break;
        u.adviceMs = msg.silenceMs;
        if (this.state === 'speech' && u.silent * FRAME_MS >= u.adviceMs) this.finish(true);
        break;
      }
      case 'mute':
        this.muted = Boolean(msg.muted);
        if (this.muted) {
          this.abort();
          this.fill = 0;
          this.port.postMessage({ type: 'level', level: 0, floorLevel: 0, thresholdLevel: 0 });
        }
        break;
    }
  }

  retag() {
    const u = this.utterance;
    if (this.mode === 'near' && u.reason === 'vad') {
      u.reason = 'near';
      this.resume();
    } else if (this.mode !== 'near' && u.reason === 'near') {
      u.reason = 'vad';
    }
  }

  thresholdFor(mode) {
    const normal = Math.max(this.cfg.threshold, this.floor * FLOOR_FACTOR);
    if (mode === 'near') return normal * Math.max(1, this.cfg.nearFactor);
    return mode === 'strict' ? normal * STRICT_FACTOR : normal;
  }

  onFrame(frame) {
    const rms = rmsOf(frame);
    if (this.mode !== 'gated') this.trackFloor(rms);
    const strict = this.mode === 'strict';
    const threshold = this.thresholdFor(this.mode);
    const voiced = rms > threshold;
    this.history.push(frame);
    if (this.history.length > HISTORY_FRAMES) this.history.shift();
    this.port.postMessage({
      type: 'level', level: toLevel(rms), floorLevel: toLevel(this.floor), thresholdLevel: toLevel(threshold),
    });

    if (this.state === 'ptt') {
      this.extend(frame, voiced);
      return;
    }
    if (this.mode === 'gated') return;
    if (this.waitPause > 0) {
      this.waitPause = voiced ? NEAR_SILENCE_MS / FRAME_MS : this.waitPause - 1;
      if (this.mode === 'near') return;
      this.waitPause = 0;
    }
    if (this.state === 'speech') {
      this.extend(frame, voiced);
    } else if (this.state === 'candidate') {
      this.grow(voiced, strict);
    } else if (voiced && this.mode !== 'hold') {
      this.state = 'candidate';
      this.candidate = { length: 0, voiced: 0, gap: 0 };
      this.grow(true, strict);
    }
  }

  minSpeechMs(strict) {
    if (this.mode === 'near') return NEAR_MIN_SPEECH_MS;
    return strict ? Math.max(STRICT_MIN_SPEECH_MS, this.cfg.minSpeechMs) : this.cfg.minSpeechMs;
  }

  trackFloor(rms) {
    this.floorWindow[this.floorIndex] = rms;
    this.floorIndex = (this.floorIndex + 1) % FLOOR_WINDOW_FRAMES;
    let min = Infinity;
    for (const value of this.floorWindow) min = Math.min(min, value);
    this.floor = min;
  }

  grow(voiced, strict) {
    const c = this.candidate;
    c.length++;
    if (voiced) {
      c.voiced++;
      c.gap = 0;
    } else if (++c.gap > CANDIDATE_GAP_FRAMES) {
      this.reset();
      return;
    }
    if (c.voiced * FRAME_MS >= this.minSpeechMs(strict)) {
      const frames = this.history.slice(-(c.length + PRE_ROLL_FRAMES));
      this.begin(this.mode === 'near' ? 'near' : 'vad', frames, frames.length - c.gap, frames.length - c.length);
    }
  }

  begin(reason, frames, lastVoiced, spoken = frames.length) {
    this.candidate = null;
    this.utterance = { frames, lastVoiced, silent: 0, reason, spoken, draft: 0, adviceMs: null, draftFrames: 0 };
    this.state = reason === 'ptt' ? 'ptt' : 'speech';
    this.port.postMessage({ type: 'speech-start', reason });
  }

  extend(frame, voiced) {
    const u = this.utterance;
    u.frames.push(frame);
    if (voiced) {
      u.lastVoiced = u.frames.length;
      u.silent = 0;
      if (u.draft) this.resume();
    } else {
      u.silent++;
    }
    if (this.state === 'speech' && u.reason === 'near') {
      if ((u.frames.length - u.spoken) * FRAME_MS > this.cfg.nearMaxMs) {
        this.abort();
        this.waitPause = NEAR_SILENCE_MS / FRAME_MS;
      } else if (u.silent * FRAME_MS >= Math.min(NEAR_SILENCE_MS, this.cfg.silenceMs)) {
        this.finish(true);
      }
      return;
    }
    if (this.state === 'speech' && u.reason === 'vad' && !u.draft && this.cfg.earlyPauseMs > 0
        && u.silent * FRAME_MS >= this.cfg.earlyPauseMs) this.pause();
    if (this.state === 'speech' && u.silent * FRAME_MS >= this.silenceToEnd(u)) this.finish(true);
    else if (u.frames.length * FRAME_MS >= this.cfg.maxUtteranceS * 1000) this.finish(false);
  }

  silenceToEnd(u) {
    if (!u.draft) return this.cfg.silenceMs;
    return u.adviceMs ?? Math.max(this.cfg.silenceMs, this.cfg.adviceWaitMs);
  }

  pause() {
    const u = this.utterance;
    u.draft = ++this.drafts;
    u.adviceMs = null;
    u.draftFrames = Math.min(u.frames.length, u.lastVoiced + TAIL_FRAMES);
    const pcm = toInt16(u.frames.slice(0, u.draftFrames));
    this.port.postMessage({ type: 'speech-pause', draft: u.draft, pcm }, [pcm.buffer]);
  }

  resume() {
    const u = this.utterance;
    if (!u?.draft) return;
    this.port.postMessage({ type: 'speech-resume', draft: u.draft });
    u.draft = 0;
    u.adviceMs = null;
  }

  pressPtt() {
    if (this.muted || this.state === 'ptt') return;
    if (this.state === 'speech') {
      this.resume();
      this.state = 'ptt';
      this.utterance.reason = 'ptt';
      return;
    }
    this.begin('ptt', this.history.slice(-PRE_ROLL_FRAMES), 0);
  }

  releasePtt() {
    if (this.state !== 'ptt') return;
    if (this.utterance.frames.length < PRE_ROLL_FRAMES + MIN_PTT_FRAMES) this.abort();
    else this.finish(false);
  }

  finish(trimSilence) {
    const u = this.utterance;
    const draft = trimSilence && u.reason === 'vad' ? u.draft : 0;
    const keep = draft ? u.draftFrames : u.lastVoiced + TAIL_FRAMES;
    const frames = trimSilence ? u.frames.slice(0, keep) : u.frames;
    const pcm = toInt16(frames);
    this.port.postMessage({ type: 'speech-end', reason: u.reason, pcm, draft }, [pcm.buffer]);
    this.reset();
  }

  abort() {
    const u = this.utterance;
    if (u) this.port.postMessage({ type: 'speech-abort', reason: u.reason, draft: u.draft });
    this.reset();
  }

  reset() {
    this.state = 'idle';
    this.candidate = null;
    this.utterance = null;
  }
}

registerProcessor('jotahcron-vad', VadProcessor);
