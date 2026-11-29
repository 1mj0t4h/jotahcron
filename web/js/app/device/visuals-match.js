export function fold(text) {
  return String(text ?? '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
}

export function tokenize(text) {
  const out = [];
  for (const m of String(text ?? '').matchAll(/[\p{L}\p{N}]+/gu)) {
    out.push({ word: fold(m[0]), start: m.index, end: m.index + m[0].length });
  }
  return out;
}

export const STOP = new Set(`
  sobre bajo como para nada sal llama vela cara vez tiempo hora dia mundo tierra corazon mano ojo pie nota clave
  dado regla metro red radio marco cruz banda cadena juego bomba senal luz pila cola carta te lima mono bola cubo
  pluma foco lente orden fin punto parte lado forma vida cosa caso momento manera papel copa hoja banco pinta lata
  golpe marca medio cuadro arco disco tabla tarjeta boton oro cabeza piso fondo nivel base campo fuente camino
  color
`.trim().split(/\s+/));

const CUES = new Set(`
  el la los las un una unos unas al del de en con sin por sobre bajo entre hacia hasta desde tras a ante
  mi tu su mis tus sus nuestro nuestra nuestros nuestras este esta estos estas ese esa esos esas aquel aquella
  aquellos aquellas otro otra otros otras cada algun alguna algunos algunas ningun ninguna mucho mucha muchos
  muchas poco poca pocos pocas varios varias dos tres cuatro cinco seis siete ocho nueve diez cien mil tanto tanta
  tantos tantas
`.trim().split(/\s+/));
const ADJECTIVES = new Set(`
  gran grande grandes pequeno pequena pequenos pequenas chico chica chiquito chiquita enorme enormes nuevo nueva
  viejo vieja hermoso hermosa bonito bonita lindo linda precioso preciosa pobre buen buena mal mala primer primera
  ultimo ultima mismo misma solo sola propio propia rico rica famoso famosa simple verdadero verdadera
`.trim().split(/\s+/));
const COLOUR = new Set(['color', 'colores', 'tono']);

const REQUEST_VERBS = new Set(`
  muestrame mostrame muestra mostra muestranos mostranos muestres mostres ensename ensenanos ensena ensenes
  mostrarme ensenarme dibujame dibuja dibujanos dibujes dibujas dibujar dibujarme dibujo dibujito haceme hazme
`.trim().split(/\s+/));
const SEE_LEADS = new Set(['quiero', 'quisiera', 'queremos', 'puedo', 'podemos', 'dejame', 'deja', 'podria', 'podrias',
  'puedes', 'podes', 'gustaria']);
const REQUEST_REACH = 6;

export function singulars(word) {
  const out = [word];
  if (word.length > 3 && word.endsWith('ces')) out.push(word.slice(0, -3) + 'z');
  if (word.length > 3 && word.endsWith('es')) out.push(word.slice(0, -2));
  if (word.length > 2 && word.endsWith('s')) out.push(word.slice(0, -1));
  return out;
}

export function createLexicon(index, own = []) {
  const words = index?.words ?? {};
  const emoji = index?.emoji ?? [];
  const images = new Map();
  for (const image of own ?? []) {
    const key = tokenize(image?.name ?? '').map((t) => t.word).join(' ');
    if (key && image.url && !images.has(key)) images.set(key, image.url);
  }
  let maxWords = 1;
  for (const key of [...Object.keys(words), ...images.keys()]) maxWords = Math.max(maxWords, key.split(' ').length);
  return {
    maxWords: Math.min(maxWords, 4),
    lookup(key) {
      if (images.has(key)) return { key, kind: 'image', emoji: null, url: images.get(key) };
      const found = words[key];
      if (!found?.length) return null;
      if (typeof found[0] === 'string' && found[0].startsWith('svg:')) {
        return { key, kind: 'svg', emoji: null, url: `/vendor/drawings/${found[0].slice(4)}.svg` };
      }
      const files = found.map((i) => index?.files?.[i]).filter(Boolean).map((f) => `/vendor/twemoji/${f}.svg`);
      return { key, kind: 'emoji', emoji: found.map((i) => emoji[i]).filter(Boolean), url: null, files };
    },
  };
}

function lookupAt(lexicon, toks, i, n) {
  const options = toks.slice(i, i + n).map((t) => singulars(t.word));
  const combos = (k) => (k === options.length ? [[]] : combos(k + 1).flatMap((rest) => options[k].map((w) => [w, ...rest])));
  for (const combo of combos(0)) {
    const entry = lexicon.lookup(combo.join(' '));
    if (entry) return entry;
  }
  return null;
}

export function findMentions(text, lexicon) {
  const toks = tokenize(text);
  const out = [];
  for (let i = 0; i < toks.length;) {
    let hit = null;
    for (let n = Math.min(lexicon.maxWords, toks.length - i); n >= 1 && !hit; n--) {
      const entry = lookupAt(lexicon, toks, i, n);
      if (entry) hit = { entry, n };
    }
    if (!hit) {
      i++;
      continue;
    }
    const before = toks[i - 1]?.word;
    const cued = CUES.has(before) || (ADJECTIVES.has(before) && CUES.has(toks[i - 2]?.word));
    const colour = COLOUR.has(before) || COLOUR.has(toks[i - 2]?.word);
    out.push({
      key: hit.entry.key, entry: hit.entry, start: toks[i].start, end: toks[i + hit.n - 1].end, index: i,
      cued, colour, stop: hit.n === 1 && hit.entry.kind !== 'image' && STOP.has(toks[i].word),
    });
    i += hit.n;
  }
  return out;
}

export function findRequest(text, lexicon) {
  const toks = tokenize(text);
  let from = -1;
  for (let i = 0; i < toks.length && from < 0; i++) {
    const w = toks[i].word;
    if (REQUEST_VERBS.has(w)) from = i + 1;
    else if ((w === 'ver' || w === 'verla' || w === 'verlo') && SEE_LEADS.has(toks[i - 1]?.word)) from = i + 1;
    else if (w === 'como' && (toks[i + 1]?.word === 'es' || toks[i + 1]?.word === 'son')) from = i + 2;
  }
  if (from < 0) return null;
  return findMentions(text, lexicon).find((m) => m.index >= from && m.index < from + REQUEST_REACH && !m.colour) ?? null;
}

export const DEFAULTS = Object.freeze({ enabled: true, hold_s: 4, request_hold_s: 6, gap_s: 10, form_s: 0.7, back_s: 0.8,
  min_words: 5 });

export function normalizeConfig(raw) {
  const v = raw && typeof raw === 'object' ? raw : {};
  const num = (key, lo, hi) => {
    const x = Number(v[key]);
    return Number.isFinite(x) ? Math.min(hi, Math.max(lo, x)) : DEFAULTS[key];
  };
  return {
    enabled: v.enabled === undefined ? DEFAULTS.enabled : v.enabled !== false,
    hold_s: num('hold_s', 1, 15), request_hold_s: num('request_hold_s', 1, 20), gap_s: num('gap_s', 0, 120),
    form_s: num('form_s', 0.2, 2), back_s: num('back_s', 0.2, 2), min_words: Math.round(num('min_words', 0, 40)),
  };
}

const FORGET_TURNS = 8;

export class VisualPolicy {
  #cfg;
  #now;
  #turns = new Map();
  #lastKey = null;
  #lastAt = -Infinity;

  constructor(config, now) {
    this.#cfg = normalizeConfig(config);
    this.#now = now;
  }

  get config() {
    return this.#cfg;
  }

  setConfig(config) {
    this.#cfg = normalizeConfig(config);
  }

  #turn(id) {
    let t = this.#turns.get(id);
    if (!t) {
      t = { named: new Set(), used: false, words: 0 };
      this.#turns.set(id, t);
      while (this.#turns.size > FORGET_TURNS) this.#turns.delete(this.#turns.keys().next().value);
    }
    return t;
  }

  heard(turnId, text, lexicon) {
    if (!this.#cfg.enabled || !lexicon) return null;
    const t = this.#turn(turnId);
    for (const m of findMentions(text, lexicon)) if (!m.stop && !m.colour) t.named.add(m.key);
    const asked = findRequest(text, lexicon);
    if (!asked) return null;
    t.used = true;
    this.#mark(asked.key);
    return { mention: asked, hold: this.#cfg.request_hold_s, request: true };
  }

  spoken(turnId, text, { reaction = false, more = false } = {}, lexicon) {
    const cfg = this.#cfg;
    if (!cfg.enabled || !lexicon || reaction || !text) return null;
    const t = this.#turn(turnId);
    t.words += tokenize(text).length;
    const short = t.words < cfg.min_words && !more;
    if (t.used || short || this.#now() - this.#lastAt < cfg.gap_s) return null;
    const fits = findMentions(text, lexicon).filter((m) => m.cued && !m.stop && !m.colour && m.key !== this.#lastKey);
    const pick = t.named.size ? fits.find((m) => t.named.has(m.key)) : fits[0];
    if (!pick) return null;
    t.used = true;
    this.#mark(pick.key);
    return { mention: pick, hold: cfg.hold_s, request: false };
  }

  missed(turnId, key) {
    const t = this.#turns.get(turnId);
    if (t) t.used = false;
    if (this.#lastKey === key) {
      this.#lastKey = null;
      this.#lastAt = -Infinity;
    }
  }

  #mark(key) {
    this.#lastKey = key;
    this.#lastAt = this.#now();
  }
}

export function wordOffset(text, mention, duration) {
  const length = String(text ?? '').length;
  if (!length || !(duration > 0)) return 0;
  return (duration * mention.start) / length;
}
