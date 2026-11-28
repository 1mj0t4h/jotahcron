export const FOV_DEG = 24;
const TAN = Math.tan((FOV_DEG * Math.PI) / 360);

export function computeFrame(anchors, framing, aspect, margin = 1) {
  const head = anchors.top - anchors.neck;
  const spec = anchors.whole ?? {
    face: { top: anchors.top + 0.015, bottom: anchors.neck - 0.03, half: head * 0.62, ring: head * 0.6 },
    bust: { top: anchors.top + 0.03, bottom: anchors.neck - head * 1.3, half: anchors.shoulder * 1.3, ring: anchors.shoulder * 1.55 },
    half: { top: anchors.top + 0.04, bottom: anchors.hips - 0.1, half: anchors.shoulder * 1.6, ring: anchors.shoulder * 1.7 },
    full: { top: anchors.top + 0.05, bottom: anchors.feet - 0.04, half: anchors.shoulder * 1.7, ring: anchors.shoulder * 1.6 },
  }[framing];
  const height = spec.top - spec.bottom;
  const distance = Math.max(height / 2 / TAN, spec.half / (TAN * aspect)) * margin;
  const visible = 2 * distance * TAN;
  const extra = visible - 2 * (distance / margin) * TAN;
  const viewBottom = anchors.whole ? (spec.top + spec.bottom - visible) / 2 : spec.top + extra / 2 - visible;
  const centre = viewBottom + visible / 2;
  const toV = (y) => (y - viewBottom) / visible;
  const cut = framing !== 'full' && !anchors.whole;
  const ringY = anchors.whole?.ringY ?? (cut ? spec.bottom + height * 0.09 : anchors.feet);
  return {
    camera: { y: centre, z: anchors.depth + distance },
    top: anchors.whole ? viewBottom + visible : spec.top,
    bottom: viewBottom,
    ringY,
    ringRadius: spec.ring,
    fade: cut ? [toV(spec.bottom + height * 0.03), toV(spec.bottom + height * 0.24)] : [-1, -0.9],
    head: { x: 0, y: anchors.eye, z: anchors.depth },
  };
}

export function focalPixels(heightPx) {
  return heightPx / 2 / TAN;
}
