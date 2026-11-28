export function squareToQuad(q) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = q;
  const sx = x0 - x1 + x2 - x3;
  const sy = y0 - y1 + y2 - y3;
  let g = 0;
  let h = 0;
  if (Math.abs(sx) > 1e-12 || Math.abs(sy) > 1e-12) {
    const dx1 = x1 - x2, dx2 = x3 - x2, dy1 = y1 - y2, dy2 = y3 - y2;
    const det = dx1 * dy2 - dx2 * dy1;
    if (Math.abs(det) < 1e-12) return null;
    g = (sx * dy2 - dx2 * sy) / det;
    h = (dx1 * sy - sx * dy1) / det;
  }
  return [
    x1 - x0 + g * x1, x3 - x0 + h * x3, x0,
    y1 - y0 + g * y1, y3 - y0 + h * y3, y0,
    g, h, 1,
  ];
}

export function multiply3(a, b) {
  const out = new Array(9);
  for (let r = 0; r < 3; r++) {
    for (let c = 0; c < 3; c++) {
      out[r * 3 + c] = a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c];
    }
  }
  return out;
}

export function apply3(m, x, y) {
  const w = m[6] * x + m[7] * y + m[8];
  return [(m[0] * x + m[1] * y + m[2]) / w, (m[3] * x + m[4] * y + m[5]) / w];
}

export function stageSize(windowW, windowH, calibration) {
  return calibration.rotate % 180 === 0 ? [windowW, windowH] : [windowH, windowW];
}

export function stageTransform(windowW, windowH, calibration) {
  const [sw, sh] = stageSize(windowW, windowH, calibration);
  const rad = (calibration.rotate * Math.PI) / 180;
  const cos = Math.round(Math.cos(rad));
  const sin = Math.round(Math.sin(rad));
  const mx = calibration.mirror_x ? -1 : 1;
  const my = calibration.mirror_y ? -1 : 1;
  const k = calibration.scale;
  const [ox, oy] = calibration.offset;
  const toUnit = [
    (k * mx * cos) / windowW, (-k * mx * sin) / windowW, 0,
    (k * my * sin) / windowH, (k * my * cos) / windowH, 0,
    0, 0, 1,
  ];
  const cx = -sw / 2, cy = -sh / 2;
  toUnit[2] = toUnit[0] * cx + toUnit[1] * cy + 0.5 + ox;
  toUnit[5] = toUnit[3] * cx + toUnit[4] * cy + 0.5 + oy;
  const pin = squareToQuad(calibration.corners.map(([x, y]) => [x * windowW, y * windowH]));
  return pin && multiply3(pin, toUnit);
}

export function toCssMatrix3d(m) {
  const v = [m[0], m[3], 0, m[6], m[1], m[4], 0, m[7], 0, 0, 1, 0, m[2], m[5], 0, m[8]];
  return `matrix3d(${v.map((x) => +x.toFixed(10)).join(',')})`;
}
