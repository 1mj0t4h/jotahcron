import { singulars, tokenize } from './visuals-match.js';

const clean = (text) => tokenize(text).map((t) => t.word);

export function createSceneLexicon(scenes) {
  const list = (Array.isArray(scenes) ? scenes : []).filter((s) => s && typeof s.id === 'string' && s.id);
  const words = new Map();
  const phrases = [];
  const add = (word, index) => {
    const at = words.get(word) || [];
    if (!at.includes(index)) at.push(index);
    words.set(word, at);
  };
  list.forEach((scene, index) => {
    for (const raw of Array.isArray(scene.words) ? scene.words : []) {
      const [word, ...rest] = clean(raw);
      if (!word) continue;
      if (rest.length) {
        phrases.push({ words: [word, ...rest], scene: index, points: 2 });
        continue;
      }
      for (const form of singulars(word)) if (form === word || form.length >= 3) add(form, index);
    }
    for (const raw of Array.isArray(scene.phrases) ? scene.phrases : []) {
      const parts = clean(raw);
      if (parts.length === 1) for (const form of singulars(parts[0])) add(form, index);
      else if (parts.length > 1) phrases.push({ words: parts, scene: index, points: 2 });
    }
  });
  phrases.sort((a, b) => b.words.length - a.words.length || a.scene - b.scene);
  return { scenes: list, words, phrases };
}

const same = (word, want) => word === want || singulars(word).includes(want);

export function findSceneMentions(text, lexicon) {
  const toks = tokenize(text);
  const out = [];
  if (!lexicon?.scenes?.length) return out;
  for (let i = 0; i < toks.length;) {
    const phrase = lexicon.phrases.find((p) => p.words.every((w, k) => toks[i + k] && same(toks[i + k].word, w)));
    if (phrase) {
      out.push({ scene: phrase.scene, points: phrase.points, start: toks[i].start, end: toks[i + phrase.words.length - 1].end });
      i += phrase.words.length;
      continue;
    }
    const at = singulars(toks[i].word).map((w) => lexicon.words.get(w)).find(Boolean);
    for (const scene of at ?? []) out.push({ scene, points: 1, start: toks[i].start, end: toks[i].end });
    i++;
  }
  return out;
}

export function chooseScene(text, lexicon, { track = null } = {}) {
  const mentions = findSceneMentions(text, lexicon);
  if (!mentions.length) return null;
  const totals = new Map();
  for (const m of mentions) {
    const t = totals.get(m.scene) || { points: 0, first: m };
    t.points += m.points;
    totals.set(m.scene, t);
  }
  let best = null;
  for (const [index, t] of totals) {
    const scene = lexicon.scenes[index];
    const mine = track != null && scene.track === track;
    const general = scene.general === true;
    const better = !best || (general !== best.general ? !general : t.points > best.points
      || (t.points === best.points && mine && !best.mine)
      || (t.points === best.points && mine === best.mine && index < best.index));
    if (better) best = { index, points: t.points, mine, general, first: t.first };
  }
  return { scene: lexicon.scenes[best.index], points: best.points, start: best.first.start, end: best.first.end };
}

export function trackOf(current, personaId) {
  if (!current?.tracks || !personaId) return null;
  for (const [track, info] of Object.entries(current.tracks)) if (info?.persona === personaId) return track;
  return null;
}

export function roleTitle(current, personaId, name) {
  if (!current || !name) return null;
  const track = trackOf(current, personaId);
  const role = track ? current.tracks[track]?.title : current.name;
  return role ? `${name} · ${role}` : null;
}

export const DEFAULTS = Object.freeze({ scenes: true, scene_min_s: 3, scene_linger_s: 4, scene_max_s: 45 });

export function normalizeSceneConfig(raw) {
  const v = raw && typeof raw === 'object' ? raw : {};
  const num = (key, lo, hi) => {
    const x = Number(v[key]);
    return Number.isFinite(x) ? Math.min(hi, Math.max(lo, x)) : DEFAULTS[key];
  };
  const out = {
    scenes: v.scenes === undefined ? DEFAULTS.scenes : v.scenes !== false,
    scene_min_s: num('scene_min_s', 0, 60),
    scene_linger_s: num('scene_linger_s', 0, 120),
    scene_max_s: num('scene_max_s', 1, 900),
  };
  out.scene_max_s = Math.max(out.scene_max_s, out.scene_min_s);
  return out;
}
