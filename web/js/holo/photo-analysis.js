import { LANDMARK_COUNT, FACE_OVAL, LIPS_OUTER_UPPER, LIPS_OUTER_LOWER, LIPS_INNER_UPPER, LIPS_INNER_LOWER, EYES }
  from './photo-landmarks.js';
import { boxBlur, guidedFilter, pushPull, scanlinePeriod, removeScanlines, polygonMask, resize } from './photo-image.js';

export const ANALYSIS_VERSION = 8;

const VISION_BASE = new URL('../../vendor/mediapipe/', import.meta.url).href;
const DB_NAME = 'jotahcron-holo';
const DB_STORE = 'portraits';
const MEMORY_CACHE = 4;
const MAX_SIDE = 1600;
const CLASS = { background: 0, hair: 1, bodySkin: 2, faceSkin: 3, clothes: 4, other: 5 };

const memory = new Map();
let runtime = null;

export class PortraitError extends Error {}

const MEDIAPIPE_NOISE = /^(?:[IW]\d{4} \d\d:\d\d:\d\d|INFO: |Graph successfully started running)/;

function quiet(run) {
  const saved = {};
  for (const level of ['log', 'info', 'warn', 'error']) {
    saved[level] = console[level];
    console[level] = (...args) => {
      if (typeof args[0] === 'string' && MEDIAPIPE_NOISE.test(args[0])) return;
      saved[level].apply(console, args);
    };
  }
  const restore = () => Object.assign(console, saved);
  let out;
  try {
    out = run();
  } catch (error) {
    restore();
    throw error;
  }
  if (out && typeof out.then === 'function') return out.finally(restore);
  restore();
  return out;
}

async function loadRuntime() {
  let vision;
  try {
    vision = await import(VISION_BASE + 'tasks-vision.js');
  } catch {
    throw new PortraitError('Falta el análisis facial (web/vendor/mediapipe). Ejecuta scripts/setup_vision.py');
  }
  const fileset = {
    wasmLoaderPath: VISION_BASE + 'vision_wasm_internal.js',
    wasmBinaryPath: VISION_BASE + 'vision_wasm_internal.wasm',
  };
  const model = async (name) => {
    const res = await fetch(VISION_BASE + name).catch(() => null);
    if (!res?.ok) throw new PortraitError(`Falta el modelo ${name}. Ejecuta scripts/setup_vision.py`);
    return new Uint8Array(await res.arrayBuffer());
  };
  const [faceModel, segModel] = await Promise.all([model('face_landmarker.task'), model('selfie_multiclass_256x256.tflite')]);
  const landmarker = await vision.FaceLandmarker.createFromOptions(fileset, {
    baseOptions: { modelAssetBuffer: faceModel, delegate: 'CPU' },
    runningMode: 'IMAGE',
    numFaces: 1,
    minFaceDetectionConfidence: 0.3,
    minFacePresenceConfidence: 0.3,
  });
  const segmenter = await vision.ImageSegmenter.createFromOptions(fileset, {
    baseOptions: { modelAssetBuffer: segModel, delegate: 'CPU' },
    runningMode: 'IMAGE',
    outputConfidenceMasks: true,
    outputCategoryMask: false,
  });
  return { landmarker, segmenter };
}

function getRuntime() {
  if (!runtime) {
    runtime = quiet(loadRuntime);
    runtime.catch(() => { runtime = null; });
  }
  return runtime;
}

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(DB_STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function dbGet(key) {
  try {
    const db = await openDb();
    try {
      return await new Promise((resolve, reject) => {
        const req = db.transaction(DB_STORE, 'readonly').objectStore(DB_STORE).get(key);
        req.onsuccess = () => resolve(req.result ?? null);
        req.onerror = () => reject(req.error);
      });
    } finally {
      db.close();
    }
  } catch {
    return null;
  }
}

async function dbPut(key, value) {
  try {
    const db = await openDb();
    try {
      await new Promise((resolve, reject) => {
        const tx = db.transaction(DB_STORE, 'readwrite');
        const store = tx.objectStore(DB_STORE);
        store.put(value, key);
        const prefix = `v${ANALYSIS_VERSION}:`;
        store.getAllKeys().onsuccess = (ev) => {
          for (const old of ev.target.result) if (typeof old === 'string' && !old.startsWith(prefix)) store.delete(old);
        };
        tx.oncomplete = resolve;
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error);
      });
    } finally {
      db.close();
    }
  } catch {
  }
}

function remember(key, analysis) {
  memory.delete(key);
  memory.set(key, analysis);
  while (memory.size > MEMORY_CACHE) memory.delete(memory.keys().next().value);
}

async function cacheKey(blob, label) {
  let digest = '';
  try {
    const hash = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
    digest = [...new Uint8Array(hash, 0, 12)].map((b) => b.toString(16).padStart(2, '0')).join('');
  } catch {
    digest = `${label}:${blob.lastModified ?? ''}`;
  }
  return `v${ANALYSIS_VERSION}:${blob.size}:${digest}`;
}

const IMAGE_RE = /\.(jpe?g|png|webp)(?:[?#].*)?$/i;

export function isImageSource(spec) {
  if (typeof File !== 'undefined' && spec instanceof File) return /^image\//.test(spec.type) || IMAGE_RE.test(spec.name);
  if (typeof Blob !== 'undefined' && spec instanceof Blob) return /^image\//.test(spec.type);
  return typeof spec === 'string' && (IMAGE_RE.test(spec) || /^data:image\//i.test(spec));
}

export function sourceLabel(source) {
  if (typeof File !== 'undefined' && source instanceof File) return source.name;
  if (typeof source !== 'string') return 'retrato';
  if (/^data:/i.test(source)) return 'retrato';
  return decodeURIComponent(source.split(/[?#]/)[0].split('/').pop() || 'retrato');
}

async function readBlob(source, label) {
  if (typeof Blob !== 'undefined' && source instanceof Blob) return source;
  let res;
  try {
    res = await fetch(source, { cache: 'no-store' });
  } catch {
    throw new PortraitError(`No pude cargar el retrato ${label}`);
  }
  if (!res.ok) throw new PortraitError(`No pude cargar el retrato ${label} (${res.status})`);
  return res.blob();
}

async function decode(blob, label) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(blob);
  } catch {
    throw new PortraitError(`El archivo ${label} no es una imagen que pueda leer`);
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const w = Math.max(1, Math.round(bitmap.width * scale));
  const h = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = new OffscreenCanvas(w, h);
  const g = canvas.getContext('2d', { willReadFrequently: true });
  g.drawImage(bitmap, 0, 0, w, h);
  bitmap.close();
  const pixels = g.getImageData(0, 0, w, h);
  const sw = Math.max(1, Math.round(w / 2));
  const sh = Math.max(1, Math.round(h / 2));
  const half = new OffscreenCanvas(sw, sh).getContext('2d', { willReadFrequently: true });
  half.drawImage(canvas, 0, 0, sw, sh);
  return { w, h, pixels, rgba: pixels.data, small: half.getImageData(0, 0, sw, sh) };
}

export async function analysePortrait(source, { cache = true } = {}) {
  const t0 = performance.now();
  const label = sourceLabel(source);
  const blob = await readBlob(source, label);
  const key = await cacheKey(blob, label);
  const hit = cache ? memory.get(key) ?? await dbGet(key) : null;
  if (hit && hit.version === ANALYSIS_VERSION) {
    remember(key, hit);
    return { ...hit, label, cached: true, ms: Math.round(performance.now() - t0) };
  }
  const steps = {};
  let mark = performance.now();
  const step = (name) => {
    const now = performance.now();
    steps[name] = Math.round(now - mark);
    mark = now;
  };
  const [image, rt] = await Promise.all([decode(blob, label), getRuntime()]);
  step('load');
  const { w, h } = image;

  const faces = quiet(() => rt.landmarker.detect(image.pixels));
  const points = faces?.faceLandmarks?.[0];
  if (!points || points.length < LANDMARK_COUNT) throw new PortraitError(`No encontré una cara en el retrato ${label}`);
  const landmarks = new Float32Array(LANDMARK_COUNT * 3);
  for (let i = 0; i < LANDMARK_COUNT; i++) {
    landmarks[i * 3] = points[i].x * w;
    landmarks[i * 3 + 1] = points[i].y * h;
    landmarks[i * 3 + 2] = points[i].z * w;
  }
  step('landmarks');

  const seg = quiet(() => rt.segmenter.segment(image.small));
  const masks = (seg.confidenceMasks ?? []).map((m) => {
    const data = { w: m.width, h: m.height, values: Float32Array.from(m.getAsFloat32Array()) };
    m.close();
    return data;
  });
  seg.close?.();
  if (masks.length < 5) throw new PortraitError(`No pude separar a la persona del fondo en ${label}`);
  step('segment');

  const result = processPortrait(image.rgba, w, h, landmarks, masks);
  step('matte');
  const analysis = { version: ANALYSIS_VERSION, key, width: w, height: h, landmarks, ...result, steps };
  remember(key, analysis);
  dbPut(key, analysis);
  return { ...analysis, label, cached: false, ms: Math.round(performance.now() - t0) };
}

export function warmUpPortraitRuntime() {
  return getRuntime().then(() => true, () => false);
}

const pt = (lm, i) => [lm[i * 3], lm[i * 3 + 1]];

function processPortrait(src, w, h, lm, masks) {
  const n = w * h;
  const rgba = new Uint8ClampedArray(src);
  const eyeDist = Math.hypot(lm[468 * 3] - lm[473 * 3], lm[468 * 3 + 1] - lm[473 * 3 + 1]);

  const lum = new Float32Array(n);
  for (let i = 0; i < n; i++) lum[i] = (0.299 * rgba[i * 4] + 0.587 * rgba[i * 4 + 1] + 0.114 * rgba[i * 4 + 2]) / 255;
  const [fx, fy] = pt(lm, 10);
  const [cx, cy] = pt(lm, 152);
  const probes = [
    [fx - eyeDist * 0.5, fy + eyeDist * 0.05, eyeDist, eyeDist * 0.45],
    [cx - eyeDist * 1.2, cy + eyeDist * 1.6, eyeDist * 2.4, Math.min(h - cy - eyeDist * 1.6, eyeDist * 2.5)],
  ];
  const measures = probes.filter((p) => p[3] >= 16).map((p) => scanlinePeriod(lum, w, h, p));
  const best = measures.reduce((a, m) => (m.strength > (a?.strength ?? 0) ? m : a), null);
  const period = best && best.period && best.strength > 0.3 ? best.period : 0;
  if (period) {
    removeScanlines(rgba, w, h, period);
    for (let i = 0; i < n; i++) lum[i] = (0.299 * rgba[i * 4] + 0.587 * rgba[i * 4 + 1] + 0.114 * rgba[i * 4 + 2]) / 255;
  }

  const mouthShift = refineMouth(lum, w, h, lm, eyeDist);

  const { w: mw, h: mh } = masks[0];
  const small = new Float32Array(mw * mh);
  for (let i = 0; i < mw * mh; i++) {
    const v = masks[CLASS.hair].values[i] + masks[CLASS.bodySkin].values[i] + masks[CLASS.faceSkin].values[i]
      + masks[CLASS.clothes].values[i];
    const t = v <= 0.22 ? 0 : v >= 0.72 ? 1 : (v - 0.22) / 0.5;
    small[i] = t * t * (3 - 2 * t);
  }
  const coarse = mw === w && mh === h ? small : resize(small, mw, mh, w, h);
  const oval = FACE_OVAL.map((i) => pt(lm, i));
  const face = polygonMask(oval, w, h, Math.max(1, eyeDist * 0.03));
  for (let i = 0; i < n; i++) coarse[i] = Math.max(coarse[i], face[i]);

  const r = Math.max(4, Math.round(eyeDist * 0.1));
  let alpha = guidedFilter(lum, coarse, w, h, r, 4e-3, 2);
  const near = boxBlur(coarse, w, h, Math.max(3, r));
  for (let i = 0; i < n; i++) {
    let a = alpha[i];
    a = a < 0 ? 0 : a > 1 ? 1 : a;
    a = Math.min(a, near[i] * 2);
    if (near[i] > 0.985 && coarse[i] > 0.9) a = 1;
    a = (a - 0.12) / 0.76;
    alpha[i] = a < 0 ? 0 : a > 1 ? 1 : a * a * (3 - 2 * a) * 0.35 + a * 0.65;
  }
  for (let i = 0; i < n; i++) alpha[i] = Math.max(alpha[i], face[i]);
  const uncut = Float32Array.from(alpha);
  const cut = dissolveCuts(alpha, w, h, lm, eyeDist);
  const chinBottom = beardBottom(masks, w, h, lm, eyeDist);

  const hw = Math.max(1, w >> 1);
  const hh = Math.max(1, h >> 1);
  const hcol = new Float32Array(hw * hh * 3);
  const wBg = new Float32Array(hw * hh);
  const wFg = new Float32Array(hw * hh);
  for (let y = 0; y < hh; y++) {
    for (let x = 0; x < hw; x++) {
      const j = y * hw + x;
      let bg = 1;
      let fg = 1;
      for (let dy = 0; dy < 2; dy++) {
        for (let dx = 0; dx < 2; dx++) {
          const i = Math.min(h - 1, y * 2 + dy) * w + Math.min(w - 1, x * 2 + dx);
          for (let c = 0; c < 3; c++) hcol[j * 3 + c] += rgba[i * 4 + c] * 0.25;
          if (alpha[i] >= 0.03) bg = 0;
          if (alpha[i] <= 0.97) fg = 0;
        }
      }
      wBg[j] = bg;
      wFg[j] = fg;
    }
  }
  const B = pushPull(hcol, wBg, hw, hh, 3);
  const Fin = pushPull(hcol, wFg, hw, hh, 3);
  const fill = (arr, x, y, c) => {
    const fx = Math.min(hw - 1, Math.max(0, x / 2 - 0.25));
    const fy = Math.min(hh - 1, Math.max(0, y / 2 - 0.25));
    const x0 = Math.floor(fx);
    const y0 = Math.floor(fy);
    const x1 = Math.min(hw - 1, x0 + 1);
    const y1 = Math.min(hh - 1, y0 + 1);
    const tx = fx - x0;
    const ty = fy - y0;
    const a = arr[(y0 * hw + x0) * 3 + c] * (1 - tx) + arr[(y0 * hw + x1) * 3 + c] * tx;
    const b = arr[(y1 * hw + x0) * 3 + c] * (1 - tx) + arr[(y1 * hw + x1) * 3 + c] * tx;
    return a * (1 - ty) + b * ty;
  };
  const out = new Uint8Array(n * 4);
  for (let i = 0; i < n; i++) {
    const a = alpha[i];
    const o = i * 4;
    if (a >= 0.97) {
      out[o] = rgba[o]; out[o + 1] = rgba[o + 1]; out[o + 2] = rgba[o + 2];
    } else {
      const x = i % w;
      const y = (i - x) / w;
      const k = a < 0.25 ? 0 : a > 0.85 ? 1 : ((a - 0.25) / 0.6) ** 2 * (3 - 2 * ((a - 0.25) / 0.6));
      for (let c = 0; c < 3; c++) {
        const fin = fill(Fin, x, y, c);
        const est = a > 0.05 ? (rgba[o + c] - (1 - a) * fill(B, x, y, c)) / a : fin;
        const lo = Math.min(fin, rgba[o + c]) * 0.6;
        const f = Math.max(lo, Math.min(255, est));
        out[o + c] = Math.round(fin * (1 - k) + f * k);
      }
    }
    out[o + 3] = Math.round(a * 255);
  }

  const soft = boxBlur(uncut, w, h, Math.max(3, Math.round(eyeDist * 0.08)));
  const rim = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    let v = uncut[i] * Math.min(1, Math.max(0, (1 - soft[i]) * 2.4)) * cut.factor[i];
    if (v > 0) {
      const x = i % w;
      const y = (i - x) / w;
      const gx = soft[y * w + Math.min(w - 1, x + 1)] - soft[y * w + Math.max(0, x - 1)];
      const gy = soft[Math.min(h - 1, y + 1) * w + x] - soft[Math.max(0, y - 1) * w + x];
      if (-gy > Math.abs(gx)) v *= (Math.abs(gx) / -gy) ** 2;
    }
    rim[i] = Math.round(v * 255);
  }

  return {
    rgba: out, rim,
    stats: {
      scanPeriod: +period.toFixed(2), scanMeasures: measures, mouthShift, ...mouthColours(rgba, w, lm), eyeDist,
      matteBottom: cut.bottom, sideCuts: cut.sides, chinBottom,
    },
  };
}

function dissolveCuts(alpha, w, h, lm, ED) {
  const chinY = lm[CHIN_LM * 3 + 1];
  const solid = new Int32Array(h);
  for (let y = 0; y < h; y++) {
    let c = 0;
    for (let x = 0; x < w; x++) if (alpha[y * w + x] > 0.5) c++;
    solid[y] = c;
  }
  let widest = 0;
  for (let y = Math.max(0, Math.round(chinY)); y < h; y++) widest = Math.max(widest, solid[y]);
  let bottom = h - 1;
  while (bottom > chinY + ED && solid[bottom] < widest * 0.4) bottom--;
  const touch = [0, 1].map((s) => {
    for (let y = 0; y < bottom; y++) {
      for (let d = 0; d < 3; d++) if (alpha[y * w + (s === 0 ? d : w - 1 - d)] > 0.5) return y;
    }
    return -1;
  });
  const foot = ED * 0.6;
  const band = ED * 1.0;
  const factor = new Float32Array(w * h).fill(1);
  for (let y = 0; y < h; y++) {
    const fy = Math.min(1, Math.max(0, (bottom - y) / foot));
    const vy = touch.map((t) => (t < 0 ? 0 : smooth((y - (t - 0.8 * ED)) / (1.1 * ED))));
    const widen = touch.map((t) => 1 + 0.9 * Math.min(1, Math.max(0, (y - t) / (2 * ED))));
    for (let x = 0; x < w; x++) {
      let f = fy;
      for (let s = 0; s < 2; s++) {
        if (!vy[s]) continue;
        const toBorder = s === 0 ? x : w - 1 - x;
        const fs = Math.min(1, Math.max(0, (toBorder - 3) / (band * widen[s])));
        f = Math.min(f, 1 - vy[s] * (1 - fs));
      }
      if (f >= 1) continue;
      const i = y * w + x;
      const d = f > 0 ? Math.min(1, Math.max(0, f + (hash(x, y) - 0.5) * 0.16 * Math.min(f, 1 - f) * 4)) : 0;
      const k = d * d * (3 - 2 * d);
      factor[i] = k;
      alpha[i] *= k;
    }
  }
  return { factor, bottom, sides: touch.map((t) => t >= 0) };
}

function beardBottom(masks, w, h, lm, ED) {
  const { w: mw, h: mh } = masks[0];
  const hair = masks[CLASS.hair].values;
  const faceSkin = masks[CLASS.faceSkin].values;
  const conf = (x, y) => {
    const i = Math.min(mh - 1, Math.max(0, Math.round((y / h) * mh))) * mw + Math.min(mw - 1, Math.max(0, Math.round((x / w) * mw)));
    return hair[i] + faceSkin[i];
  };
  let ex = [lm[473 * 3] - lm[468 * 3], lm[473 * 3 + 1] - lm[468 * 3 + 1]];
  if (ex[0] < 0) ex = [-ex[0], -ex[1]];
  const norm = Math.hypot(ex[0], ex[1]) || 1;
  ex = [ex[0] / norm, ex[1] / norm];
  const ey = [-ex[1], ex[0]];
  const [cx, cy] = [lm[CHIN_LM * 3], lm[CHIN_LM * 3 + 1]];
  const step = Math.max(1, h / mh);
  let t = 0;
  while (t < ED * 1.2) {
    const next = t + step;
    let sum = 0;
    let count = 0;
    for (let u = -0.3; u <= 0.3001; u += 0.05) {
      sum += conf(cx + ex[0] * u * ED + ey[0] * next, cy + ex[1] * u * ED + ey[1] * next);
      count++;
    }
    if (sum / count < 0.5) break;
    t = next;
  }
  return Math.min(h - 1, cy + ey[1] * t);
}

const CHIN_LM = 152;
const smooth = (t) => {
  const c = t < 0 ? 0 : t > 1 ? 1 : t;
  return c * c * (3 - 2 * c);
};
const hash = (x, y) => {
  const s = Math.sin(x * 12.9898 + y * 78.233) * 43758.5453;
  return s - Math.floor(s);
};

function refineMouth(lum, w, h, lm, ED) {
  const P = (i) => [lm[i * 3], lm[i * 3 + 1]];
  const eyeA = P(468);
  const eyeB = P(473);
  let ex = [eyeB[0] - eyeA[0], eyeB[1] - eyeA[1]];
  if (ex[0] < 0) ex = [-ex[0], -ex[1]];
  const n = Math.hypot(ex[0], ex[1]) || 1;
  ex = [ex[0] / n, ex[1] / n];
  const ey = [-ex[1], ex[0]];
  const mid = LIPS_INNER_UPPER.map((i, k) => {
    const a = P(i);
    const b = P(LIPS_INNER_LOWER[k]);
    return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  });
  const seg = [];
  let total = 0;
  for (let k = 1; k < mid.length; k++) {
    const l = Math.hypot(mid[k][0] - mid[k - 1][0], mid[k][1] - mid[k - 1][1]);
    seg.push(l);
    total += l;
  }
  const samples = [];
  for (let j = 0; j <= 28; j++) {
    let d = total * (0.15 + (0.7 * j) / 28);
    let k = 0;
    while (k < seg.length - 1 && d > seg[k]) d -= seg[k++];
    const t = seg[k] ? d / seg[k] : 0;
    samples.push([mid[k][0] + (mid[k + 1][0] - mid[k][0]) * t, mid[k][1] + (mid[k + 1][1] - mid[k][1]) * t]);
  }
  const at = (x, y) => {
    const xi = Math.min(w - 2, Math.max(0, Math.floor(x)));
    const yi = Math.min(h - 2, Math.max(0, Math.floor(y)));
    const tx = x - xi;
    const ty = y - yi;
    const a = lum[yi * w + xi] * (1 - tx) + lum[yi * w + xi + 1] * tx;
    const b = lum[(yi + 1) * w + xi] * (1 - tx) + lum[(yi + 1) * w + xi + 1] * tx;
    return a * (1 - ty) + b * ty;
  };
  const line = (dy) => samples.reduce((s, [x, y]) => s + at(x + ey[0] * dy, y + ey[1] * dy), 0) / samples.length;
  const d = Math.max(3, ED * 0.035);
  const valley = (dy) => (line(dy - d) + line(dy + d)) / 2 - line(dy);
  let best = 0;
  let bestScore = -Infinity;
  for (let dy = -0.08 * ED; dy <= 0.28 * ED; dy += 0.5) {
    const score = valley(dy) * Math.exp(-((dy / (0.3 * ED)) ** 2));
    if (score > bestScore) {
      bestScore = score;
      best = dy;
    }
  }
  const here = Math.max(...[-1.5, -1, -0.5, 0, 0.5, 1, 1.5].map(valley));
  if (Math.abs(best) < 0.04 * ED || bestScore < Math.max(0.015, here * 1.5)) return 0;
  const centre = mid[5];
  const half = Math.hypot(mid[10][0] - mid[0][0], mid[10][1] - mid[0][1]) / 2;
  const outer = [...LIPS_OUTER_UPPER, ...LIPS_OUTER_LOWER].map((i) => {
    const q = P(i);
    return (q[0] - centre[0]) * ey[0] + (q[1] - centre[1]) * ey[1];
  });
  const top = Math.min(...outer) - 0.02 * ED;
  const bottom = Math.max(...outer) + 0.02 * ED;
  for (let i = 0; i < 468; i++) {
    const q = P(i);
    const v = (q[0] - centre[0]) * ey[0] + (q[1] - centre[1]) * ey[1];
    const u = Math.abs((q[0] - centre[0]) * ex[0] + (q[1] - centre[1]) * ex[1]) / half;
    let f = v < top ? 1 - (top - v) / (0.25 * ED) : v > bottom ? 1 - (v - bottom) / (0.35 * ED) : 1;
    f = Math.max(0, Math.min(1, f)) * Math.max(0, Math.min(1, 1 - (u - 1.2) / 0.6));
    if (f <= 0) continue;
    lm[i * 3] += ey[0] * best * f;
    lm[i * 3 + 1] += ey[1] * best * f;
  }
  return +best.toFixed(1);
}

function mouthColours(rgba, w, lm) {
  const avg = (indices, inset) => {
    const pts = indices.map((i) => pt(lm, i));
    const c = pts.reduce((s, p) => [s[0] + p[0] / pts.length, s[1] + p[1] / pts.length], [0, 0]);
    const acc = [0, 0, 0];
    let count = 0;
    for (const p of pts) {
      const x = Math.round(p[0] + (c[0] - p[0]) * inset);
      const y = Math.round(p[1] + (c[1] - p[1]) * inset);
      const o = (y * w + x) * 4;
      acc[0] += rgba[o]; acc[1] += rgba[o + 1]; acc[2] += rgba[o + 2];
      count++;
    }
    return acc.map((v) => v / count / 255);
  };
  const lip = avg([...LIPS_OUTER_UPPER, ...LIPS_OUTER_LOWER, ...LIPS_INNER_UPPER, ...LIPS_INNER_LOWER], 0.35);
  const skin = avg([50, 280, 101, 330, 151, 9, 108, 337], 0);
  const eyeWhite = avg([...EYES[0].lower, ...EYES[1].lower], 0.25);
  return { lipColor: lip, skinColor: skin, eyeColor: eyeWhite };
}
