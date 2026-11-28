import { LIPS_INNER_UPPER, LIPS_INNER_LOWER, EYES, BROWS, CHIN } from './photo-landmarks.js';
import { KIND } from './photo-mesh.js';

const DEG = Math.PI / 180;
export const HEAD_LIMITS = { yaw: 6 * DEG, pitch: 4 * DEG, roll: 3 * DEG };

const JAW_MAX = 0.17;
const EYE_RADIUS = 0.19;
const GAZE_GAIN = 0.75;
const LID_MEET = 0.25;
const BREATH = 0.018;

const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
const clamp01 = (v) => clamp(v, 0, 1);
const smoothstep = (e0, e1, x) => {
  const t = clamp01((x - e0) / (e1 - e0));
  return t * t * (3 - 2 * t);
};
const gauss = (d, sigma) => Math.exp(-((d / sigma) ** 2));

const VISEME_SHAPES = {
  aa: { jaw: 1.0, spread: -0.02, raise: 0.25, round: 0 },
  oh: { jaw: 0.62, spread: -0.06, raise: 0.12, round: 0.55 },
  ou: { jaw: 0.34, spread: -0.1, raise: 0.08, round: 1 },
  ih: { jaw: 0.35, spread: 0.08, raise: 0.35, round: 0 },
  ee: { jaw: 0.28, spread: 0.13, raise: 0.5, round: 0 },
};
const ROUND = 0.12;
const JAW_NARROW = 0.035;

export class PhotoRig {
  constructor(mesh) {
    this.mesh = mesh;
    const { count, rest, frame, landmarkVertex, kind } = mesh;
    const { ED, ex, ey, origin } = frame;
    this.ED = ED;
    this.ex = ex;
    this.ey = ey;
    const fx = new Float32Array(count);
    const fy = new Float32Array(count);
    for (let k = 0; k < count; k++) {
      const dx = rest[k * 3] - origin[0];
      const dy = rest[k * 3 + 1] - origin[1];
      fx[k] = (dx * ex[0] + dy * ex[1]) / ED;
      fy[k] = (dx * ey[0] + dy * ey[1]) / ED;
    }
    this.fx = fx;
    this.fy = fy;
    const isFace = (k) => kind[k] === KIND.landmark;
    const lmPos = (i) => [fx[landmarkVertex[i]], fy[landmarkVertex[i]]];
    const faceVerts = [];
    for (let k = 0; k < count; k++) if (isFace(k)) faceVerts.push(k);
    this.faceVerts = Int32Array.from(faceVerts);
    const field = (fn) => {
      const w = new Float32Array(count);
      for (const k of faceVerts) w[k] = fn(fx[k], fy[k], k);
      return w;
    };

    const mL = lmPos(78);
    const mR = lmPos(308);
    const mc = [(mL[0] + mR[0]) / 2, (mL[1] + mR[1]) / 2];
    const half = Math.max(0.05, (mR[0] - mL[0]) / 2);
    const contour = (ids) => ids.map(lmPos).sort((a, b) => a[0] - b[0]);
    const iu = contour(LIPS_INNER_UPPER);
    const il = contour(LIPS_INNER_LOWER);
    const at = (c, x) => {
      if (x <= c[0][0]) return c[0][1];
      for (let i = 1; i < c.length; i++) if (x <= c[i][0]) return c[i - 1][1] + ((c[i][1] - c[i - 1][1]) * (x - c[i - 1][0])) / Math.max(1e-6, c[i][0] - c[i - 1][0]);
      return c[c.length - 1][1];
    };
    const line = (x) => (at(iu, clamp(x, mL[0], mR[0])) + at(il, clamp(x, mL[0], mR[0]))) / 2;
    const upperThick = Math.max(0.03, lmPos(13)[1] - lmPos(0)[1]);
    const lowerThick = Math.max(0.03, lmPos(17)[1] - lmPos(14)[1]);
    const upperSet = new Set(LIPS_INNER_UPPER.slice(1, -1));
    const lowerSet = new Set(LIPS_INNER_LOWER.slice(1, -1));
    const cornerSet = new Set([78, 308, 61, 291, 62, 292]);
    const lmOf = new Int32Array(count).fill(-1);
    for (let i = 0; i < landmarkVertex.length; i++) if (landmarkVertex[i] >= 0) lmOf[landmarkVertex[i]] = i;
    this.lmOf = lmOf;
    const below = (k) => {
      const i = lmOf[k];
      if (lowerSet.has(i)) return true;
      if (upperSet.has(i)) return false;
      return fy[k] > line(fx[k]);
    };
    const depth = (k) => rest[k * 3 + 2] / ED;
    const dChin = depth(landmarkVertex[CHIN]);
    const dHinge = (depth(landmarkVertex[132]) + depth(landmarkVertex[361]) + depth(landmarkVertex[234]) + depth(landmarkVertex[454])) / 4;
    this.jaw = field((x, y, k) => {
      if (!below(k)) return 0;
      const u = (x - mc[0]) / half;
      const v = y - line(x);
      let hinge = clamp01((depth(k) - dHinge) / Math.max(1e-3, dChin - dHinge)) ** 0.8;
      if (Math.abs(u) < 1.1 && v < lowerThick * 2) hinge = Math.max(hinge, 0.92);
      const central = Math.abs(u) < 1 ? (1 - u * u) ** 1.2 : 0;
      const vertical = smoothstep(0, 0.45, v);
      let m = Math.max(central, vertical);
      if (cornerSet.has(lmOf[k])) m = 0;
      return m * (0.25 + 0.75 * hinge);
    });
    this.raise = field((x, y, k) => {
      if (below(k) || cornerSet.has(lmOf[k])) return 0;
      const u = (x - mc[0]) / half;
      const v = line(x) - y;
      return Math.max(0, 1 - u * u) * Math.exp(-Math.max(0, v - upperThick) / (upperThick * 1.2));
    });
    const lipRegion = (x, y) => {
      const u = (x - mc[0]) / half;
      const v = Math.abs(y - line(x));
      return Math.exp(-Math.max(0, Math.abs(u) - 1) / 0.35) * Math.exp(-Math.max(0, v - Math.max(upperThick, lowerThick)) / 0.12);
    };
    this.spreadX = field((x, y) => (x - mc[0]) * lipRegion(x, y));
    this.round = field((x, y, k) => {
      const u = (x - mc[0]) / half;
      if (Math.abs(u) >= 1.4) return 0;
      const v = Math.abs(y - line(x));
      return Math.exp(-Math.max(0, v - Math.max(upperThick, lowerThick)) / 0.06) * Math.sin(Math.min(1, Math.abs(u)) * Math.PI / 2);
    });
    this.roundSign = new Float32Array(count);
    for (const k of faceVerts) this.roundSign[k] = fx[k] < mc[0] ? 1 : -1;
    this.mouthCentre = mc;
    this.mouthHalf = half;

    const cornerL = lmPos(61)[0] < lmPos(291)[0] ? 61 : 291;
    const cornerR = cornerL === 61 ? 291 : 61;
    this.corners = [cornerL, cornerR].map((i) => {
      const c = lmPos(i);
      return field((x, y) => gauss(Math.hypot(x - c[0], y - c[1]), 0.15));
    });
    this.cornerSign = [-1, 1];
    const eyeSide = (e) => (lmPos(EYES[e].upper[0])[0] < 0 ? 0 : 1);
    this.eyes = EYES.map((eye, e) => {
      const up = eye.upper.map(lmPos);
      const lo = eye.lower.map(lmPos);
      const upS = [...up].sort((a, b) => a[0] - b[0]);
      const loS = [...lo].sort((a, b) => a[0] - b[0]);
      const x0 = upS[0][0];
      const x1 = upS[upS.length - 1][0];
      const upperAt = (x) => at(upS, x);
      const lowerAt = (x) => at(loS, x);
      const taper = (x) => {
        const t = clamp01((x - x0) / Math.max(1e-6, x1 - x0));
        return Math.sin(Math.PI * t) ** 0.6;
      };
      const upSet = new Set(eye.upper.slice(1, -1));
      const loSet = new Set(eye.lower.slice(1, -1));
      const lid = field((x, y, k) => {
        const i = lmOf[k];
        if (x < x0 - 0.15 || x > x1 + 0.15) return 0;
        const xc = clamp(x, x0, x1);
        const gap = lowerAt(xc) - upperAt(xc);
        const meet = lowerAt(xc) - gap * LID_MEET;
        if (upSet.has(i) || loSet.has(i)) return meet - y;
        const t = taper(xc) * smoothstep(0.15, 0, Math.max(x0 - x, x - x1, 0));
        if (y < upperAt(xc)) return (meet - upperAt(xc)) * t * gauss(upperAt(xc) - y, 0.24);
        if (y > lowerAt(xc)) return (meet - lowerAt(xc)) * t * 0.6 * gauss(y - lowerAt(xc), 0.1);
        return 0;
      });
      const lowerLid = field((x, y, k) => {
        if (x < x0 - 0.1 || x > x1 + 0.1) return 0;
        const xc = clamp(x, x0, x1);
        if (loSet.has(lmOf[k])) return taper(xc);
        return y > lowerAt(xc) ? taper(xc) * gauss(y - lowerAt(xc), 0.12) : 0;
      });
      const upperLid = field((x, y, k) => {
        if (x < x0 - 0.1 || x > x1 + 0.1) return 0;
        const xc = clamp(x, x0, x1);
        if (upSet.has(lmOf[k])) return taper(xc);
        return y < upperAt(xc) ? taper(xc) * gauss(upperAt(xc) - y, 0.12) : 0;
      });
      return { lid, lowerLid, upperLid, side: eyeSide(e) };
    });
    this.brows = BROWS.map((brow) => {
      const pts = brow.points.map(lmPos);
      const inner = brow.inner.map(lmPos);
      const outer = brow.outer.map(lmPos);
      const browY = pts.reduce((s, p) => s + p[1], 0) / pts.length;
      const nearest = (set, x, y) => Math.min(...set.map((p) => Math.hypot(x - p[0], y - p[1])));
      const guard = (y) => smoothstep(browY + 0.2, browY + 0.06, y);
      const side = pts.reduce((s, p) => s + p[0], 0) / pts.length < 0 ? 0 : 1;
      return {
        side,
        all: field((x, y) => gauss(nearest(pts, x, y), 0.16) * guard(y)),
        inner: field((x, y) => gauss(nearest(inner, x, y), 0.14) * guard(y)),
        outer: field((x, y) => gauss(nearest(outer, x, y), 0.14) * guard(y)),
      };
    });
    this.cheeks = [0, 1].map((side) => {
      const eyeC = side === 0 ? [-0.5, 0] : [0.5, 0];
      const corner = lmPos(side === 0 ? cornerL : cornerR);
      const apex = [eyeC[0] + (corner[0] - eyeC[0]) * 0.45 + (side === 0 ? -0.18 : 0.18), eyeC[1] + (corner[1] - eyeC[1]) * 0.45];
      return field((x, y) => gauss(Math.hypot(x - apex[0], y - apex[1]), 0.24));
    });

    this.gazeVerts = [];
    for (let k = 0; k < count; k++) if (mesh.gazeMask[k] > 0) this.gazeVerts.push(k);

    this.follow = mesh.follow;
    this.gridVerts = [];
    for (let k = 0; k < count; k++) if (kind[k] === KIND.grid && mesh.follow.index[k * 4] >= 0) this.gridVerts.push(k);

    const P = (i) => [rest[landmarkVertex[i] * 3], rest[landmarkVertex[i] * 3 + 1]];
    const lineY = (P(13)[1] + P(14)[1]) / 2;
    this.pivot = [origin[0], lineY, -0.35 * ED];
    this.dx = new Float32Array(count);
    this.dy = new Float32Array(count);
    this.lips = { innerUpper: LIPS_INNER_UPPER.map((i) => landmarkVertex[i]), innerLower: LIPS_INNER_LOWER.map((i) => landmarkVertex[i]) };
    this.state = { gap: 0, jaw: 0 };
  }

  apply(pose, lips, out, uvOut) {
    const m = this.mesh;
    const { count, rest, uv, head: headW, body: bodyW } = m;
    const ED = this.ED;
    const [ex0, ex1] = this.ex;
    const [ey0, ey1] = this.ey;
    const dx = this.dx;
    const dy = this.dy;
    dx.fill(0);
    dy.fill(0);
    const em = pose.emotion;
    const happy = em.happy || 0;
    const sad = em.sad || 0;
    const angry = em.angry || 0;
    const surprised = em.surprised || 0;
    const relaxed = em.relaxed || 0;

    let jaw = 0;
    let spread = 0;
    let raise = 0;
    let round = 0;
    const vis = lips.visemes;
    let visSum = 0;
    for (const [name, shape] of Object.entries(VISEME_SHAPES)) {
      const w = vis[name] || 0;
      visSum += w;
      jaw += shape.jaw * w;
      spread += shape.spread * w;
      raise += shape.raise * w;
      round += shape.round * w;
    }
    if (visSum < 1e-3 && lips.open > 0) jaw = lips.open * 0.8;
    jaw = clamp(jaw + surprised * 0.22, 0, 1.15);
    spread = clamp(spread + happy * 0.06 - sad * 0.02 - jaw * JAW_NARROW, -0.3, 0.2);
    const jawTravel = jaw * JAW_MAX;
    const raiseTravel = (raise * 0.03 + happy * 0.006) * clamp01(jaw * 3 + raise);

    for (const k of this.faceVerts) {
      let x = 0;
      let y = this.jaw[k] * jawTravel - this.raise[k] * raiseTravel;
      x += this.spreadX[k] * spread + this.roundSign[k] * this.round[k] * round * ROUND;
      for (let s = 0; s < 2; s++) {
        const w = this.corners[s][k];
        if (w < 1e-4) continue;
        const out = this.cornerSign[s];
        x += w * out * (happy * 0.04 + relaxed * 0.008 - sad * 0.008 - angry * 0.01);
        y += w * (-happy * 0.07 - relaxed * 0.014 + sad * 0.035 + angry * 0.012 - (vis.ee || 0) * 0.015);
      }
      for (let s = 0; s < 2; s++) y -= this.cheeks[s][k] * happy * 0.045;
      for (const brow of this.brows) {
        const toward = brow.side === 0 ? 1 : -1;
        y -= brow.all[k] * (surprised * 0.06 + happy * 0.008);
        y -= brow.inner[k] * (sad * 0.06 - angry * 0.055);
        x += brow.inner[k] * toward * (angry * 0.025 + sad * 0.01);
        y += brow.outer[k] * (sad * 0.012 - angry * 0.004);
      }
      dx[k] = x * ED;
      dy[k] = y * ED;
    }

    const blink = clamp01(pose.blink + sad * 0.12 + angry * 0.1 + relaxed * 0.1 - surprised * 0.08);
    const lowerRaise = happy * 0.035 + angry * 0.012;
    const upperRaise = surprised * 0.02;
    for (const eye of this.eyes) {
      for (const k of this.faceVerts) {
        const l = eye.lid[k] * blink;
        const lo = eye.lowerLid[k] * lowerRaise * (1 - blink);
        const up = eye.upperLid[k] * upperRaise * (1 - blink);
        if (l || lo || up) dy[k] += (l - lo - up) * ED;
      }
    }

    for (const k of this.faceVerts) {
      const a = dx[k];
      const b = dy[k];
      dx[k] = a * ex0 + b * ey0;
      dy[k] = a * ex1 + b * ey1;
    }
    const fi = this.follow.index;
    const fw = this.follow.weight;
    for (const k of this.gridVerts) {
      let a = 0;
      let b = 0;
      for (let j = 0; j < 4; j++) {
        const src = fi[k * 4 + j];
        if (src < 0) break;
        a += dx[src] * fw[k * 4 + j];
        b += dy[src] * fw[k * 4 + j];
      }
      dx[k] = a;
      dy[k] = b;
    }

    const yaw = clamp(pose.head.yaw, -HEAD_LIMITS.yaw, HEAD_LIMITS.yaw);
    const pitch = clamp(pose.head.pitch, -HEAD_LIMITS.pitch, HEAD_LIMITS.pitch);
    const roll = clamp(pose.head.roll, -HEAD_LIMITS.roll, HEAD_LIMITS.roll);
    const [px, py, pd] = this.pivot;
    const rise = (pose.breath || 0) * BREATH * ED;
    const sway = (pose.sway || 0) * 0.005 * ED;
    let cache = -1;
    let cy = 1, sy = 0, cp = 1, sp = 0, cr = 1, sr = 0;
    for (let k = 0; k < count; k++) {
      let x = rest[k * 3] + dx[k] - px;
      let y = rest[k * 3 + 1] + dy[k] - py;
      let d = rest[k * 3 + 2] - pd;
      const w = headW[k];
      if (w > 0) {
        if (w !== cache) {
          cache = w;
          cy = Math.cos(yaw * w); sy = Math.sin(yaw * w);
          cp = Math.cos(pitch * w); sp = Math.sin(pitch * w);
          cr = Math.cos(roll * w); sr = Math.sin(roll * w);
        }
        let x1 = x * cy + d * sy;
        const d1 = -x * sy + d * cy;
        const y1 = y * cp + d1 * sp;
        d = -y * sp + d1 * cp;
        y = y1;
        const x2 = x1 * cr + y * sr;
        y = -x1 * sr + y * cr;
        x1 = x2;
        x = x1;
      }
      const b = bodyW[k];
      y -= rise * (0.45 + 0.55 * b);
      out[k * 3] = x + px + sway;
      out[k * 3 + 1] = y + py;
      out[k * 3 + 2] = 0;
    }

    const gx = Math.sin(clamp(pose.gaze.yaw, -25, 25) * (Math.PI / 180)) * EYE_RADIUS * GAZE_GAIN * ED;
    const gy = -Math.sin(clamp(pose.gaze.pitch, -20, 20) * (Math.PI / 180)) * EYE_RADIUS * GAZE_GAIN * ED;
    const sx = (gx * ex0 + gy * ey0) / m.width;
    const syy = (gx * ex1 + gy * ey1) / m.height;
    uvOut.set(uv);
    for (const k of this.gazeVerts) {
      const g = m.gazeMask[k];
      uvOut[k * 2] = uv[k * 2] - sx * g;
      uvOut[k * 2 + 1] = uv[k * 2 + 1] - syy * g;
    }

    const top = this.lips.innerUpper[5];
    const bottom = this.lips.innerLower[5];
    const gap = Math.max(0, (out[bottom * 3 + 1] - out[top * 3 + 1]) - (rest[bottom * 3 + 1] - rest[top * 3 + 1]));
    this.state.gap = gap / ED;
    this.state.jaw = jaw;
    return this.state;
  }
}
