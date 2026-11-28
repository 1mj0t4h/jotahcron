export const STAGE_MOVE_S = 0.6;
export const SCENE_SWAY_DEG = 6;
export const SCENE_SWAY_S = 14;

const ease = (t) => t * t * (3 - 2 * t);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export function sceneLayout(mode, aspect) {
  const a = Number(aspect) > 0 ? Number(aspect) : 16 / 9;
  if (mode === 'pyramid') return { scene: { cx: 0.5, cy: 0.37, size: 0.66 }, avatar: { x: 0.29, y: 0.58, s: 0.42 } };
  if (mode === 'fan') return { scene: { cx: 0.5, cy: 0.42, size: 0.54 }, avatar: { x: 0.31, y: 0.6, s: 0.38 } };
  if (a >= 0.9) {
    const s = 0.42;
    const size = Math.min(0.86, 1.36 * a * 0.5);
    const half = size / a / 2;
    const cx = clamp(0.65 - half, half + 0.01, 0.5);
    return { scene: { cx, cy: size / 2, size }, avatar: { x: 0.86 - s / 2, y: 1 - s, s } };
  }
  const size = Math.min(0.56, 0.9 * a);
  const s = 0.48;
  return { scene: { cx: 0.47, cy: 0.08 + size / 2, size }, avatar: { x: (1 - s) / 2, y: 1 - s, s } };
}

export function stagedPlace(place, p) {
  const e = ease(clamp(p, 0, 1));
  return { x: place.x * e, y: place.y * e, s: 1 + (place.s - 1) * e };
}

export function avatarWindow(place) {
  const s = Math.max(0.05, place.s);
  return { x: -place.x / s, y: -place.y / s, w: 1 / s, h: 1 / s };
}

export function sceneWindow({ cx, cy, size }) {
  const z = Math.max(0.05, size);
  return { x: 0.5 - cx / z, y: 0.5 - cy / z, w: 1 / z, h: 1 / z };
}

export function placeV(v, place) {
  return 1 - place.y - place.s * (1 - v);
}

export function sceneRect({ cx, cy, size }, aspect) {
  const hw = size / aspect / 2;
  return { left: cx - hw, right: cx + hw, top: cy - size / 2, bottom: cy + size / 2 };
}
