import { chooseScene, createSceneLexicon, normalizeSceneConfig, roleTitle, trackOf } from './scenes-match.js';
import { wordOffset } from './visuals-match.js';

const FORM_S = 0.6;
const TITLE_S = 3.5;
const SPEECH_CHARS_PER_S = 14;
const FORGET_TURNS = 16;

export function createScenes({
  holo, config, nameOf = (id) => id, now = () => performance.now() / 1000,
  setTimer = (fn, ms) => setTimeout(fn, ms), clearTimer = (id) => clearTimeout(id), onChange = () => {},
}) {
  const supported = typeof holo?.showScene === 'function';
  let cfg = normalizeSceneConfig(config);
  let active = 'normal';
  let current = null;
  let lexicon = createSceneLexicon([]);
  let stagePersona = null;
  let titled = null;
  let stage = null;
  let pending = null;
  let lingerTimer = null;
  let maxTimer = null;
  let token = 0;
  let expired = null;
  const claimed = new Set();
  const ended = new Set();
  const asked = new Map();
  const missing = new Set();
  const missingKey = (turn, type) => `${turn ?? ''}|${type}`;
  const switchTurns = new Set();
  let arrived = null;

  const on = () => supported && cfg.scenes && active !== 'normal' && Boolean(current);
  const remember = (set, turn) => {
    if (turn == null) return;
    set.add(turn);
    while (set.size > FORGET_TURNS) set.delete(set.values().next().value);
  };
  const stopTimer = (id) => {
    if (id != null) clearTimer(id);
    return null;
  };

  function cancelPending() {
    if (pending) clearTimer(pending.timer);
    pending = null;
  }

  function leave({ instant = false } = {}) {
    lingerTimer = stopTimer(lingerTimer);
    maxTimer = stopTimer(maxTimer);
    if (!stage) return;
    stage = null;
    token++;
    holo.clearScene?.({ instant });
    onChange(null);
  }

  function linger() {
    if (!stage || lingerTimer != null) return;
    lingerTimer = setTimer(() => {
      lingerTimer = null;
      leave();
    }, cfg.scene_linger_s * 1000);
  }

  function show(scene, turn, persona) {
    if (!on() || missing.has(missingKey(turn, scene.type)) || (expired?.id === scene.id && expired.turn === turn)) return;
    remember(claimed, turn);
    if (stage?.scene.id === scene.id) {
      cancelPending();
      stage.turn = turn;
      lingerTimer = stopTimer(lingerTimer);
      if (ended.has(turn)) linger();
      return;
    }
    const wait = stage ? stage.shownAt + cfg.scene_min_s - now() : 0;
    if (wait > 0) {
      schedule(scene, turn, persona, wait);
      return;
    }
    cancelPending();
    lingerTimer = stopTimer(lingerTimer);
    maxTimer = stopTimer(maxTimer);
    holo.clearVisual?.();
    const mine = ++token;
    stage = { scene, turn, shownAt: now(), token: mine };
    expired = null;
    maxTimer = setTimer(() => {
      maxTimer = null;
      expired = { id: scene.id, turn: stage?.turn };
      leave();
    }, cfg.scene_max_s * 1000);
    onChange(scene);
    let shown;
    try {
      shown = holo.showScene({ id: scene.id, type: scene.type, spec: scene, data: current?.data ?? null,
        persona: persona ?? stagePersona, form: FORM_S });
    } catch (error) {
      shown = false;
      console.warn('[scenes] showScene failed', error);
    }
    const failed = () => {
      if (stage?.token !== mine) return;
      missing.add(missingKey(turn, scene.type));
      while (missing.size > FORGET_TURNS) missing.delete(missing.values().next().value);
      claimed.delete(turn);
      stage = null;
      maxTimer = stopTimer(maxTimer);
      lingerTimer = stopTimer(lingerTimer);
      onChange(null);
    };
    Promise.resolve(shown).then((ok) => ok === false && failed(), (error) => {
      console.warn('[scenes] showScene failed', error);
      failed();
    });
    if (ended.has(turn)) linger();
  }

  function schedule(scene, turn, persona, delayS) {
    if (delayS <= 0) {
      show(scene, turn, persona);
      return;
    }
    cancelPending();
    remember(claimed, turn);
    pending = { scene, turn, persona, timer: setTimer(() => {
      pending = null;
      show(scene, turn, persona);
    }, delayS * 1000) };
  }

  function offStage() {
    cancelPending();
    leave();
  }

  function showTitle(force = false) {
    if (active === 'normal' || !current) return;
    if (!stagePersona || (!force && titled === stagePersona)) return;
    const text = roleTitle(current, stagePersona, nameOf(stagePersona));
    if (!text) return;
    titled = stagePersona;
    holo.setTitle?.(text, TITLE_S);
  }

  function stop(turn = null) {
    if (pending && (turn == null || pending.turn === turn)) cancelPending();
    if (stage && (turn == null || stage.turn === turn)) leave({ instant: true });
  }

  return {
    claims(turn) {
      if (turn == null) return false;
      if (on() && claimed.has(turn)) return true;
      return active !== 'normal' && Boolean(current) && switchTurns.has(turn);
    },

    get scene() {
      return stage?.scene ?? null;
    },

    get active() {
      return active;
    },

    setVertical(message) {
      if (!message || typeof message !== 'object') return;
      const wasOn = active !== 'normal' && Boolean(current);
      active = typeof message.active === 'string' ? message.active : 'normal';
      current = active !== 'normal' && message.current && typeof message.current === 'object' ? message.current : null;
      lexicon = createSceneLexicon(current?.scenes);
      const isOn = active !== 'normal' && Boolean(current);
      if (!on() || (stage && !lexicon.scenes.some((s) => s.id === stage.scene.id))) offStage();
      if (pending && !lexicon.scenes.some((s) => s.id === pending.scene.id)) cancelPending();
      if (!isOn) titled = null;
      else if (!wasOn) showTitle(true);
    },

    setConfig(vertical) {
      if (!vertical) return;
      cfg = normalizeSceneConfig(vertical);
      if (!on()) offStage();
    },

    setPersona(personaId) {
      if (!personaId) return;
      if (stagePersona && stagePersona !== personaId) arrived = personaId;
      stagePersona = personaId;
      showTitle();
    },

    heard(msg) {
      if (!on() || msg?.role !== 'user' || !msg.text) return;
      const hit = chooseScene(msg.text, lexicon, { track: trackOf(current, stagePersona) });
      if (!hit) return;
      if (msg.turn != null) {
        asked.set(msg.turn, hit.scene);
        while (asked.size > FORGET_TURNS) asked.delete(asked.keys().next().value);
      }
      show(hit.scene, msg.turn, stagePersona);
    },

    chunkStarted(chunk) {
      if (!chunk?.text || chunk.reaction) return;
      const persona = chunk.persona ?? stagePersona;
      if (arrived != null && persona === arrived) {
        arrived = null;
        remember(switchTurns, chunk.turn);
      }
      if (!on() || switchTurns.has(chunk.turn)) return;
      const hit = chooseScene(chunk.text, lexicon, { track: trackOf(current, persona) });
      if (!hit) return;
      const there = (scene) => stage?.scene.id === scene.id || pending?.scene.id === scene.id;
      const question = asked.get(chunk.turn);
      if (question && question.general !== true && there(question)) return;
      if (hit.scene.general === true && (stage || pending) && !there(hit.scene)) return;
      const duration = chunk.duration > 0 ? chunk.duration : chunk.text.length / SPEECH_CHARS_PER_S;
      const at = wordOffset(chunk.text, hit, duration);
      schedule(hit.scene, chunk.turn, persona, Math.max(0, at - FORM_S));
    },

    turnEnded(turn, stopped) {
      if (stopped) {
        stop(turn);
        return;
      }
      remember(ended, turn);
      if (stage && stage.turn === turn) linger();
    },

    idle() {
      if (stage) remember(ended, stage.turn);
      if (pending) remember(ended, pending.turn);
      linger();
    },

    stop,
  };
}
