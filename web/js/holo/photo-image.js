const clampi = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);

export function boxBlur(src, w, h, r, out = new Float32Array(w * h), tmp = new Float32Array(w * h)) {
  if (r < 1) {
    out.set(src);
    return out;
  }
  const norm = 1 / (2 * r + 1);
  for (let y = 0; y < h; y++) {
    const row = y * w;
    let sum = 0;
    for (let x = -r; x <= r; x++) sum += src[row + clampi(x, 0, w - 1)];
    for (let x = 0; x < w; x++) {
      tmp[row + x] = sum * norm;
      sum += src[row + (x + r + 1 < w ? x + r + 1 : w - 1)] - src[row + (x - r > 0 ? x - r : 0)];
    }
  }
  for (let x = 0; x < w; x++) {
    let sum = 0;
    for (let y = -r; y <= r; y++) sum += tmp[clampi(y, 0, h - 1) * w + x];
    for (let y = 0; y < h; y++) {
      out[y * w + x] = sum * norm;
      sum += tmp[(y + r + 1 < h ? y + r + 1 : h - 1) * w + x] - tmp[(y - r > 0 ? y - r : 0) * w + x];
    }
  }
  return out;
}

export function resize(src, sw, sh, dw, dh) {
  const out = new Float32Array(dw * dh);
  const sx = sw / dw;
  const sy = sh / dh;
  for (let y = 0; y < dh; y++) {
    const fy = Math.min(sh - 1, Math.max(0, (y + 0.5) * sy - 0.5));
    const y0 = Math.floor(fy);
    const y1 = Math.min(sh - 1, y0 + 1);
    const ty = fy - y0;
    for (let x = 0; x < dw; x++) {
      const fx = Math.min(sw - 1, Math.max(0, (x + 0.5) * sx - 0.5));
      const x0 = Math.floor(fx);
      const x1 = Math.min(sw - 1, x0 + 1);
      const tx = fx - x0;
      const a = src[y0 * sw + x0] + (src[y0 * sw + x1] - src[y0 * sw + x0]) * tx;
      const b = src[y1 * sw + x0] + (src[y1 * sw + x1] - src[y1 * sw + x0]) * tx;
      out[y * dw + x] = a + (b - a) * ty;
    }
  }
  return out;
}

export function guidedFilter(guide, input, w, h, r, eps, sub = 2) {
  const lw = Math.max(1, Math.round(w / sub));
  const lh = Math.max(1, Math.round(h / sub));
  const I = resize(guide, w, h, lw, lh);
  const p = resize(input, w, h, lw, lh);
  const n = lw * lh;
  const lr = Math.max(1, Math.round(r / sub));
  const tmp = new Float32Array(n);
  const meanI = boxBlur(I, lw, lh, lr, undefined, tmp);
  const meanP = boxBlur(p, lw, lh, lr, undefined, tmp);
  const prod = new Float32Array(n);
  for (let i = 0; i < n; i++) prod[i] = I[i] * I[i];
  const corrI = boxBlur(prod, lw, lh, lr, undefined, tmp);
  for (let i = 0; i < n; i++) prod[i] = I[i] * p[i];
  const corrIP = boxBlur(prod, lw, lh, lr, undefined, tmp);
  const a = new Float32Array(n);
  const b = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const varI = corrI[i] - meanI[i] * meanI[i];
    const cov = corrIP[i] - meanI[i] * meanP[i];
    a[i] = cov / (varI + eps);
    b[i] = meanP[i] - a[i] * meanI[i];
  }
  const A = resize(boxBlur(a, lw, lh, lr, undefined, tmp), lw, lh, w, h);
  const B = resize(boxBlur(b, lw, lh, lr, undefined, tmp), lw, lh, w, h);
  const out = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) out[i] = A[i] * guide[i] + B[i];
  return out;
}

export function pushPull(values, weights, w, h, C) {
  const levels = [{ w, h, S: new Float32Array(w * h * C), W: new Float32Array(w * h) }];
  {
    const { S, W } = levels[0];
    for (let i = 0; i < w * h; i++) {
      const k = weights[i];
      W[i] = k;
      for (let c = 0; c < C; c++) S[i * C + c] = values[i * C + c] * k;
    }
  }
  while (levels[levels.length - 1].w > 1 || levels[levels.length - 1].h > 1) {
    const f = levels[levels.length - 1];
    const cw = Math.max(1, Math.ceil(f.w / 2));
    const ch = Math.max(1, Math.ceil(f.h / 2));
    const S = new Float32Array(cw * ch * C);
    const W = new Float32Array(cw * ch);
    for (let y = 0; y < f.h; y++) {
      for (let x = 0; x < f.w; x++) {
        const i = y * f.w + x;
        const j = (y >> 1) * cw + (x >> 1);
        W[j] += f.W[i];
        for (let c = 0; c < C; c++) S[j * C + c] += f.S[i * C + c];
      }
    }
    levels.push({ w: cw, h: ch, S, W });
  }
  let parent = null;
  for (let l = levels.length - 1; l >= 0; l--) {
    const { w: lw, h: lh, S, W } = levels[l];
    const filled = new Float32Array(lw * lh * C);
    for (let y = 0; y < lh; y++) {
      for (let x = 0; x < lw; x++) {
        const i = y * lw + x;
        const conf = Math.min(1, W[i]);
        let px = null;
        if (parent && conf < 1) px = sampleParent(parent, (x + 0.5) / 2 - 0.5, (y + 0.5) / 2 - 0.5, C);
        for (let c = 0; c < C; c++) {
          const own = W[i] > 1e-6 ? S[i * C + c] / W[i] : 0;
          filled[i * C + c] = px ? own * conf + px[c] * (1 - conf) : own;
        }
      }
    }
    parent = { w: lw, h: lh, data: filled };
  }
  return parent.data;
}

const parentScratch = new Float32Array(8);
function sampleParent(p, fx, fy, C) {
  const x = Math.min(p.w - 1, Math.max(0, fx));
  const y = Math.min(p.h - 1, Math.max(0, fy));
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const x1 = Math.min(p.w - 1, x0 + 1);
  const y1 = Math.min(p.h - 1, y0 + 1);
  const tx = x - x0;
  const ty = y - y0;
  const d = p.data;
  for (let c = 0; c < C; c++) {
    const a = d[(y0 * p.w + x0) * C + c] * (1 - tx) + d[(y0 * p.w + x1) * C + c] * tx;
    const b = d[(y1 * p.w + x0) * C + c] * (1 - tx) + d[(y1 * p.w + x1) * C + c] * tx;
    parentScratch[c] = a * (1 - ty) + b * ty;
  }
  return parentScratch;
}

export function scanlinePeriod(lum, w, h, [x0, y0, pw, ph]) {
  x0 = clampi(Math.round(x0), 0, w - 1);
  y0 = clampi(Math.round(y0), 0, h - 1);
  pw = clampi(Math.round(pw), 1, w - x0);
  ph = clampi(Math.round(ph), 8, h - y0);
  const rows = new Float32Array(ph);
  for (let y = 0; y < ph; y++) {
    let s = 0;
    for (let x = 0; x < pw; x++) s += lum[(y0 + y) * w + x0 + x];
    rows[y] = s / pw;
  }
  const hp = new Float32Array(ph);
  for (let y = 0; y < ph; y++) {
    let s = 0;
    let n = 0;
    for (let k = -4; k <= 4; k++) {
      const yy = y + k;
      if (yy >= 0 && yy < ph) { s += rows[yy]; n++; }
    }
    hp[y] = rows[y] - s / n;
  }
  let energy = 0;
  for (let y = 0; y < ph; y++) energy += hp[y] * hp[y];
  energy /= ph;
  if (energy < 1e-9) return { period: 0, strength: 0 };
  const ac = [];
  for (let lag = 0; lag <= 14; lag++) {
    let s = 0;
    for (let y = 0; y + lag < ph; y++) s += hp[y] * hp[y + lag];
    ac.push(s / (ph - lag) / energy);
  }
  let best = 0;
  for (let lag = 2; lag <= 12; lag++) {
    if (ac[lag] > ac[lag - 1] && ac[lag] >= ac[lag + 1] && (best === 0 || ac[lag] > ac[best])) best = lag;
  }
  if (!best) return { period: 0, strength: 0 };
  const [a, b, c] = [ac[best - 1], ac[best], ac[best + 1]];
  const shift = a - 2 * b + c !== 0 ? (0.5 * (a - c)) / (a - 2 * b + c) : 0;
  return { period: best + Math.max(-0.5, Math.min(0.5, shift)), strength: b };
}

export function removeScanlines(rgba, w, h, period) {
  const src = new Uint8ClampedArray(rgba);
  const half = period / 2;
  const i0 = Math.floor(half);
  const t = half - i0;
  for (let y = 0; y < h; y++) {
    const yUp0 = clampi(y - i0, 0, h - 1);
    const yUp1 = clampi(y - i0 - 1, 0, h - 1);
    const yDn0 = clampi(y + i0, 0, h - 1);
    const yDn1 = clampi(y + i0 + 1, 0, h - 1);
    for (let x = 0; x < w; x++) {
      const o = (y * w + x) * 4;
      for (let c = 0; c < 3; c++) {
        const up = src[(yUp0 * w + x) * 4 + c] * (1 - t) + src[(yUp1 * w + x) * 4 + c] * t;
        const dn = src[(yDn0 * w + x) * 4 + c] * (1 - t) + src[(yDn1 * w + x) * 4 + c] * t;
        rgba[o + c] = 0.5 * src[o + c] + 0.25 * (up + dn);
      }
    }
  }
}

export function polygonMask(points, w, h, blur = 0) {
  const canvas = new OffscreenCanvas(w, h);
  const g = canvas.getContext('2d', { willReadFrequently: true });
  if (blur > 0) g.filter = `blur(${blur}px)`;
  g.fillStyle = '#fff';
  g.beginPath();
  points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
  g.closePath();
  g.fill();
  const data = g.getImageData(0, 0, w, h).data;
  const out = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) out[i] = data[i * 4] / 255;
  return out;
}

export function insideDistance(mask, w, h, borderOutside = false) {
  const edge = borderOutside ? 1 : Infinity;
  const INF = 1e9;
  const d = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) d[i] = mask[i] > 0.5 ? INF : 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (d[i] === 0) continue;
      let v = d[i];
      if (x > 0) v = Math.min(v, d[i - 1] + 1);
      else v = Math.min(v, edge);
      if (y > 0) {
        v = Math.min(v, d[i - w] + 1);
        if (x > 0) v = Math.min(v, d[i - w - 1] + 1.4142);
        if (x < w - 1) v = Math.min(v, d[i - w + 1] + 1.4142);
      } else v = Math.min(v, edge);
      d[i] = v;
    }
  }
  for (let y = h - 1; y >= 0; y--) {
    for (let x = w - 1; x >= 0; x--) {
      const i = y * w + x;
      if (d[i] === 0) continue;
      let v = d[i];
      if (x < w - 1) v = Math.min(v, d[i + 1] + 1);
      else v = Math.min(v, edge);
      if (y < h - 1) {
        v = Math.min(v, d[i + w] + 1);
        if (x < w - 1) v = Math.min(v, d[i + w + 1] + 1.4142);
        if (x > 0) v = Math.min(v, d[i + w - 1] + 1.4142);
      } else v = Math.min(v, edge);
      d[i] = v;
    }
  }
  return d;
}
