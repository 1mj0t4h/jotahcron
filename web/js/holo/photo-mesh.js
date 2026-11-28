import Delaunator from '../../vendor/delaunator.js';
import Constrainautor from '../../vendor/constrainautor.js';
import { FACE_POINTS, FACE_OVAL, LIPS_INNER_UPPER, LIPS_INNER_LOWER, EYES, IRISES, CHIN } from './photo-landmarks.js';
import { boxBlur, insideDistance, resize } from './photo-image.js';

export const KIND = { landmark: 0, eye: 1, grid: 2 };
const FOLLOW_K = 4;

const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];
const add = (a, b) => [a[0] + b[0], a[1] + b[1]];
const mul = (a, k) => [a[0] * k, a[1] * k];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1];
const len = (a) => Math.hypot(a[0], a[1]);
const lerp2 = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
const smoothstep = (e0, e1, x) => {
  const t = clamp01((x - e0) / (e1 - e0));
  return t * t * (3 - 2 * t);
};
const centroid = (pts) => mul(pts.reduce(add, [0, 0]), 1 / pts.length);

export function pointInPolygon(p, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i];
    const [xj, yj] = poly[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

function distanceToPolygon(p, poly) {
  let best = Infinity;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const a = poly[j];
    const ab = sub(poly[i], a);
    const t = clamp01(dot(sub(p, a), ab) / Math.max(1e-9, dot(ab, ab)));
    best = Math.min(best, len(sub(p, add(a, mul(ab, t)))));
  }
  return best;
}

function interp(contour, u) {
  if (u <= contour[0][0]) return contour[0][1];
  for (let i = 1; i < contour.length; i++) {
    if (u <= contour[i][0]) {
      const [u0, v0] = contour[i - 1];
      const [u1, v1] = contour[i];
      return v0 + ((v1 - v0) * (u - u0)) / Math.max(1e-9, u1 - u0);
    }
  }
  return contour[contour.length - 1][1];
}

export function buildPhotoMesh(analysis) {
  const { width: W, height: H, landmarks: L, rgba } = analysis;
  const P = (i) => [L[i * 3], L[i * 3 + 1]];
  const depthOf = (i) => -L[i * 3 + 2];

  const eyeCentres = EYES.map((e) => centroid([...e.upper, ...e.lower].map(P)));
  const irisOrder = IRISES.map((group) => {
    const c = P(group[0]);
    return len(sub(c, eyeCentres[0])) < len(sub(c, eyeCentres[1])) ? 0 : 1;
  });
  const irisOf = (eye) => IRISES[irisOrder[0] === eye ? 0 : 1];
  const irisCentre = (eye) => P(irisOf(eye)[0]);
  const ED = len(sub(irisCentre(0), irisCentre(1))) || len(sub(eyeCentres[0], eyeCentres[1]));
  let ex = sub(eyeCentres[1], eyeCentres[0]);
  if (ex[0] < 0) ex = mul(ex, -1);
  ex = mul(ex, 1 / len(ex));
  const ey = [-ex[1], ex[0]];
  const eyeMid = lerp2(eyeCentres[0], eyeCentres[1], 0.5);
  const toFace = (p) => [dot(sub(p, eyeMid), ex) / ED, dot(sub(p, eyeMid), ey) / ED];
  const frame = { origin: eyeMid, ex, ey, ED };

  const n = W * H;
  const alpha = new Float32Array(n);
  for (let i = 0; i < n; i++) alpha[i] = rgba[i * 4 + 3] / 255;
  const q = 4;
  const qw = Math.ceil(W / q);
  const qh = Math.ceil(H / q);
  const aq = resize(alpha, W, H, qw, qh);
  const fine = Math.max(6, Math.round(ED * 0.1));
  const coarse = fine * 2;
  const near = boxBlur(aq, qw, qh, Math.ceil((coarse * 1.5) / q));
  const sampleQ = (arr, x, y) => arr[Math.min(qh - 1, Math.max(0, Math.round(y / q))) * qw + Math.min(qw - 1, Math.max(0, Math.round(x / q)))];
  const dist = insideDistance(aq, qw, qh, false);
  const inflate = (x, y) => {
    const d = Math.min(sampleQ(dist, x, y) * q, ED * 3);
    return ED * 0.55 * (1 - Math.exp(-d / (ED * 0.6)));
  };

  const verts = [];
  const landmarkVertex = new Int32Array(FACE_POINTS + 10).fill(-1);
  for (let i = 0; i < FACE_POINTS; i++) {
    landmarkVertex[i] = verts.length;
    verts.push({ p: P(i), depth: depthOf(i), kind: KIND.landmark, lm: i });
  }

  const eyes = EYES.map((eye, e) => {
    const contour = [...eye.upper, ...eye.lower.slice(1, -1).reverse()].map(P);
    const iris = irisOf(e).map(P);
    const c = iris[0];
    const radius = iris.slice(1).reduce((s, p) => s + len(sub(p, c)), 0) / 4 || ED * 0.09;
    const depth = depthOf(irisOf(e)[0]);
    const interior = [];
    const margin = Math.max(1.5, radius * 0.18);
    const place = (p, gaze) => {
      let pt = p;
      for (let k = 0; k < 10 && (!pointInPolygon(pt, contour) || distanceToPolygon(pt, contour) < margin); k++) pt = lerp2(pt, c, 0.25);
      if (!pointInPolygon(pt, contour) || distanceToPolygon(pt, contour) < margin * 0.6) return;
      if (interior.some((k) => len(sub(verts[k].p, pt)) < margin * 1.4)) return;
      interior.push(verts.length);
      verts.push({ p: pt, depth: depth, kind: KIND.eye, gaze, eye: e });
    };
    if (pointInPolygon(c, contour)) place(c, 1);
    for (let k = 0; k < 8; k++) {
      const a = (k / 8) * Math.PI * 2;
      place(add(c, [Math.cos(a) * radius * 1.02, Math.sin(a) * radius * 1.02]), 1);
    }
    for (let k = 0; k < 6; k++) {
      const a = (k / 6) * Math.PI * 2 + Math.PI / 6;
      place(add(c, [Math.cos(a) * radius * 1.75, Math.sin(a) * radius * 1.75]), 0.25);
    }
    const outer = P(eye.upper[0]);
    const inner = P(eye.upper[eye.upper.length - 1]);
    const mid = lerp2(P(eye.upper[4]), P(eye.lower[4]), 0.5);
    place(lerp2(mid, outer, 0.78), 0.05);
    place(lerp2(mid, inner, 0.78), 0.05);
    return {
      upper: eye.upper.map((i) => landmarkVertex[i]), lower: eye.lower.map((i) => landmarkVertex[i]),
      upperLm: eye.upper, lowerLm: eye.lower, interior, contour, centre: c, radius,
    };
  });

  const oval = FACE_OVAL.map(P);
  const grid = [];
  const taken = new Set();
  const tryPoint = (x, y, spacing) => {
    const key = `${Math.round(x)},${Math.round(y)}`;
    if (taken.has(key)) return;
    if (sampleQ(near, x, y) < 0.004) return;
    const p = [x, y];
    const inside = pointInPolygon(p, oval);
    const d = distanceToPolygon(p, oval);
    if (inside || d < spacing * 0.45) return;
    taken.add(key);
    grid.push(p);
  };
  for (let y = 0; y <= H; y += coarse) for (let x = 0; x <= W; x += coarse) tryPoint(Math.min(x, W), Math.min(y, H), coarse);
  for (const x of [W]) for (let y = 0; y <= H; y += coarse) tryPoint(x, y, coarse);
  for (let x = 0; x <= W; x += coarse) tryPoint(x, H, coarse);
  const band = ED * 1.25;
  const bx0 = Math.max(0, Math.floor((Math.min(...oval.map((p) => p[0])) - band) / fine) * fine);
  const bx1 = Math.min(W, Math.max(...oval.map((p) => p[0])) + band);
  const by0 = Math.max(0, Math.floor((Math.min(...oval.map((p) => p[1])) - band) / fine) * fine);
  const by1 = Math.min(H, Math.max(...oval.map((p) => p[1])) + band);
  for (let y = by0; y <= by1; y += fine) {
    for (let x = bx0; x <= bx1; x += fine) {
      if (x % coarse === 0 && y % coarse === 0) continue;
      if (distanceToPolygon([x, y], oval) > band) continue;
      tryPoint(x, y, fine);
    }
  }
  for (const p of grid) verts.push({ p, depth: 0, kind: KIND.grid });

  const count = verts.length;

  const mouthL = P(78);
  const mouthR = P(308);
  const mouthMid = lerp2(mouthL, mouthR, 0.5);
  let mx = sub(mouthR, mouthL);
  const halfW = len(mx) / 2;
  mx = mul(mx, 1 / len(mx));
  const my = [-mx[1], mx[0]];
  const toMouth = (p) => [dot(sub(p, mouthMid), mx) / halfW, dot(sub(p, mouthMid), my)];
  const innerUpper = LIPS_INNER_UPPER.map((i) => toMouth(P(i))).sort((a, b) => a[0] - b[0]);
  const innerLower = LIPS_INNER_LOWER.map((i) => toMouth(P(i))).sort((a, b) => a[0] - b[0]);
  const lineV = (u) => (interp(innerUpper, u) + interp(innerLower, u)) / 2;
  const upperThick = Math.max(2, len(sub(P(0), P(13))));
  const lowerThick = Math.max(2, len(sub(P(17), P(14))));
  const upperSet = new Set(LIPS_INNER_UPPER.slice(1, -1));
  const lowerSet = new Set(LIPS_INNER_LOWER.slice(1, -1));
  const innerSet = new Set([...LIPS_INNER_UPPER, ...LIPS_INNER_LOWER]);

  const G = Math.max(upperThick, lowerThick) * 0.9;
  const virtual = verts.map((v) => v.p.slice());
  const shapeU = (u) => Math.pow(Math.max(0, 1 - u * u), 0.45);
  for (let k = 0; k < count; k++) {
    const v = verts[k];
    const [u, w] = toMouth(v.p);
    if (Math.abs(u) >= 1) continue;
    const below = v.lm !== undefined && lowerSet.has(v.lm) ? true
      : v.lm !== undefined && upperSet.has(v.lm) ? false : w > lineV(u);
    if (v.lm === 78 || v.lm === 308) continue;
    const fall = below
      ? Math.exp(-Math.max(0, w - lineV(u) - lowerThick * 1.2) / (lowerThick * 2.5))
      : Math.exp(-Math.max(0, lineV(u) - w - upperThick * 1.2) / (upperThick * 2.5));
    const amount = (below ? G : -G * 0.4) * shapeU(u) * fall;
    virtual[k] = add(v.p, mul(my, amount));
  }
  eyes.forEach((eye, e) => {
    const span = sub(P(EYES[e].upper[EYES[e].upper.length - 1]), P(EYES[e].upper[0]));
    const eyeHalf = len(span) / 2;
    const eyeMidP = lerp2(P(EYES[e].upper[0]), P(EYES[e].upper[EYES[e].upper.length - 1]), 0.5);
    const opening = len(sub(P(EYES[e].upper[4]), P(EYES[e].lower[4])));
    const Ge = Math.max(1.5, opening * 0.35);
    const upSet = new Set(EYES[e].upper.slice(1, -1));
    const loSet = new Set(EYES[e].lower.slice(1, -1));
    for (let k = 0; k < count; k++) {
      const v = verts[k];
      if (v.kind === KIND.eye) continue;
      const d = sub(v.p, eyeMidP);
      const u = dot(d, ex) / eyeHalf;
      if (Math.abs(u) >= 1.05) continue;
      const vv = dot(d, ey);
      const isUp = v.lm !== undefined && upSet.has(v.lm);
      const isLo = v.lm !== undefined && loSet.has(v.lm);
      const above = isUp || (!isLo && vv < 0);
      const fall = isUp || isLo ? 1 : Math.exp(-Math.max(0, Math.abs(vv) - opening * 0.5) / (opening * 1.2));
      const amount = (above ? -Ge : Ge * 0.6) * shapeU(u) * fall;
      virtual[k] = add(virtual[k], mul(ey, amount));
    }
  });

  const coords = new Float64Array(count * 2);
  for (let k = 0; k < count; k++) {
    coords[k * 2] = virtual[k][0];
    coords[k * 2 + 1] = virtual[k][1];
  }
  const del = new Delaunator(coords);
  const contourEdges = [];
  const chain = (ids) => ids.slice(1).forEach((id, i) => contourEdges.push([landmarkVertex[ids[i]], landmarkVertex[id]]));
  [LIPS_INNER_UPPER, LIPS_INNER_LOWER, ...EYES.flatMap((e) => [e.upper, e.lower])].forEach(chain);
  let constrainError = null;
  try {
    new Constrainautor(del).constrainAll(contourEdges);
  } catch (error) {
    constrainError = String(error?.message ?? error);
  }
  const tri = del.triangles;
  const lens =[...LIPS_INNER_UPPER, ...LIPS_INNER_LOWER.slice(1, -1).reverse()].map((i) => virtual[landmarkVertex[i]]);
  const skin = [];
  const cavity = [];
  const eyeTris = [];
  const eyeSets = eyes.map((eye, e) => ({
    members: new Set([...eye.interior, ...EYES[e].upper.map((i) => landmarkVertex[i]), ...EYES[e].lower.map((i) => landmarkVertex[i])]),
    polygon: [...EYES[e].upper, ...EYES[e].lower.slice(1, -1).reverse()].map((i) => virtual[landmarkVertex[i]]),
  }));
  let crossing = 0;
  const maxEdge = coarse * 2.2;
  for (let t = 0; t < tri.length; t += 3) {
    const a = tri[t], b = tri[t + 1], c = tri[t + 2];
    const pa = verts[a].p, pb = verts[b].p, pc = verts[c].p;
    if (Math.max(len(sub(pa, pb)), len(sub(pb, pc)), len(sub(pc, pa))) > maxEdge) continue;
    if (sampleQ(near, ...centroid([pa, pb, pc])) < 0.004) continue;
    const cen = centroid([virtual[a], virtual[b], virtual[c]]);
    const inLens = pointInPolygon(cen, lens);
    const allInner = [a, b, c].every((k) => verts[k].lm !== undefined && innerSet.has(verts[k].lm));
    if (inLens && allInner) cavity.push(a, b, c);
    else if (eyeSets.some((set) => [a, b, c].every((k) => set.members.has(k)) && pointInPolygon(cen, set.polygon))) {
      eyeTris.push(a, b, c);
    } else {
      if (inLens) crossing++;
      skin.push(a, b, c);
    }
  }

  const rest = new Float32Array(count * 3);
  const uv = new Float32Array(count * 2);
  const kind = new Uint8Array(count);
  const head = new Float32Array(count);
  const body = new Float32Array(count);
  const mouthAttr = new Float32Array(count * 2);
  const gazeMask = new Float32Array(count);
  const chinY = toFace(P(CHIN))[1];
  const neckBase = chinY + 0.95;
  const ovalDepth = FACE_OVAL.map((i) => depthOf(i));
  const follow = { index: new Int32Array(count * FOLLOW_K).fill(-1), weight: new Float32Array(count * FOLLOW_K) };
  const ovalVerts = FACE_OVAL.map((i) => landmarkVertex[i]);
  const sigma = ED * 0.35;

  for (let k = 0; k < count; k++) {
    const v = verts[k];
    const [x, y] = v.p;
    const f = toFace(v.p);
    kind[k] = v.kind;
    uv[k * 2] = x / W;
    uv[k * 2 + 1] = y / H;
    let depth = v.depth;
    if (v.kind === KIND.grid) {
      const ws = oval.map((p) => Math.exp(-((len(sub(p, v.p)) / sigma) ** 2)));
      const sw = ws.reduce((s, w) => s + w, 0);
      const fromOval = sw > 1e-6 ? ws.reduce((s, w, i) => s + w * ovalDepth[i], 0) / sw : 0;
      const t = clamp01(sw);
      depth = fromOval * t + inflate(x, y) * (1 - t);
      const order = ws.map((w, i) => [w, i]).sort((a, b) => b[0] - a[0]).slice(0, FOLLOW_K);
      const norm = Math.max(1, order.reduce((s, [w]) => s + w, 0));
      order.forEach(([w, i], j) => {
        follow.index[k * FOLLOW_K + j] = ovalVerts[i];
        follow.weight[k * FOLLOW_K + j] = w / norm;
      });
    }
    rest[k * 3] = x;
    rest[k * 3 + 1] = y;
    rest[k * 3 + 2] = depth;
    head[k] = v.kind === KIND.grid ? 1 - smoothstep(chinY + 0.05, neckBase, f[1]) : 1;
    body[k] = v.kind === KIND.grid ? smoothstep(chinY + 0.3, neckBase + 0.6, f[1]) : 0;
    if (v.kind === KIND.eye) gazeMask[k] = v.gaze;
    if (v.lm !== undefined && innerSet.has(v.lm)) {
      mouthAttr[k * 2] = toMouth(v.p)[0];
      mouthAttr[k * 2 + 1] = LIPS_INNER_LOWER.includes(v.lm) && v.lm !== 78 && v.lm !== 308 ? 1 : 0;
    }
  }

  let top = H;
  for (let y = 0; y < qh && top === H; y++) for (let x = 0; x < qw; x++) if (aq[y * qw + x] > 0.5) { top = y * q; break; }
  const shoulderY = Math.min(H - 1, P(CHIN)[1] + ED * 1.1);
  let left = W;
  let right = 0;
  const row = Math.round(shoulderY / q);
  for (let x = 0; x < qw; x++) if (aq[row * qw + x] > 0.5) { left = Math.min(left, x * q); right = Math.max(right, x * q); }
  const st = analysis.stats ?? {};
  const bottom = Number.isFinite(st.matteBottom) ? Math.min(H, st.matteBottom + 1) : H;
  const chinLow = Math.max(P(CHIN)[1], Number.isFinite(st.chinBottom) ? st.chinBottom : 0);
  const anchors = { top, eye: eyeMid[1], chin: P(CHIN)[1], chinLow, bottom, shoulderHalf: right > left ? (right - left) / 2 : ED * 1.6, centreX: eyeMid[0] };

  return {
    width: W, height: H, count, rest, uv, kind, landmarkVertex, head, body, mouthAttr, gazeMask, follow,
    skinIndex: Uint32Array.from(skin), cavityIndex: Uint32Array.from(cavity), eyeIndex: Uint32Array.from(eyeTris), virtual,
    frame, eyes, anchors,
    mouth: { mid: mouthMid, mx, my, halfW, upperThick, lowerThick, lineV, toMouth },
    lm: { P, depthOf, toFace, irisCentre },
    diagnostics: { vertices: count, triangles: skin.length / 3, cavity: cavity.length / 3, eye: eyeTris.length / 3, crossing, constrainError, fine,
      coarse, grid: grid.length },
  };
}

