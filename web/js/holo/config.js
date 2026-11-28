export const DEFAULT_DISPLAY = Object.freeze({
  look: 'real',
  mode: 'single',
  avatar: 'auto',
  framing: 'bust',
  tint: 'natural',
  quality: 'medium',
  brightness: 1.0,
  shadows: 0.5,
  effects: { scanlines: 0.5, flicker: 0.3, glitch: 0.4, rim: 0.6, beam: true, particles: true, captions: true },
  calibration: {
    corners: [[0, 0], [1, 0], [1, 1], [0, 1]],
    mirror_x: false,
    mirror_y: false,
    rotate: 0,
    scale: 1.0,
    offset: [0, 0],
  },
});

export const LOOKS = ['real', 'holo'];
export const MODES = ['single', 'pepper', 'pyramid', 'fan'];
export const FRAMINGS = ['face', 'bust', 'half', 'full'];
export const QUALITIES = ['low', 'medium', 'high'];

export const TINTS = {
  natural: null,
  cyan: { low: [0.0, 0.42, 1.0], high: [0.55, 1.0, 1.0] },
  magenta: { low: [0.52, 0.16, 1.0], high: [1.0, 0.42, 0.86] },
  green: { low: [0.0, 0.62, 0.28], high: [0.62, 1.0, 0.62] },
  amber: { low: [1.0, 0.34, 0.0], high: [1.0, 0.84, 0.5] },
};

export const TINT_CSS = {
  natural: '#d8f2ff',
  cyan: '#6ff3ff',
  magenta: '#ff6ee0',
  green: '#7dff9a',
  amber: '#ffc46a',
};

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

export function cloneDisplay(display) {
  return JSON.parse(JSON.stringify(display));
}

function mergePoint(base, value, lo, hi) {
  if (!Array.isArray(value) || value.length !== 2 || !value.every(isNum)) return base;
  return [clamp(value[0], lo, hi), clamp(value[1], lo, hi)];
}

function mergeCalibration(base, patch) {
  const out = cloneDisplay(base);
  if (!patch || typeof patch !== 'object') return out;
  if (Array.isArray(patch.corners) && patch.corners.length === 4) {
    out.corners = patch.corners.map((p, i) => mergePoint(base.corners[i], p, -1, 2));
  }
  if (typeof patch.mirror_x === 'boolean') out.mirror_x = patch.mirror_x;
  if (typeof patch.mirror_y === 'boolean') out.mirror_y = patch.mirror_y;
  if (isNum(patch.rotate)) out.rotate = ((Math.round(patch.rotate / 90) * 90) % 360 + 360) % 360;
  if (isNum(patch.scale)) out.scale = clamp(patch.scale, 0.2, 3);
  if (patch.offset !== undefined) out.offset = mergePoint(base.offset, patch.offset, -1, 1);
  return out;
}

function mergeEffects(base, patch) {
  const out = { ...base };
  if (!patch || typeof patch !== 'object') return out;
  for (const key of ['scanlines', 'flicker', 'glitch', 'rim']) {
    if (isNum(patch[key])) out[key] = clamp(patch[key], 0, 1);
  }
  for (const key of ['beam', 'particles', 'captions']) {
    if (typeof patch[key] === 'boolean') out[key] = patch[key];
  }
  return out;
}

export function mergeDisplay(base, patch) {
  const out = cloneDisplay(base);
  if (!patch || typeof patch !== 'object') return out;
  if (LOOKS.includes(patch.look)) out.look = patch.look;
  if (MODES.includes(patch.mode)) out.mode = patch.mode;
  if (FRAMINGS.includes(patch.framing)) out.framing = patch.framing;
  if (QUALITIES.includes(patch.quality)) out.quality = patch.quality;
  if (patch.tint in TINTS) out.tint = patch.tint;
  if (typeof patch.avatar === 'string' && patch.avatar.trim()) out.avatar = patch.avatar.trim();
  if (isNum(patch.brightness)) out.brightness = clamp(patch.brightness, 0.2, 3);
  if (isNum(patch.shadows)) out.shadows = clamp(patch.shadows, 0, 1);
  out.effects = mergeEffects(out.effects, patch.effects);
  out.calibration = mergeCalibration(out.calibration, patch.calibration);
  return out;
}
