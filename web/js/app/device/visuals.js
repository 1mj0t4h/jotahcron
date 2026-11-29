import { createLexicon, VisualPolicy, wordOffset } from './visuals-match.js';

const INDEX_URL = '/vendor/visuals-es.json';
const IMAGES_URL = '/api/visuals';
const EMOJI_FONT = '"Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji","Segoe UI Symbol",sans-serif';
const DRAW_PX = 384;
const TEST_PX = 40;
const MIN_FORM_S = 0.25;
const SPEECH_CHARS_PER_S = 14;
const IMAGES_EVERY_MS = 30000;
const IMAGE_TIMEOUT_MS = 4000;

const glyphs = new Map();
const images = new Map();

function paint(emoji, px, fill) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = px;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.font = `${Math.round(px * 0.72)}px ${EMOJI_FONT}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = fill;
  ctx.fillText(emoji, px / 2, px / 2);
  return { canvas, ctx, width: ctx.measureText(emoji).width };
}

export function canDraw(emoji) {
  const red = paint(emoji, TEST_PX, '#ff0000');
  const blue = paint(emoji, TEST_PX, '#0000ff');
  if (red.width > TEST_PX * 0.72 * 1.6) return false;
  const a = red.ctx.getImageData(0, 0, TEST_PX, TEST_PX).data;
  const b = blue.ctx.getImageData(0, 0, TEST_PX, TEST_PX).data;
  let covered = 0;
  let differ = 0;
  for (let i = 0; i < a.length; i += 4) {
    if (a[i + 3] < 64) continue;
    covered++;
    if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 2] - b[i + 2]) > 60) differ++;
  }
  return covered > TEST_PX * TEST_PX * 0.02 && differ < covered * 0.05;
}

function cropped(canvas) {
  const { width, height } = canvas;
  const data = canvas.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, width, height).data;
  let [x0, y0, x1, y1] = [width, height, -1, -1];
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (data[(y * width + x) * 4 + 3] > 8) {
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
      }
    }
  }
  if (x1 < 0) return null;
  const out = document.createElement('canvas');
  out.width = x1 - x0 + 5;
  out.height = y1 - y0 + 5;
  out.getContext('2d').drawImage(canvas, x0 - 2, y0 - 2, out.width, out.height, 0, 0, out.width, out.height);
  return out;
}

export function emojiCanvas(emoji) {
  if (!glyphs.has(emoji)) glyphs.set(emoji, canDraw(emoji) ? cropped(paint(emoji, DRAW_PX, '#ffffff').canvas) : null);
  return glyphs.get(emoji);
}

export function imageCanvas(url) {
  if (!images.has(url)) {
    images.set(url, new Promise((resolve) => {
      const img = new Image();
      const timer = setTimeout(() => resolve(null), IMAGE_TIMEOUT_MS);
      img.onload = () => {
        clearTimeout(timer);
        const w = img.naturalWidth || DRAW_PX;
        const h = img.naturalHeight || DRAW_PX;
        const k = DRAW_PX / Math.max(w, h);
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(w * k));
        canvas.height = Math.max(1, Math.round(h * k));
        canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
        resolve(canvas);
      };
      img.onerror = () => {
        clearTimeout(timer);
        resolve(null);
      };
      img.src = url;
    }));
    images.get(url).then((canvas) => canvas || images.delete(url));
  }
  return images.get(url);
}

export function drawingFor(entry) {
  if (!entry) return null;
  if (entry.kind === 'emoji') {
    if (entry.files?.length) {
      const fallback = entry.emoji;
      return imageCanvas(entry.files[0]).then((canvas) => canvas || drawingFor({ ...entry, files: [], emoji: fallback }));
    }
    for (const emoji of entry.emoji) {
      const canvas = emojiCanvas(emoji);
      if (canvas) return canvas;
    }
    return null;
  }
  return imageCanvas(entry.url);
}

export function createVisuals({ holo, config, now = () => performance.now() / 1000, blocked = () => false }) {
  const supported = typeof holo?.showVisual === 'function';
  const policy = new VisualPolicy(config, now);
  let index = null;
  let lexicon = null;
  let listedAt = -Infinity;
  let shownTurn = null;
  const timers = new Map();

  async function listImages() {
    listedAt = performance.now();
    try {
      const res = await fetch(IMAGES_URL, { cache: 'no-store' });
      const body = res.ok ? await res.json() : null;
      if (index) lexicon = createLexicon(index, body?.images ?? []);
    } catch {
      if (index && !lexicon) lexicon = createLexicon(index, []);
    }
  }

  async function load() {
    try {
      const res = await fetch(INDEX_URL);
      index = res.ok ? await res.json() : null;
    } catch (error) {
      console.warn('[visuals] no dictionary', error);
    }
    if (index) {
      lexicon = createLexicon(index, []);
      await listImages();
    }
  }
  const ready = supported ? load() : Promise.resolve();

  function cancel(turn) {
    clearTimeout(timers.get(turn));
    timers.delete(turn);
  }

  function show(turn, hit, delay, form) {
    const key = hit.mention.key;
    const drawing = drawingFor(hit.mention.entry);
    if (!drawing) {
      policy.missed(turn, key);
      return;
    }
    cancel(turn);
    timers.set(turn, setTimeout(async () => {
      timers.delete(turn);
      const source = await drawing;
      if (!source || !policy.config.enabled || blocked(turn)) {
        policy.missed(turn, key);
        return;
      }
      const shown = holo.showVisual({ source, seconds: hit.hold, form, back: policy.config.back_s, key });
      if (shown === false) policy.missed(turn, key);
      else shownTurn = turn;
    }, Math.max(0, delay) * 1000));
  }

  return {
    ready,

    heard(msg) {
      if (!supported || msg?.role !== 'user' || !msg.text || blocked(msg.turn)) return;
      const hit = policy.heard(msg.turn, msg.text, lexicon);
      if (hit) show(msg.turn, hit, 0, policy.config.form_s);
    },

    chunkStarted(chunk) {
      if (!supported || !chunk?.text || blocked(chunk.turn)) return;
      const more = chunk.open === true || chunk.more === true;
      const hit = policy.spoken(chunk.turn, chunk.text, { reaction: chunk.reaction, more }, lexicon);
      if (!hit) return;
      const duration = chunk.duration > 0 ? chunk.duration : chunk.text.length / SPEECH_CHARS_PER_S;
      const at = wordOffset(chunk.text, hit.mention, duration);
      const form = Math.min(policy.config.form_s, Math.max(MIN_FORM_S, at));
      show(chunk.turn, hit, at - form, form);
    },

    turnEnded(id, stopped) {
      if (!supported) return;
      cancel(id);
      if (stopped && shownTurn === id) holo.clearVisual?.();
    },

    setConfig(visuals) {
      if (!supported || !visuals) return;
      policy.setConfig(visuals);
      if (!policy.config.enabled) {
        for (const turn of [...timers.keys()]) cancel(turn);
        holo.clearVisual?.();
      } else if (index && performance.now() - listedAt > IMAGES_EVERY_MS) {
        listImages();
      }
    },
  };
}
