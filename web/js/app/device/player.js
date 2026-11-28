const LEAD_S = 0.05;
const QUICK_FADE_S = 0.015;
const STALL_MS = 8000;
const FORGET_AFTER = 16;

function later(t, ms, fn) {
  const timer = setTimeout(() => { t.timers.delete(timer); fn(); }, Math.max(0, ms));
  t.timers.add(timer);
}

export function createPlayer(ctx, { voice, report, onChunkStart, onTurnEnd, onActiveChange }) {
  const gain = ctx.createGain();
  const analyser = ctx.createAnalyser();
  const out = ctx.createGain();
  analyser.fftSize = 1024;
  analyser.smoothingTimeConstant = 0.4;
  gain.connect(analyser).connect(out).connect(ctx.destination);

  let turn = null;
  let nextStart = 0;
  const stopped = [];

  function turnFor(id) {
    if (turn?.id === id) return turn;
    if (stopped.includes(id)) return null;
    if (turn) stop(QUICK_FADE_S);
    turn = { id, chain: Promise.resolve(), pending: 0, complete: false, cancelled: false,
      sources: new Set(), timers: new Set(), stall: 0 };
    onActiveChange(true);
    return turn;
  }

  function addChunk(id, last) {
    const t = turnFor(id);
    if (!t) return null;
    t.pending++;
    if (last) t.complete = true;
    clearTimeout(t.stall);
    return t;
  }

  function started(t, chunk, duration) {
    report({ type: 'playback', turn: t.id, seq: chunk.seq, event: 'start' });
    onChunkStart({ turn: t.id, seq: chunk.seq, text: chunk.text || '', emotion: chunk.emotion || 'neutral', duration,
      persona: chunk.persona, reaction: chunk.reaction === true, open: chunk.open === true,
      more: chunk.last === false });
  }

  function queue(t, step) {
    t.chain = t.chain.then(step).catch((error) => {
      console.error(`Playback of turn ${t.id} failed`, error);
      if (!t.cancelled) chunkDone(t);
    });
  }

  function enqueueAudio(header, data) {
    const t = addChunk(header.turn, header.last);
    if (!t) return;
    const decoded = ctx.decodeAudioData(data);
    decoded.catch(() => {});
    queue(t, async () => {
      const buffer = await decoded;
      if (!t.cancelled) schedule(t, header, buffer);
    });
  }

  function schedule(t, chunk, buffer) {
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(gain);
    const startAt = Math.max(nextStart, ctx.currentTime + LEAD_S);
    nextStart = startAt + buffer.duration;
    source.start(startAt);
    t.sources.add(source);
    let begun = false;
    const begin = () => {
      if (begun) return;
      begun = true;
      started(t, chunk, buffer.duration);
    };
    later(t, (startAt - ctx.currentTime) * 1000, begin);
    source.onended = () => {
      t.sources.delete(source);
      if (t.cancelled) return;
      begin();
      report({ type: 'playback', turn: t.id, seq: chunk.seq, event: 'end' });
      chunkDone(t);
    };
  }

  function enqueueSpeech(msg) {
    const t = addChunk(msg.turn, msg.last);
    if (!t) return;
    queue(t, async () => {
      await new Promise((resolve) => later(t, (nextStart - ctx.currentTime) * 1000, resolve));
      if (t.cancelled) return;
      started(t, msg, null);
      await voice.speak(msg.text || '', msg.gender);
      if (t.cancelled) return;
      nextStart = ctx.currentTime;
      report({ type: 'playback', turn: t.id, seq: msg.seq, event: 'end' });
      chunkDone(t);
    });
  }

  function chunkDone(t) {
    t.pending--;
    if (t.pending > 0) return;
    if (t.complete) {
      drained(t);
      return;
    }
    t.stall = setTimeout(() => {
      t.complete = true;
      if (t.pending === 0) drained(t);
    }, STALL_MS);
  }

  function drained(t) {
    if (t !== turn) return;
    clearTimeout(t.stall);
    turn = null;
    report({ type: 'playback', turn: t.id, event: 'drained' });
    onTurnEnd(t.id);
    onActiveChange(false);
  }

  function stop(fadeS = QUICK_FADE_S) {
    const t = turn;
    if (!t) return;
    turn = null;
    t.cancelled = true;
    stopped.push(t.id);
    if (stopped.length > FORGET_AFTER) stopped.shift();
    clearTimeout(t.stall);
    t.timers.forEach(clearTimeout);
    voice.cancel();
    const now = ctx.currentTime;
    gain.gain.cancelScheduledValues(now);
    gain.gain.setValueAtTime(gain.gain.value, now);
    gain.gain.linearRampToValueAtTime(0, now + fadeS);
    gain.gain.setValueAtTime(1, now + fadeS + 0.005);
    for (const source of t.sources) {
      source.onended = null;
      source.stop(now + fadeS);
    }
    nextStart = now + fadeS + 0.01;
    onTurnEnd(t.id, true);
    onActiveChange(false);
  }

  return {
    analyser,
    enqueueAudio,
    enqueueSpeech,
    stop,
    setSilent(silent) {
      out.gain.setTargetAtTime(silent ? 0 : 1, ctx.currentTime, 0.05);
    },
    reset() {
      stop();
      stopped.length = 0;
    },
    get active() { return turn !== null; },
    get turnId() { return turn?.id ?? null; },
  };
}
