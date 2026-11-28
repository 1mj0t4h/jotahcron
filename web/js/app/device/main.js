import { connectSocket } from '../shared/socket.js';
import { api } from '../shared/api.js';
import { activeOf, avatarOf, ending, fallbackOf, isPortrait, pronoun, tintOf } from '../shared/personas.js';
import { applyAccent } from '../shared/tint.js';
import { toast } from '../shared/toast.js';
import { loadHologram } from './holo-loader.js';
import { createPlayer } from './player.js';
import { createVoice } from './speech-voice.js';
import { openMicrophone } from './mic.js';
import { createBrowserStt } from './browser-stt.js';
import { createHud } from './hud.js';
import { bindKeys } from './keys.js';
import { autoHideCursor } from './cursor.js';
import { createDrawer } from './drawer.js';
import { keepScreenAwake } from './wake-lock.js';
import { createCamera } from './camera.js';
import { createVisuals } from './visuals.js';
import { createScenes } from './scenes.js';
import { createModeChooser } from './mode-chooser.js';
import { createVoiceCalibration } from './voice-calibration.js';

const BARGE_IN_FADE_S = 0.12;
const HALF_DUPLEX_TAIL_MS = 250;
const REPLY_TAIL_MS = 300;
const GATE_GRACE_MS = 700;
const DISPLAY_SAVE_DELAY_MS = 300;
const VISION_SAVE_DELAY_MS = 300;
const SIGN_TOAST_MS = 1600;
const PAGE_FLAGS = new URLSearchParams(location.search);
const LAUNCHED = PAGE_FLAGS.has('kiosk') || PAGE_FLAGS.has('windowed');
const REMOTE = !['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);
const VIEWER = REMOTE && PAGE_FLAGS.has('viewer');
const EMBEDDED = PAGE_FLAGS.has('embed') && window.parent !== window;
const EXIT_WORDS = /\b(dashboard|tablero|secinvestor)\b|^(jota )?((quiero|podemos|vamos a|dejame) )?(salir|sali|salgamos|volver|volve|volvamos|vuelve|regresar|regresa|cerrar|cerra|terminar|termina|chau)\b|\b(salir|volver|regresar|ir) (a|al) (la web|la pagina|el panel|inicio|la pantalla)\b/;
const CONFIG_POLL_MS = 5000;
const SWAP_TIMEOUT_MS = 20000;

const HOLO_STATE = { idle: 'idle', listening: 'listening', transcribing: 'thinking', thinking: 'thinking', speaking: 'speaking' };
const SOCKET_TEXT = { connecting: 'conectando…', open: 'conectado', closed: 'sin conexión, reintentando' };
const STATE_TEXT = { idle: 'en reposo', listening: 'escuchando', transcribing: 'transcribiendo', thinking: 'pensando', speaking: 'hablando' };
const CAMERA_TEXT = {
  off: 'cerrada', opening: 'abriendo…', on: 'abierta', denied: 'sin permiso', unavailable: 'no disponible',
};
const MIC_TEXT = {
  pending: 'abriendo…', starting: 'esperando audio…', denied: 'sin permiso', unavailable: 'no disponible',
  normal: 'escuchando', near: 'solo un «no» cercano la para (está respondiendo)', strict: 'exigente (está hablando)',
  hold: 'en pausa (está hablando)', gated: 'cerrado (semidúplex)', viewer: 'sin micrófono (solo mira y escucha)',
};
const ERROR_TEXT = {
  ollama_down: 'No puedo pensar: Ollama no responde.',
  stt_failed: 'No pude entender el audio.',
  tts_failed: 'No pude generar la voz.',
  busy: 'Un momento, todavía estoy con lo anterior.',
  bad_request: 'El servidor no entendió la petición.',
};

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const listAvatars = () => api('GET', '/api/avatars').then((data) => data.avatars || []).catch(() => null);

const ctx = new AudioContext({ latencyHint: 'interactive' });
const micOpening = !VIEWER && navigator.mediaDevices?.getUserMedia ? openMicrophone(ctx) : null;
micOpening?.catch(() => {});

const [initialConfig, initialAvatars] = await Promise.all([api('GET', '/api/config').catch(() => ({})), listAvatars()]);
let audioCfg = initialConfig.audio || {};
let serverState = 'idle';

let personas = initialConfig.personas?.list || [];
let persona = activeOf(initialConfig);
let avatarList = initialAvatars;
let shownAvatar = avatarOf(persona, initialConfig.display, avatarList);
let shownTint = tintOf(persona, initialConfig.display);
let swapChain = Promise.resolve();
let personaToken = 0;
let trioEnabled = initialConfig.personas?.trio === true;
let layout = { mode: 'solo', focus: null };
let castKey = null;
const stances = {};
let attentive = true;
let helloCount = 0;

let serverDisplay = initialConfig.display || {};
let serverDisplayKey = canonical(serverDisplay);
let sentDisplayKey = null;
let pendingDisplay = null;
let displaySaveTimer = 0;
let calibrating = false;

let mic = null;
let micState = 'pending';
let micMode = 'normal';
let muted = false;
let phoneOn = false;
let pushToTalkHeld = false;
let playbackEndedAt = -Infinity;
let vadOpen = false;
let utteranceCount = 0;
let draft = null;
let caption = '';
let captionOpen = false;
let lastUtteranceAt = 0;
let browserStt = null;
let usingBrowserStt = false;

let awake = false;
let graceOver = false;

let visionCfg = initialConfig.vision || {};
let visionWanted = null;
let visionSaveTimer = 0;
let announceCamera = false;

function stageLook(display) {
  const { avatar, ...look } = display;
  return { ...look, tint: tintOf(persona, display) };
}

applyAccent(tintOf(persona, serverDisplay));
const holo = await loadHologram($('stage'), {
  display: { ...stageLook(serverDisplay), avatar: shownAvatar },
  avatarsBaseUrl: '/avatars/',
  onDisplayConfigChange: onRendererDisplayChange,
  onError(error) {
    console.error('Hologram error', error);
    toast(`Holograma: ${error?.message || error}`, 'error');
  },
});
let verticalMsg = null;
const scenes = createScenes({
  holo,
  config: initialConfig.vertical,
  nameOf: (id) => personas.find((p) => p.id === id)?.name ?? (persona?.id === id ? persona.name : id),
  onChange: () => showVerticalHud(),
});
const visuals = createVisuals({ holo, config: initialConfig.visuals, blocked: (turn) => scenes.claims(turn) });

const hud = createHud($('hud'), {
  readInfo: () => {
    const info = holo.info;
    const kind = holo.kind === 'stub' ? 'orbe básico' : 'renderizador';
    return { renderer: `${kind} · ${info.avatar ?? '—'}`, fps: info.fps, quality: info.quality, vertical: verticalText() };
  },
});

const drawer = createDrawer($('drawer'), { onKey: (key) => keys.press(key) });

function onRendererDisplayChange(display) {
  applyAccent(display.tint);
  pendingDisplay = display;
  clearTimeout(displaySaveTimer);
  displaySaveTimer = setTimeout(saveDisplay, DISPLAY_SAVE_DELAY_MS);
}

async function saveDisplay() {
  if (REMOTE) {
    pendingDisplay = null;
    return;
  }
  const display = { ...pendingDisplay, avatar: serverDisplay.avatar, tint: serverDisplay.tint };
  pendingDisplay = null;
  sentDisplayKey = canonical(display);
  try {
    await api('PATCH', '/api/config', { display });
  } catch (error) {
    toast(`No pude guardar la calibración: ${error.message}`, 'error');
  }
}

function canonical(value) {
  return JSON.stringify(value, (_key, v) => (v && typeof v === 'object' && !Array.isArray(v)
    ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b)))
    : v));
}

function onDisplayMessage({ config, calibrate }) {
  if (!config) return;
  const key = canonical(config);
  const changed = key !== serverDisplayKey;
  const ownEcho = key === sentDisplayKey;
  serverDisplayKey = key;
  serverDisplay = config;
  if (ownEcho) sentDisplayKey = null;
  if (changed) applyDisplay(config);
  if (calibrate === true) setCalibrating(true);
  else if (calibrate === false && !changed && !ownEcho) setCalibrating(false);
}

function applyDisplay(config) {
  serverDisplay = config;
  const look = stageLook(config);
  if (calibrating) delete look.calibration;
  applyAccent(look.tint);
  holo.setDisplayConfig(look);
  shownTint = look.tint;
  refreshStage();
}

function showTint(tint) {
  applyAccent(tint);
  if (tint === shownTint) return;
  shownTint = tint;
  holo.setDisplayConfig({ tint });
}

function refreshStage() {
  if (castable()) return refreshCast();
  const tint = tintOf(persona, serverDisplay);
  const avatar = avatarOf(persona, serverDisplay, avatarList);
  hud.set('persona', `${persona?.name ?? '—'} · ${avatar}`);
  if (avatar === shownAvatar) {
    showTint(tint);
    return false;
  }
  applyAccent(tint);
  shownAvatar = avatar;
  swapChain = swapChain.then(() => swapTo(avatar));
  return true;
}

function castable() {
  return trioEnabled && Boolean(holo.setCast) && personas.length >= 2;
}

function refreshCast() {
  const specs = personas.map((p) => {
    const avatar = avatarOf(p, serverDisplay, avatarList);
    return { id: p.id, spec: avatar, fallback: fallbackOf(p, avatar, avatarList) };
  });
  const key = JSON.stringify(specs);
  const trio = layout.mode === 'trio';
  hud.set('persona', trio ? `Los tres · ${personas.map((p) => p.name).join(', ')}` : `${persona?.name ?? '—'} · ${avatarOf(persona, serverDisplay, avatarList)}`);
  showTint(tintOf(trio ? null : persona, serverDisplay));
  const focus = layout.focus ?? persona?.id;
  if (key !== castKey) {
    castKey = key;
    console.info(`[persona] setCast(${specs.map((s) => s.spec).join(', ')}) · ${layout.mode} ${focus}`);
    swapChain = swapChain.then(() => Promise.race([holo.setCast(specs), sleep(SWAP_TIMEOUT_MS * 3)]))
      .catch((error) => console.warn('Cast failed', error))
      .then(() => holo.setLayout(layout.mode, layout.focus ?? persona?.id));
  } else {
    holo.setLayout(layout.mode, focus);
  }
  showStances();
  return false;
}

function onLayout(next) {
  if (!next?.mode) return;
  layout = { mode: next.mode === 'trio' ? 'trio' : 'solo', focus: next.focus ?? null };
  showCharacterText();
  if (castable()) refreshCast();
}

const stanceLayer = document.createElement('div');
stanceLayer.className = 'stance-layer';
document.body.append(stanceLayer);
const stanceStyle = document.createElement('style');
stanceStyle.textContent = `.stance-layer{position:fixed;inset:0;pointer-events:none;z-index:5}
.stance{position:absolute;transform:translate(-50%,0);font:700 clamp(28px,5vmin,64px)/1 system-ui,sans-serif;
transition:opacity .3s;text-shadow:0 0 12px currentColor}
.stance.agree{color:#3ddc84}.stance.disagree{color:#ff4d4d}`;
document.head.append(stanceStyle);

function setStance(personaId, value) {
  if (!personaId) return;
  stances[personaId] = value ?? null;
  showStances();
}

const pendingStances = new Map();

function onStance(personaId, value) {
  if (!personaId) return;
  if (value == null) {
    pendingStances.delete(personaId);
    setStance(personaId, null);
  } else {
    pendingStances.set(personaId, value);
  }
}

function stanceStarts(personaId) {
  if (!pendingStances.has(personaId)) return;
  setStance(personaId, pendingStances.get(personaId));
  pendingStances.delete(personaId);
}

function showStances() {
  const spots = layout.mode === 'trio' && holo.castScreen ? holo.castScreen() : [];
  const shown = new Set();
  for (const spot of spots) {
    const value = stances[spot.id];
    if (!spot.visible || (value !== 'agree' && value !== 'disagree')) continue;
    shown.add(spot.id);
    let badge = stanceLayer.querySelector(`[data-persona="${CSS.escape(spot.id)}"]`);
    if (!badge) {
      badge = document.createElement('span');
      badge.dataset.persona = spot.id;
      stanceLayer.append(badge);
    }
    badge.className = `stance ${value}`;
    badge.textContent = value === 'agree' ? '✓' : '✗';
    badge.setAttribute('aria-label', value === 'agree' ? 'de acuerdo' : 'en desacuerdo');
    badge.style.left = `${spot.x}px`;
    badge.style.top = `${spot.y}px`;
  }
  for (const badge of [...stanceLayer.children]) if (!shown.has(badge.dataset.persona)) badge.remove();
}
setInterval(() => {
  if (layout.mode === 'trio' && Object.values(stances).some(Boolean)) showStances();
}, 200);

async function swapTo(avatar) {
  if (avatar !== shownAvatar) return;
  const tint = tintOf(persona, serverDisplay);
  const fallback = fallbackOf(persona, avatar, avatarList);
  console.info(`[persona] ${persona?.id ?? '—'}: ${holo.swapAvatar ? 'swapAvatar' : 'loadAvatar'}(${avatar}, tint ${tint})`);
  try {
    let done;
    if (holo.swapAvatar) {
      done = holo.swapAvatar(avatar, { tint, fallback });
    } else {
      holo.setDisplayConfig({ tint });
      done = holo.loadAvatar(avatar);
    }
    await Promise.race([done, sleep(SWAP_TIMEOUT_MS)]);
  } catch (error) {
    console.warn('Avatar swap failed', error);
  }
  shownTint = tintOf(persona, serverDisplay);
  holo.setDisplayConfig({ tint: shownTint });
}

function setPersona(next) {
  if (!next?.id) return;
  const switched = persona?.id !== undefined && persona.id !== next.id;
  persona = { ...next, ...(personas.find((p) => p.id === next.id) || {}) };
  showCharacterText();
  scenes.setPersona(persona.id);
  if (!refreshStage() && switched && !castable()) holo.pulse('glitch');
}

function adoptConfig(config) {
  if (config.audio && JSON.stringify(config.audio) !== JSON.stringify(audioCfg)) applyAudioConfig(config.audio);
  if (Array.isArray(config.personas?.list)) personas = config.personas.list;
  if (config.personas) trioEnabled = config.personas.trio === true;
  if (config.visuals) visuals.setConfig(config.visuals);
  if (config.vertical) scenes.setConfig(config.vertical);
}

async function onPersona(next) {
  if (!next?.id) return;
  const token = ++personaToken;
  const config = await api('GET', '/api/config').catch(() => null);
  if (token !== personaToken) return;
  if (config) adoptConfig(config);
  setPersona(next);
}

function genderOf(personaId) {
  return (personas.find((p) => p.id === personaId) || persona)?.gender;
}

function showCharacterText() {
  const name = layout.mode === 'trio' && personas.length >= 2 ? 'Los tres' : persona?.name || 'jotahcron';
  $('gate-name').textContent = name;
  document.title = `${name} · holograma`;
  showAttention();
}

function setAttentive(awake) {
  const next = awake !== false;
  if (next !== attentive) {
    attentive = next;
    $('stage').classList.toggle('asleep', !next);
    if (next) holo.pulse('wake');
  }
  showAttention();
}

function showAttention() {
  const a = persona?.gender === 'n' ? 'o' : ending(persona);
  const them = persona?.gender === 'n' ? 'lo' : pronoun(persona);
  const mode = audioCfg.listen_mode === 'name' ? `responde si ${them} nombras` : 'responde siempre';
  hud.set('attention', `${attentive ? `atent${a}` : `dormid${a}`} · ${mode}`);
}

function setCalibrating(on) {
  calibrating = on;
  holo.setCalibrating(on);
  if (on) drawer.close();
  if (on) chooser.close();
}

function setCalibratingHere(on) {
  setCalibrating(on);
  api('POST', '/api/display/calibrate', { on }).catch(() => {});
}

const voice = createVoice({
  onStart: () => holo.setAnalyser(null),
  onMouth: (value) => holo.setMouth(value),
  onEnd: () => {
    holo.setMouth(0);
    holo.setAnalyser(player.analyser);
  },
});

const player = createPlayer(ctx, {
  voice,
  report: (msg) => socket.send(msg),
  onChunkStart(chunk) {
    holo.setSpeaker?.(chunk.persona);
    stanceStarts(chunk.persona);
    scenes.chunkStarted(chunk);
    visuals.chunkStarted(chunk);
    if (!chunk.reaction) {
      caption = captionOpen && chunk.text ? `${caption} ${chunk.text}` : chunk.text;
      captionOpen = chunk.open;
      holo.setCaption(caption || null);
    }
    if (chunk.emotion !== 'neutral') holo.setExpression(chunk.emotion, 0.8, (chunk.duration ?? 2) * 1000 + 800);
    if (lastUtteranceAt) {
      hud.roundTrip(performance.now() - lastUtteranceAt);
      lastUtteranceAt = 0;
    }
  },
  onTurnEnd: (id, stopped) => {
    scenes.turnEnded(id, stopped);
    visuals.turnEnded(id, stopped);
    caption = '';
    captionOpen = false;
    holo.setCaption(null);
    holo.setSpeaker?.(null);
  },
  onActiveChange(active) {
    hud.set('playback', active ? `turno ${player.turnId ?? ''}` : 'en silencio');
    if (!active) {
      playbackEndedAt = performance.now();
      setTimeout(refreshMicMode, HALF_DUPLEX_TAIL_MS + 10);
      setTimeout(refreshMicMode, REPLY_TAIL_MS + 10);
    }
    refreshMicMode();
  },
});
holo.setAnalyser(player.analyser);

function answering() {
  return player.active || serverState === 'thinking' || serverState === 'speaking'
    || performance.now() - playbackEndedAt < REPLY_TAIL_MS;
}

function currentMicMode() {
  const speaking = player.active || performance.now() - playbackEndedAt < HALF_DUPLEX_TAIL_MS;
  if (audioCfg.half_duplex === true && speaking) return 'gated';
  if (audioCfg.stop_word_only === false) {
    if (player.active) return audioCfg.barge_in === false ? 'hold' : 'strict';
    return 'normal';
  }
  if (answering()) return audioCfg.barge_in === false ? 'hold' : 'near';
  return 'normal';
}

function refreshMicMode() {
  micMode = currentMicMode();
  mic?.setMode(micMode);
  const detail = micState === 'ready'
    ? `${MIC_TEXT[micMode]}${muted ? ' · apagado' : ''} · ${ctx.sampleRate} Hz → 16 kHz`
    : MIC_TEXT[micState];
  hud.set('mic', detail);
}

const micHandlers = {
  onLevel(level) {
    voiceCal.onLevel(level);
    if (micState === 'starting') {
      micState = 'ready';
      refreshMicMode();
    }
    holo.setMicLevel(micMode === 'gated' ? 0 : level.level);
    hud.level(level);
  },
  onSpeechStart(reason) {
    if (voiceCal.mic.speechStart(reason)) return;
    if (reason === 'near') {
      hud.set('vad', 'voz cerca, ¿es un «no»?…');
      return;
    }
    if (player.active && micMode === 'strict') {
      player.stop(BARGE_IN_FADE_S);
      socket.send({ type: 'interrupt', reason: 'barge_in' });
    }
    socket.send({ type: 'vad', speaking: true });
    vadOpen = true;
    holo.setState('listening');
    hud.set('vad', reason === 'ptt' ? 'pulsar para hablar…' : 'voz detectada…');
  },
  onSpeechEnd(pcm, reason, draftNumber) {
    if (voiceCal.mic.speechEnd(pcm, reason)) return;
    hud.set('vad', `${(pcm.length / 16000).toFixed(2)} s (${reason})`);
    const opened = vadOpen;
    vadOpen = false;
    const confirms = draft && draft.n === draftNumber ? draft.id : null;
    if (!confirms) cancelDraft();
    draft = null;
    if (usingBrowserStt) {
      if (opened) socket.send({ type: 'vad', speaking: false });
      return;
    }
    const header = { type: 'utterance', id: `u${++utteranceCount}`, sample_rate: 16000, samples: pcm.length,
      reason: reason === 'ptt' ? 'ptt' : 'vad' };
    if (confirms) header.confirms = confirms;
    if (reason === 'near') header.during_reply = true;
    if (socket.sendWithBinary(header, pcm.buffer)) {
      if (reason !== 'near') lastUtteranceAt = performance.now();
    } else if (reason !== 'near') {
      toast('Sin conexión: no pude enviar lo que dijiste.', 'error');
      holo.setState(HOLO_STATE[serverState]);
    }
  },
  onSpeechPause(pcm, draftNumber) {
    if (voiceCal.mic.speechPause(draftNumber, audioCfg.vad_silence_ms ?? 650)) return;
    cancelDraft();
    const header = { type: 'utterance', id: `d${++utteranceCount}`, sample_rate: 16000, samples: pcm.length,
      reason: 'vad', draft: true };
    if (!usingBrowserStt && audioCfg.early_pause_ms > 0 && socket.sendWithBinary(header, pcm.buffer)) {
      draft = { n: draftNumber, id: header.id };
    } else {
      mic?.endpoint(draftNumber, audioCfg.vad_silence_ms ?? 650);
    }
  },
  onSpeechResume(draftNumber) {
    if (draft?.n === draftNumber) cancelDraft();
  },
  onSpeechAbort(reason) {
    if (voiceCal.mic.speechAbort()) return;
    cancelDraft();
    if (vadOpen) socket.send({ type: 'vad', speaking: false });
    vadOpen = false;
    if (reason !== 'near') holo.setState(HOLO_STATE[serverState]);
    hud.set('vad', reason === 'near' ? 'descartado (no era un «no»)' : 'descartado');
  },
};

const PHONE_MIC_TEXT = {
  certificate: 'El teléfono no confía todavía en el certificado de la PC: instálalo con el QR 2 y actívalo en '
    + 'Configuración > General > Información > Confianza de certificados.',
  denied: 'No tengo permiso para usar el micrófono. En Safari toca «aA» junto a la dirección > Configuración del '
    + 'sitio web > Micrófono > Permitir, y recarga la página.',
  unavailable: 'No pude abrir el micrófono del teléfono',
};

function cancelDraft() {
  if (!draft) return;
  socket.send({ type: 'utterance_cancel', id: draft.id });
  draft = null;
}

function onEndpoint(msg) {
  if (!draft || msg.id !== draft.id || !Number.isFinite(msg.wait_ms)) return;
  mic?.endpoint(draft.n, msg.wait_ms);
  hud.set('vad', `pausa: ${msg.end === 'incomplete' ? 'espero a que termines' : 'te escucho'} (${msg.wait_ms} ms)`);
}

function showPhoneMicProblem(error) {
  if (!REMOTE) return;
  let text = PHONE_MIC_TEXT.unavailable;
  if (!window.isSecureContext || !navigator.mediaDevices || error?.name === 'SecurityError') {
    text = PHONE_MIC_TEXT.certificate;
  } else if (error?.name === 'NotAllowedError') {
    text = PHONE_MIC_TEXT.denied;
  } else {
    const reason = error?.message || error?.name;
    text = `${text}${reason ? ` (${reason})` : ''}. Revisa que ninguna otra app lo esté usando y recarga la página.`;
  }
  const box = $('mic-problem');
  box.textContent = text;
  box.hidden = false;
}

async function startMic() {
  if (VIEWER) {
    micState = 'viewer';
    refreshMicMode();
    updateGate();
    return;
  }
  if (!micOpening) {
    micState = 'unavailable';
    if (REMOTE) showPhoneMicProblem(null);
    else toast('Este navegador no me deja usar el micrófono.', 'error');
    showMicSign();
    refreshMicMode();
    updateGate();
    return;
  }
  try {
    mic = await micOpening;
    mic.listen(micHandlers);
    configureMic();
    mic.setMuted(muted || phoneOn);
    if (pushToTalkHeld) mic.ptt(true);
    micState = 'starting';
  } catch (error) {
    console.warn('Microphone unavailable', error);
    micState = error.name === 'NotAllowedError' ? 'denied' : 'unavailable';
    if (REMOTE) {
      showPhoneMicProblem(error);
    } else {
      toast(micState === 'denied'
        ? 'No tengo permiso para el micrófono. Puedes escribirme desde el panel (S).'
        : 'No encuentro un micrófono. Puedes escribirme desde el panel (S).', 'error');
    }
  }
  showMicSign();
  refreshMicMode();
  updateGate();
}

function applyAudioConfig(audio) {
  if (!audio) return;
  audioCfg = audio;
  configureMic();
  refreshMicMode();
  showCharacterText();
}

function applyProviders(providers) {
  const stt = providers?.stt || {};
  const wanted = !stt.ok && !stt.loading;
  if (wanted && !browserStt) browserStt = createBrowserStt({ lang: 'es-ES', onText: sendBrowserText });
  const use = wanted && browserStt !== null;
  if (use === usingBrowserStt) return;
  usingBrowserStt = use;
  $('stt-sign').hidden = !use;
  if (use && !muted && !phoneOn) browserStt.start();
  else browserStt?.stop();
}

function sendBrowserText(text) {
  if (audioCfg.stop_word_only === false) {
    if (player.active && micMode !== 'strict') return;
    if (player.active) {
      player.stop(BARGE_IN_FADE_S);
      socket.send({ type: 'interrupt', reason: 'barge_in' });
    }
    socket.send({ type: 'text', text, source: 'browser_stt' });
    return;
  }
  const during = answering();
  if (during && (micMode === 'hold' || micMode === 'gated')) return;
  socket.send({ type: 'text', text, source: 'browser_stt', ...(during ? { during_reply: true } : {}) });
}

function setPushToTalk(down) {
  if (down === pushToTalkHeld) return;
  pushToTalkHeld = down;
  if (down) {
    wake();
    if (answering()) {
      player.stop(BARGE_IN_FADE_S);
      socket.send({ type: 'interrupt', reason: 'ptt' });
    }
    if (micState === 'denied' || micState === 'unavailable') toast('No tengo micrófono.', 'error');
    else if (muted) toast('El micrófono está apagado (M).');
  }
  mic?.ptt(down);
}

function labelSign(sign, text) {
  sign.title = text;
  sign.querySelector('svg')?.setAttribute('aria-label', text);
}

function showMicSign() {
  const sign = $('mic-sign');
  sign.hidden = !muted && micState !== 'denied' && micState !== 'unavailable';
  if (micState === 'denied') labelSign(sign, 'Micrófono sin permiso');
  else if (micState === 'unavailable') labelSign(sign, 'No hay micrófono');
  else labelSign(sign, 'Micrófono apagado (M)');
}

function toggleMute() {
  muted = !muted;
  mic?.setMuted(muted || phoneOn);
  if (usingBrowserStt) {
    if (muted || phoneOn) browserStt.stop();
    else browserStt.start();
  }
  holo.setMicLevel(0);
  showMicSign();
  refreshMicMode();
  toast(muted ? 'Micrófono apagado' : 'Micrófono encendido', 'info', { ms: SIGN_TOAST_MS, key: 'mic' });
}

const CAMERA_DENIED = 'No tengo permiso para usar la cámara. Permítela en el navegador (el icono de la cámara en la '
  + 'barra de direcciones) o apágala con la tecla C.';

const camera = createCamera({
  onChange(state, error) {
    showCameraSign(state);
    hud.set('camera', CAMERA_TEXT[state]);
    reportCamera();
    if (state === 'on' && announceCamera) toast('Cámara encendida', 'info', { ms: SIGN_TOAST_MS, key: 'camera' });
    if (state !== 'opening') announceCamera = false;
    if (state === 'denied' && error) toast(CAMERA_DENIED, 'error');
    else if (state === 'unavailable' && wantsCamera()) toast('No encuentro una cámara: no puedo mirar.', 'error');
  },
});

function showCameraSign(state) {
  const sign = $('camera-sign');
  sign.hidden = state !== 'opening' && state !== 'on' && state !== 'denied';
  sign.dataset.state = state;
  labelSign(sign, state === 'denied' ? 'Cámara sin permiso (C la apaga)' : 'Cámara encendida (C)');
}

function wantsCamera() {
  return !REMOTE && visionCfg.enabled === true && document.visibilityState === 'visible';
}

function syncCamera() {
  hud.set('camera', CAMERA_TEXT[camera.state]);
  camera.want(wantsCamera());
}

let reportedCamera = null;
function reportCamera(force = false) {
  if (!force && camera.on === reportedCamera) return;
  if (socket?.send({ type: 'camera', on: camera.on })) reportedCamera = camera.on;
}

function applyVision(vision) {
  if (!vision) return;
  visionCfg = { ...visionCfg, ...vision };
  if (visionWanted !== null) visionCfg.enabled = visionWanted;
  syncCamera();
}

function toggleCamera() {
  const enabled = visionCfg.enabled !== true;
  visionWanted = enabled;
  visionCfg = { ...visionCfg, enabled };
  announceCamera = enabled;
  syncCamera();
  if (!enabled) toast('Cámara apagada', 'info', { ms: SIGN_TOAST_MS, key: 'camera' });
  clearTimeout(visionSaveTimer);
  visionSaveTimer = setTimeout(saveVision, VISION_SAVE_DELAY_MS);
}

async function saveVision() {
  const enabled = visionWanted;
  try {
    await api('PATCH', '/api/config', { vision: { enabled } });
  } catch (error) {
    if (visionWanted !== enabled) return;
    visionWanted = null;
    announceCamera = false;
    applyVision({ enabled: !enabled });
    toast(`No pude ${enabled ? 'encender' : 'apagar'} la cámara: ${error.message}`, 'error');
    return;
  }
  if (visionWanted === enabled) visionWanted = null;
}

async function onLook(msg) {
  const id = String(msg.id || '');
  let frame = null;
  try {
    frame = await camera.capture({
      maxSide: Number(msg.max_side || visionCfg.max_side) || 512,
      quality: Number(msg.jpeg_quality || visionCfg.jpeg_quality) || 0.8,
    });
  } catch (error) {
    console.warn('Camera capture failed', error);
  }
  if (!frame) {
    socket.send({ type: 'frame', id, error: camera.state === 'denied' ? 'denied' : 'no_camera' });
    return;
  }
  const { data, ...meta } = frame;
  socket.sendWithBinary({ type: 'frame', id, ...meta, bytes: data.byteLength }, data);
  hud.set('camera', `${CAMERA_TEXT[camera.state]} · última foto ${meta.width}×${meta.height}`);
}

document.addEventListener('visibilitychange', syncCamera);

function handleMessage(msg, data) {
  switch (msg.type) {
    case 'hello':
      voiceCal.setVoice(msg.voice);
      applyAudioConfig(msg.config?.audio);
      if (msg.config?.display) {
        serverDisplayKey = canonical(msg.config.display);
        applyDisplay(msg.config.display);
      }
      if (helloCount++ > 0 || !avatarList) {
        listAvatars().then((list) => {
          if (!list) return;
          avatarList = list;
          refreshStage();
        });
      }
      if (!personas.length && Array.isArray(msg.personas)) personas = msg.personas;
      if (msg.layout) layout = { mode: msg.layout.mode === 'trio' ? 'trio' : 'solo', focus: msg.layout.focus ?? null };
      for (const [id, value] of Object.entries(msg.stances || {})) stances[id] = value;
      onPersona(msg.persona);
      setAttentive(msg.awake);
      setServerState(msg.state);
      applyProviders(msg.providers);
      applyVision(msg.vision);
      setPhoneMode(msg.phone?.connected);
      if (msg.vertical) onVertical(msg.vertical);
      break;
    case 'phone': setPhoneMode(msg.connected); break;
    case 'vertical': onVertical(msg); break;
    case 'persona': onPersona(msg.persona); break;
    case 'layout': onLayout(msg); break;
    case 'stance': onStance(msg.persona, msg.value); break;
    case 'vision': applyVision(msg.vision); break;
    case 'look': onLook(msg); break;
    case 'attention':
      setAttentive(msg.awake);
      refreshConfig();
      break;
    case 'providers': applyProviders(msg.providers); break;
    case 'state': setServerState(msg.state); break;
    case 'transcript':
      if (EMBEDDED && msg.role === 'user' && wantsOut(msg.text)) {
        leaveEmbed('voice');
        break;
      }
      scenes.heard(msg);
      visuals.heard(msg);
      break;
    case 'audio':
      if (data) player.enqueueAudio(msg, data);
      break;
    case 'speak_text':
      if (!phoneOn) player.enqueueSpeech({ ...msg, gender: genderOf(msg.persona) });
      break;
    case 'interrupt':
      player.stop();
      scenes.stop(msg.turn ?? null);
      pendingStances.clear();
      break;
    case 'person': holo.pulse('wake'); break;
    case 'memory': holo.pulse(msg.event === 'forgotten' ? 'memory-forgotten' : 'memory-saved'); break;
    case 'metrics': hud.metrics(msg); break;
    case 'endpoint': onEndpoint(msg); break;
    case 'voice':
      voiceCal.handleMessage(msg);
      refreshConfig();
      break;
    case 'voice_calibration':
    case 'voice_sample_result':
      voiceCal.handleMessage(msg);
      break;
    case 'ignored':
      hud.set('vad', msg.reason === 'other_voice' ? 'otra voz: ignorada' : 'ignorado');
      break;
    case 'display': onDisplayMessage(msg); break;
    case 'error':
      holo.pulse('error');
      toast(msg.message || ERROR_TEXT[msg.code] || 'Algo salió mal.', 'error');
      break;
  }
}

function setServerState(state) {
  serverState = HOLO_STATE[state] ? state : 'idle';
  holo.setState(HOLO_STATE[serverState]);
  hud.set('state', STATE_TEXT[serverState]);
  refreshMicMode();
  if (serverState === 'idle' && !player.active) scenes.idle();
}

const voiceCal = createVoiceCalibration({
  $,
  kind: REMOTE ? 'phone' : 'pc',
  socket: { send: (msg) => socket.send(msg), sendWithBinary: (header, data) => socket.sendWithBinary(header, data) },
  toast,
  getMic: () => mic,
  micProblem: () => {
    if (micState === 'denied' || micState === 'unavailable') return 'No tengo micrófono en este dispositivo.';
    return muted ? 'El micrófono está apagado: préndelo con M.' : '';
  },
  onStart() {
    drawer.close();
    closePhone();
    showKeys(false);
    chooser.close();
    player.stop(BARGE_IN_FADE_S);
    cancelDraft();
    if (vadOpen) socket.send({ type: 'vad', speaking: false });
    vadOpen = false;
    holo.setState(HOLO_STATE[serverState]);
  },
  onConfigChange: configureMic,
});

let everConnected = false;
const socket = connectSocket({
  role: VIEWER ? 'viewer' : 'device',
  client: 'holo-web/0.1',
  onMessage: handleMessage,
  onStatus(status) {
    hud.set('socket', SOCKET_TEXT[status]);
    if (status === 'open' && everConnected) player.reset();
    if (status !== 'open') draft = null;
    if (status !== 'open') voiceCal.disconnected();
    if (status === 'open') everConnected = true;
    if (status === 'open') reportCamera(true);
  },
});

function configureMic() {
  if (!mic) return;
  mic.configure(voiceCal.effectiveAudio(audioCfg));
  mic.setAutoGain?.(voiceCal.autoGain(audioCfg));
}

async function refreshConfig() {
  const config = await api('GET', '/api/config').catch(() => null);
  if (!config) return;
  adoptConfig(config);
  if (persona?.id) setPersona(persona);
}

setInterval(() => {
  if (socket.connected && document.visibilityState === 'visible') refreshConfig();
}, CONFIG_POLL_MS);

function updateGate() {
  hud.set('audio', `${ctx.state === 'running' ? 'activo' : 'bloqueado'} · ${ctx.sampleRate} Hz`);
  const blocked = ctx.state !== 'running' || micState === 'pending';
  $('gate').hidden = !blocked || !graceOver;
  $('gate-hint').textContent = ctx.state === 'running' && micState === 'pending'
    ? 'Permite el micrófono para que pueda escucharte.'
    : 'El navegador necesita un toque para activar el sonido.';
  if (!blocked && !awake) {
    awake = true;
    holo.pulse('wake');
  }
}

function wake() {
  ctx.resume().catch(() => {});
  requestWakeLock();
}

ctx.addEventListener('statechange', updateGate);
setTimeout(() => {
  graceOver = true;
  updateGate();
}, GATE_GRACE_MS);
showCharacterText();
hud.set('persona', `${persona?.name ?? '—'} · ${shownAvatar}`);

autoHideCursor(document.body);
const requestWakeLock = keepScreenAwake();

function showKeys(on) {
  $('keys').hidden = !on;
  if (on) drawer.releaseFocus();
}

function intercept(key) {
  if (voiceCal.intercept(key)) return true;
  if (chooser.intercept(key)) return true;
  if (!$('links').hidden) {
    if (key === '1' || key === 'escape') closeLinks();
    return true;
  }
  if (!$('keys').hidden) {
    showKeys(false);
    return true;
  }
  if (!$('phone').hidden) {
    closePhone();
    return true;
  }
  if (!$('viewer-qr').hidden) {
    closeViewerQr();
    return true;
  }
  if (key === 'escape' && drawer.open) {
    drawer.close();
    return true;
  }
  return false;
}

function wantsOut(text) {
  const folded = String(text || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim();
  return folded.split(' ').length <= 10 && EXIT_WORDS.test(folded);
}

function leaveEmbed(reason) {
  interrupt();
  window.parent.postMessage({ type: 'jotahcron:leave', reason }, '*');
}

function interrupt() {
  player.stop(BARGE_IN_FADE_S);
  scenes.stop();
  socket.send({ type: 'interrupt', reason: 'button' });
}

const keys = bindKeys({
  isCalibrating: () => calibrating,
  intercept,
  onCalibrationEnd: () => setCalibratingHere(false),
  onPushToTalk: VIEWER ? () => {} : setPushToTalk,
  actions: VIEWER ? { d: () => hud.toggle() } : {
    x: () => openChooser(),
    m: toggleMute,
    c: toggleCamera,
    s: () => drawer.toggle(),
    escape: EMBEDDED ? () => leaveEmbed('key') : interrupt,
    t: showPhone,
    q: showViewerQr,
    1: showLinks,
    k: () => setCalibratingHere(!calibrating),
    d: () => hud.toggle(),
    '?': () => showKeys(true),
    h: () => showKeys(true),
    v: () => voiceCal.start(),
  },
});
if (VIEWER) $('drawer').hidden = true;

function enterFullscreen() {
  if (LAUNCHED || EMBEDDED || document.fullscreenElement || !document.fullscreenEnabled) return;
  if (window.innerWidth >= screen.width && window.innerHeight >= screen.height) return;
  document.documentElement.requestFullscreen({ navigationUI: 'hide' })
    .then(() => navigator.keyboard?.lock?.(['Escape']))
    .catch(() => {});
}

for (const type of ['pointerdown', 'pointerup', 'touchend', 'keydown']) {
  window.addEventListener(type, () => {
    wake();
    enterFullscreen();
  }, true);
}

window.addEventListener('pointerdown', (event) => {
  if (chooser.isOpen) chooser.close();
  else if (!$('keys').hidden) showKeys(false);
  else if (!$('phone').hidden) closePhone();
  else if (!$('viewer-qr').hidden) closeViewerQr();
  else if (drawer.open && !drawer.contains(event.target)) drawer.close();
});

const chooser = createModeChooser({
  $,
  toast,
  onOpen() {
    drawer.close();
    closePhone();
    showKeys(false);
  },
  async save(id) {
    await api('PATCH', '/api/config', { vertical: { active: id } });
    const seen = verticalMsg;
    api('GET', '/api/vertical').then((view) => {
      if (verticalMsg === seen) onVertical(view);
    }).catch(() => {});
  },
  fetchVertical: () => api('GET', '/api/vertical'),
});

function openChooser() {
  if (REMOTE || calibrating) return;
  chooser.open();
}

function onVertical(msg) {
  if (!msg || typeof msg !== 'object') return;
  const before = verticalMsg?.active;
  verticalMsg = msg;
  scenes.setVertical(msg);
  chooser.set(msg);
  showVerticalHud();
  if (before !== undefined && before !== msg.active) {
    const name = (msg.modes || []).find((m) => m.id === msg.active)?.name || msg.active;
    toast(`Modo ${name}`, 'info', { ms: 2400, key: 'vertical' });
  }
}

function dataLabel(current) {
  if (current.example) return 'datos de ejemplo';
  if (current.own !== false) return 'tus datos';
  const source = current.data?.fuente?.nombre;
  return typeof source === 'string' && source ? `lote de ${source}` : 'datos del modo';
}

function verticalText() {
  if (!verticalMsg) return 'normal';
  const current = verticalMsg.active !== 'normal' ? verticalMsg.current : null;
  if (!current) return verticalMsg.problem ? `normal · ${verticalMsg.problem}` : 'normal';
  const shown = holo.scene;
  const scene = shown ? `escena ${shown.id} (${shown.phase})` : (scenes.scene ? `escena ${scenes.scene.id}` : 'sin escena');
  const text = `${current.name || current.id} · ${dataLabel(current)} · ${scene}`;
  return verticalMsg.problem ? `${text} · ${verticalMsg.problem}` : text;
}

function showVerticalHud() {
  hud.set('vertical', verticalText());
}

async function showPhone() {
  if (REMOTE) return;
  drawer.close();
  $('phone').hidden = false;
  renderPhone({ state: 'starting' });
  try {
    renderPhone(await api('POST', '/api/phone'));
  } catch (error) {
    renderPhone({ state: 'error', error: error.message });
  }
}

function closePhone() {
  $('phone').hidden = true;
}

let linksToken = 0;

async function showLinks() {
  if (REMOTE) return;
  drawer.close();
  closePhone();
  closeViewerQr();
  showKeys(false);
  const token = ++linksToken;
  $('links').hidden = false;
  const view = await api('GET', '/api/links').catch(() => null);
  if (token !== linksToken || $('links').hidden || !view) return;
  for (const link of view.links || []) {
    const img = $(`links-qr-${link.id}`);
    if (img) img.src = link.qr;
  }
}

function closeLinks() {
  linksToken++;
  $('links').hidden = true;
}

let viewerTimer = 0;

async function showViewerQr() {
  if (REMOTE) return;
  drawer.close();
  closePhone();
  $('viewer-qr').hidden = false;
  renderViewerQr({ state: 'starting' });
  try {
    renderViewerQr(await api('POST', '/api/viewer'));
  } catch (error) {
    renderViewerQr({ state: 'error', error: error.message });
  }
  clearInterval(viewerTimer);
  viewerTimer = setInterval(async () => {
    if ($('viewer-qr').hidden) {
      clearInterval(viewerTimer);
      return;
    }
    const view = await api('GET', '/api/viewer').catch(() => null);
    if (view) renderViewerQr(view);
  }, 2000);
}

function closeViewerQr() {
  $('viewer-qr').hidden = true;
  clearInterval(viewerTimer);
}

function renderViewerQr(view) {
  const on = view.state === 'on' && view.qr;
  const status = $('viewer-qr-status');
  status.classList.toggle('phone-error', view.state === 'error');
  if (view.state === 'starting') status.textContent = 'Preparando… La primera vez Windows te pide permiso para el firewall.';
  else if (view.state === 'error') status.textContent = view.error || 'No pude preparar el QR.';
  else {
    const n = Number(view.watching) || 0;
    status.textContent = n ? `Mirando ahora: ${n}.` : 'Escanéalo con la cámara de cualquier teléfono conectado al mismo WiFi.';
  }
  $('viewer-qr-box').hidden = !on;
  if (!on) return;
  $('viewer-qr-img').src = view.qr;
  $('viewer-qr-url').textContent = view.url;
}

function renderPhone(view) {
  const on = view.state === 'on';
  const status = $('phone-status');
  status.classList.toggle('phone-error', view.state === 'error');
  if (view.state === 'starting') status.textContent = 'Prendiendo el WiFi de la PC… La primera vez Windows te pide permiso.';
  else if (view.state === 'error') status.textContent = view.error || 'No pude prender el WiFi de la PC.';
  else if (view.connected) status.textContent = 'El teléfono ya está conectado.';
  else status.textContent = 'Escanea con la cámara del teléfono, en orden.';
  $('phone-steps').hidden = !on;
  if (!on) return;
  $('phone-qr-wifi').src = view.qr.wifi;
  $('phone-qr-cert').src = view.qr.cert;
  $('phone-qr-app').src = view.qr.app;
  $('phone-wifi').textContent = `${view.ssid} · contraseña ${view.password}`;
  $('phone-cert-step').classList.toggle('phone-new', Boolean(view.new_certificate));
}

function setPhoneMode(connected) {
  const on = Boolean(connected) && !REMOTE;
  if (on === phoneOn) return;
  phoneOn = on;
  player.setSilent(on);
  mic?.setMuted(muted || on);
  if (usingBrowserStt) {
    if (muted || on) browserStt.stop();
    else browserStt.start();
  }
  holo.setMicLevel(0);
  if (on) closePhone();
  toast(on ? 'Teléfono conectado: ahora hablas y escuchas por el teléfono.'
    : 'El teléfono se desconectó: vuelvo a escuchar aquí.', 'info', { key: 'phone' });
}

window.addEventListener('dragover', (event) => {
  if (!event.dataTransfer?.types.includes('Files')) return;
  event.preventDefault();
  document.body.classList.add('dropping');
});
window.addEventListener('dragleave', (event) => {
  if (!event.relatedTarget) document.body.classList.remove('dropping');
});
window.addEventListener('drop', async (event) => {
  event.preventDefault();
  event.stopPropagation();
  document.body.classList.remove('dropping');
  const files = [...(event.dataTransfer?.files || [])];
  const file = files.find((f) => /\.vrm$/i.test(f.name)) || files.find((f) => isPortrait(f));
  if (!file) {
    toast('Suelta un archivo .vrm o una imagen (.jpg, .png, .webp) para cambiar el avatar.');
    return;
  }
  try {
    await holo.loadAvatar(file);
    toast(`Avatar cargado: ${file.name}`);
  } catch (error) {
    toast(`No pude cargar ese avatar: ${error.message}`, 'error');
  }
}, true);

wake();
startMic();
syncCamera();
