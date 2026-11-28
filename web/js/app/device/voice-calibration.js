const INTRO_MS = 2600;
const GOOD_MS = 700;
const DONE_MS = 14000;
const CAPTURE = {
  vad_threshold: 0.003, vad_silence_ms: 900, vad_min_speech_ms: 300, early_pause_ms: 0, max_utterance_s: 15,
};

const rmsOf = (level) => 10 ** ((level * 50 - 60) / 20);

export function createVoiceCalibration({ $, kind, socket, toast, getMic, micProblem, onStart, onConfigChange }) {
  const sheet = $('voice-cal');
  const ui = {
    step: $('voice-cal-step'), phrase: $('voice-cal-phrase'), note: $('voice-cal-note'), count: $('voice-cal-count'),
    fill: sheet.querySelector('.voice-meter-fill'), mark: sheet.querySelector('.voice-meter-mark'),
    cancel: $('voice-cal-cancel'),
  };
  let voice = null;
  let cal = null;
  let introLevels = [];
  let timer = 0;
  let thresholdLevel = 0;

  const mine = () => voice?.devices?.[kind] || null;

  function inUse() {
    const entry = mine();
    return Boolean(entry?.in_use && Number.isFinite(entry.threshold) && entry.threshold > 0);
  }

  function effectiveAudio(audio) {
    if (cal) return { ...audio, ...CAPTURE };
    if (!inUse()) return audio;
    const entry = mine();
    const factor = Number.isFinite(entry.near_factor) && entry.near_factor > 1
      ? entry.near_factor : (entry.near_threshold / entry.threshold);
    return { ...audio, vad_threshold: entry.threshold, reply_threshold_factor: factor };
  }

  function autoGain(audio) {
    if (audio.auto_gain === true || audio.auto_gain === false) return audio.auto_gain;
    return !(cal || inUse());
  }

  function setVoice(view) {
    if (!view) return;
    const before = JSON.stringify(mine());
    voice = view;
    if (JSON.stringify(mine()) !== before) onConfigChange();
  }

  function show(state, { step = '', phrase = '', note = '', noteKind = '' } = {}) {
    cal.state = state;
    sheet.hidden = false;
    sheet.dataset.state = state;
    ui.step.textContent = step;
    ui.phrase.textContent = phrase;
    ui.phrase.hidden = !phrase;
    ui.note.textContent = note;
    ui.note.dataset.kind = noteKind;
    const total = cal.phrases.length;
    ui.count.textContent = Number.isInteger(cal.index) && state !== 'done' && state !== 'intro'
      ? `Frase ${Math.min(cal.index + 1, total)} de ${total}` : '';
  }

  function ask(index, note = '', noteKind = '') {
    cal.index = index;
    show('listening', { step: 'Lee en voz alta, con tu voz de siempre:', phrase: `«${cal.phrases[index]}»`, note,
      noteKind });
  }

  function close() {
    clearTimeout(timer);
    cal = null;
    sheet.hidden = true;
    onConfigChange();
  }

  function onStarted(msg) {
    if (msg.device !== kind) {
      if (kind === 'pc') toast('Calibrando tu voz en el teléfono: lee las frases que aparecen allí.', 'info', { key: 'voice' });
      return;
    }
    clearTimeout(timer);
    cal = { id: msg.id, phrases: msg.phrases || [], index: null, state: 'intro' };
    introLevels = [];
    onStart();
    onConfigChange();
    const problem = micProblem();
    show('intro', { step: msg.intro || 'Quédate donde sueles estar y habla normal, sin gritar.',
      note: problem || 'Voy a pedirte que leas unas frases cortas.', noteKind: problem ? 'warn' : '' });
    timer = setTimeout(() => {
      if (!cal || cal.state !== 'intro') return;
      const quiet = introLevels.map(rmsOf).sort((a, b) => a - b);
      if (quiet.length > 20) socket.send({ type: 'voice_calibration', action: 'noise', id: cal.id,
        noise_rms: quiet[Math.floor(quiet.length * 0.2)] });
      ask(0);
    }, INTRO_MS);
  }

  function onResult(msg) {
    if (!cal || msg.id !== cal.id) return;
    if (!msg.ok) {
      if (msg.reason === 'stale') return;
      ask(msg.index ?? cal.index, msg.message || 'Otra vez, por favor.', 'warn');
      return;
    }
    if (msg.next === null || msg.next === undefined) {
      show('finishing', { step: 'Un momento…', note: 'Estoy aprendiendo tu voz.' });
      return;
    }
    show('good', { step: '¡Bien!', phrase: '' });
    clearTimeout(timer);
    timer = setTimeout(() => { if (cal?.state === 'good') ask(msg.next); }, GOOD_MS);
  }

  function onCalibration(msg) {
    if (msg.state === 'started') {
      onStarted(msg);
      return;
    }
    if (msg.device !== kind) {
      if (kind === 'pc' && msg.state === 'done') toast(msg.text, 'info', { key: 'voice', ms: 9000 });
      return;
    }
    if (!cal || msg.id !== cal.id) return;
    if (msg.state === 'repeat') {
      ask(msg.indices?.[0] ?? 0, msg.message || 'Repite esta frase, por favor.', 'warn');
    } else if (msg.state === 'done') {
      cal.index = null;
      cal.state = 'done';
      onConfigChange();
      show('done', { step: 'Calibración terminada', note: msg.text || 'Listo.', noteKind: 'ok' });
      timer = setTimeout(close, DONE_MS);
    } else if (msg.state === 'cancelled') {
      const why = msg.reason === 'timeout' ? 'Calibración cancelada: pasó mucho tiempo sin oírte.'
        : msg.reason === 'restarted' ? '' : 'Calibración cancelada.';
      close();
      if (why) toast(why, 'info', { key: 'voice' });
    }
  }

  function onLevel(level) {
    if (!cal) return;
    if (cal.state === 'intro') introLevels.push(level.level);
    ui.fill.style.width = `${Math.round(level.level * 100)}%`;
    thresholdLevel = level.thresholdLevel ?? thresholdLevel;
    ui.mark.style.left = `${Math.round(thresholdLevel * 100)}%`;
    ui.fill.dataset.voiced = String(level.level > thresholdLevel);
  }

  const mic = {
    speechStart(reason) {
      if (!cal) return false;
      if (cal.state === 'listening' && reason !== 'near') ui.note.textContent = 'Te escucho…';
      return true;
    },
    speechEnd(pcm, reason) {
      if (!cal) return false;
      if (cal.state !== 'listening' || reason === 'near' || reason === 'ptt') return true;
      const header = { type: 'voice_sample', id: cal.id, index: cal.index, sample_rate: 16000, samples: pcm.length };
      if (socket.sendWithBinary(header, pcm.buffer)) {
        show('checking', { step: 'Lee en voz alta, con tu voz de siempre:', phrase: `«${cal.phrases[cal.index]}»`,
          note: 'Comprobando…' });
      } else {
        ui.note.textContent = 'Sin conexión: no pude enviar la frase.';
      }
      return true;
    },
    speechPause(draftNumber, silenceMs) {
      if (!cal) return false;
      getMic()?.endpoint(draftNumber, silenceMs);
      return true;
    },
    speechAbort() {
      if (cal?.state === 'listening') ui.note.textContent = '';
      return Boolean(cal);
    },
  };

  function start() {
    if (!socket.send({ type: 'voice_calibration', action: 'start' })) toast('Sin conexión con el servidor.', 'error');
  }

  function cancel() {
    if (!cal) return;
    if (cal.state !== 'done') socket.send({ type: 'voice_calibration', action: 'cancel', id: cal.id });
    close();
  }

  ui.cancel.addEventListener('click', (event) => {
    event.stopPropagation();
    cancel();
  });
  sheet.addEventListener('pointerup', () => { if (cal?.state === 'done') close(); });

  return {
    get active() { return Boolean(cal); },
    effectiveAudio,
    autoGain,
    setVoice,
    mic,
    onLevel,
    start,
    intercept(key) {
      if (!cal) return false;
      if (key === 'escape' || key === 'v') {
        cancel();
        return true;
      }
      if (cal.state === 'done') {
        close();
        return true;
      }
      return false;
    },
    handleMessage(msg) {
      if (msg.type === 'voice') setVoice(msg.voice);
      else if (msg.type === 'voice_calibration') onCalibration(msg);
      else if (msg.type === 'voice_sample_result') onResult(msg);
      else return false;
      return true;
    },
    disconnected() { if (cal) close(); },
  };
}
