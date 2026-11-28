import { formatNumber, formatUnit, formatMoney, formatDelta, formatDate, isExample, exampleMark } from './format.js';

export { formatNumber, formatUnit, formatMoney, formatDelta, formatDate, isExample, exampleMark };

export const PALETTE = Object.freeze({
  grass: '#7fcf5c', grassLight: '#a6e07a', crop: '#5cc74a', cropLight: '#9be05a', straw: '#e8c860',
  soil: '#b98252', soilLight: '#d09a64', earth: '#a8744a', sand: '#e6cf9a', water: '#4fb6ff',
  leaf: '#3fb24f', leafLight: '#68cc5c', trunk: '#a8764a', white: '#f4f7fb', metal: '#c9d4de', steel: '#9fb0c0',
  red: '#e8574a', roof: '#eef1f4', road: '#cfc6b4', cab: '#f2f4f7', grain: '#f0c95a',
  cyan: '#5fdcff', blue: '#5aa8ff', violet: '#a98bff', amber: '#ffb347', orange: '#ff8a3d', gold: '#ffd34d',
  green: '#5fe08a', lime: '#c4f25a', pink: '#ff7eb6', text: '#f4f8ff', muted: '#b9c6d3',
  high: '#4cd964', medium: '#ffd23f', low: '#ff6b4a',
});

export const TRACK_COLORS = Object.freeze({ A: PALETTE.amber, B: PALETTE.gold, C: PALETTE.cyan });
export const PERSONA_TRACK = Object.freeze({});

export const BOX = Object.freeze({ half: 1, bottom: -0.2, top: 1.1 });

const DEG = Math.PI / 180;
const clamp01 = (v) => Math.min(1, Math.max(0, v));
const ease = (t) => { const x = clamp01(t); return x * x * (3 - 2 * x); };
const easeOut = (t) => 1 - (1 - clamp01(t)) ** 3;

export function insidePolygon(x, z, polygon) {
  let hit = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [xi, zi] = polygon[i];
    const [xj, zj] = polygon[j];
    if ((zi > z) !== (zj > z) && x < ((xj - xi) * (z - zi)) / (zj - zi) + xi) hit = !hit;
  }
  return hit;
}

export function edgeDistance(x, z, polygon) {
  let best = Infinity;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [ax, az] = polygon[j];
    const [bx, bz] = polygon[i];
    const dx = bx - ax;
    const dz = bz - az;
    const t = clamp01(((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz || 1));
    best = Math.min(best, Math.hypot(x - ax - t * dx, z - az - t * dz));
  }
  return best;
}

export function offsetPolygon(polygon, m) {
  const n = polygon.length;
  let area = 0;
  for (let i = 0; i < n; i++) {
    const [x1, z1] = polygon[i];
    const [x2, z2] = polygon[(i + 1) % n];
    area += x1 * z2 - x2 * z1;
  }
  const sign = area > 0 ? 1 : -1;
  const normal = (a, b) => {
    const dx = b[0] - a[0];
    const dz = b[1] - a[1];
    const len = Math.hypot(dx, dz) || 1;
    return [(sign * dz) / len, (-sign * dx) / len];
  };
  return polygon.map((p, i) => {
    const n1 = normal(polygon[(i - 1 + n) % n], p);
    const n2 = normal(p, polygon[(i + 1) % n]);
    let bx = n1[0] + n2[0];
    let bz = n1[1] + n2[1];
    const len = Math.hypot(bx, bz) || 1;
    bx /= len;
    bz /= len;
    const cos = Math.max(0.4, bx * n1[0] + bz * n1[1]);
    return [p[0] + (bx * m) / cos, p[1] + (bz * m) / cos];
  });
}

export function convexHull(points) {
  const p = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) return p;
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [];
  for (const q of p) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], q) <= 0) lower.pop();
    lower.push(q);
  }
  const upper = [];
  for (const q of p.reverse()) {
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], q) <= 0) upper.pop();
    upper.push(q);
  }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

export function cropKind(name) {
  const s = String(name ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  if (s.includes('maiz')) return 'maiz';
  if (s.includes('soja')) return 'soja';
  return 'generico';
}

const LABEL_FONT = '"Segoe UI", system-ui, -apple-system, Roboto, sans-serif';

export function createKit(THREE, env = {}) {
  const quality = env.quality ?? 'medium';
  const owned = new Set();
  const tickers = [];
  const labels = [];
  const materials = new Map();
  const shared = { time: { value: 0 } };
  const own = (x) => {
    owned.add(x);
    return x;
  };
  const color = (c) => new THREE.Color(c);
  const tick = (fn) => tickers.push(fn);
  const enterAt = (delay, length = 0.6) => (live) => easeOut((live.since - delay) / length);
  const anisotropy = env.anisotropy ?? 1;

  function mat(c = PALETTE.white, { glow = 0, side = THREE.FrontSide } = {}) {
    const key = `l:${c}:${glow}:${side}`;
    if (!materials.has(key)) {
      materials.set(key, own(new THREE.MeshLambertMaterial({ color: color(c), flatShading: true, emissive: color(c), emissiveIntensity: glow, side })));
    }
    return materials.get(key);
  }

  function light(c = PALETTE.cyan, opacity = 1, { side = THREE.FrontSide, additive = false } = {}) {
    return own(new THREE.MeshBasicMaterial({
      color: color(c), transparent: opacity < 1 || additive, opacity, side, depthWrite: opacity >= 1 && !additive,
      blending: additive ? THREE.AdditiveBlending : THREE.NormalBlending,
    }));
  }

  function vertexMat() {
    if (!materials.has('vc')) materials.set('vc', own(new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true })));
    return materials.get('vc');
  }

  function batch() {
    const parts = [];
    const m = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const e = new THREE.Euler();
    const api = {
      add(geometry, { color: c = PALETTE.white, sides = null, at = [0, 0, 0], rot = [0, 0, 0], scale = 1 } = {}) {
        const g = geometry.index ? geometry.toNonIndexed() : geometry.clone();
        geometry.dispose();
        q.setFromEuler(e.set(rot[0] * DEG, rot[1] * DEG, rot[2] * DEG));
        const s = Array.isArray(scale) ? scale : [scale, scale, scale];
        g.applyMatrix4(m.compose(new THREE.Vector3(...at), q, new THREE.Vector3(...s)));
        const count = g.attributes.position.count;
        const cols = new Float32Array(count * 3);
        const a = color(c);
        const b = color(sides ?? c);
        const wall = g.groups.length > 1 ? g.groups[1] : null;
        for (let i = 0; i < count; i++) {
          const k = wall && i >= wall.start && i < wall.start + wall.count ? b : a;
          cols[i * 3] = k.r;
          cols[i * 3 + 1] = k.g;
          cols[i * 3 + 2] = k.b;
        }
        parts.push({ pos: g.attributes.position.array, col: cols });
        g.dispose();
        return api;
      },
      get size() {
        return parts.length;
      },
      geometry() {
        const total = parts.reduce((n, p) => n + p.pos.length, 0);
        const pos = new Float32Array(total);
        const col = new Float32Array(total);
        let o = 0;
        for (const p of parts) {
          pos.set(p.pos, o);
          col.set(p.col, o);
          o += p.pos.length;
        }
        const g = own(new THREE.BufferGeometry());
        g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
        g.setAttribute('color', new THREE.BufferAttribute(col, 3));
        g.computeVertexNormals();
        return g;
      },
      mesh() {
        return new THREE.Mesh(api.geometry(), vertexMat());
      },
    };
    return api;
  }

  function label(text, { sub = null, color: c = PALETTE.cyan, pct = 4.4, at = [0, 0.5, 0], mark = true, align = 'center', delay = 0.35, reserve = null } = {}) {
    const canvas = document.createElement('canvas');
    const ctx2d = canvas.getContext('2d');
    own({ dispose: () => { canvas.width = 0; canvas.height = 0; } });
    const texture = own(new THREE.CanvasTexture(canvas));
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = anisotropy;
    texture.minFilter = THREE.LinearMipmapLinearFilter;
    const material = own(new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false, depthWrite: false, sizeAttenuation: false }));
    const sprite = new THREE.Sprite(material);
    sprite.renderOrder = 10;
    sprite.center.set(align === 'left' ? 0 : align === 'right' ? 1 : 0.5, 0);
    sprite.position.set(...at);
    const MAIN = 96;
    const SUB = 54;
    const PAD = 14;
    const draw = (main, second) => {
      const markW = mark ? Math.round(MAIN * 0.42) : 0;
      ctx2d.font = `600 ${MAIN}px ${LABEL_FONT}`;
      const w1 = Math.max(ctx2d.measureText(main).width, reserve ? ctx2d.measureText(reserve).width : 0);
      ctx2d.font = `500 ${SUB}px ${LABEL_FONT}`;
      const w2 = second ? ctx2d.measureText(second).width : 0;
      const width = Math.ceil(Math.max(w1 + markW, w2) + PAD * 2);
      const height = Math.ceil(MAIN * 1.18 + (second ? SUB * 1.2 : 0) + PAD);
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
        texture.dispose();
      } else {
        ctx2d.clearRect(0, 0, width, height);
      }
      const x0 = align === 'left' ? PAD : align === 'right' ? width - PAD - Math.max(w1 + markW, w2) : (width - Math.max(w1 + markW, w2)) / 2;
      ctx2d.textBaseline = 'alphabetic';
      if (mark) {
        ctx2d.fillStyle = c;
        ctx2d.beginPath();
        ctx2d.arc(x0 + MAIN * 0.16, MAIN * 0.62, MAIN * 0.15, 0, Math.PI * 2);
        ctx2d.fill();
      }
      ctx2d.font = `600 ${MAIN}px ${LABEL_FONT}`;
      ctx2d.fillStyle = PALETTE.text;
      ctx2d.fillText(main, x0 + markW, MAIN * 0.95);
      if (second) {
        ctx2d.font = `500 ${SUB}px ${LABEL_FONT}`;
        ctx2d.fillStyle = c;
        ctx2d.fillText(second, x0 + (w1 + markW > w2 && align === 'center' ? (w1 + markW - w2) / 2 : 0), MAIN * 1.18 + SUB * 0.92);
      }
      texture.needsUpdate = true;
      sprite.userData.aspect = width / height;
      sprite.userData.lines = second ? MAIN * 1.18 + SUB * 1.2 + PAD : MAIN * 1.18 + PAD;
    };
    let current = [null, null];
    const set = (main, second = current[1]) => {
      const m = String(main ?? '');
      const s = second == null ? null : String(second);
      if (m === current[0] && s === current[1]) return;
      current = [m, s];
      draw(m, s);
    };
    set(text, sub);
    sprite.userData.pct = (pct * canvas.height) / (MAIN * 1.18 + PAD);
    sprite.userData.set = (main, second) => {
      set(main, second);
      sprite.userData.pct = (pct * canvas.height) / (MAIN * 1.18 + PAD);
    };
    sprite.userData.label = true;
    const appear = enterAt(delay, 0.35);
    tick((t, dt, live) => {
      material.opacity = appear(live) * (1 - live.exit);
    });
    labels.push(sprite);
    return sprite;
  }

  function counter(value, { unit = '', decimals = null, format = null, duration = 1.4, delay = 0.4, ...rest } = {}) {
    const target = Number(value) || 0;
    const fmt = format ?? ((v) => formatUnit(v, unit, decimals));
    const sprite = label(fmt(0), { delay, reserve: fmt(target), ...rest });
    tick((t, dt, live) => {
      const p = easeOut((live.since - delay) / duration);
      const v = p >= 1 ? target : target * p;
      sprite.userData.set(fmt(decimals === 0 || (decimals == null && Number.isInteger(target)) ? Math.round(v) : v));
    });
    return sprite;
  }

  function bars(values, { at = [0, 0, 0], width = 1, height = 0.6, depth = 0.12, gap = 0.3, color: c = PALETTE.cyan, colors = null, max = null, delay = 0.2, stagger = 0.09, opacity = 0.92 } = {}) {
    const n = Math.max(1, values.length);
    const top = max ?? Math.max(1e-6, ...values.map((v) => Math.abs(Number(v) || 0)));
    const slot = width / n;
    const geometry = own(new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0));
    const mesh = new THREE.InstancedMesh(geometry, light(PALETTE.white, opacity), n);
    const dummy = new THREE.Object3D();
    const tops = [];
    values.forEach((v, i) => {
      mesh.setColorAt(i, color(colors?.[i] ?? c));
      tops.push([at[0] - width / 2 + slot * (i + 0.5), at[1] + (height * Math.abs(Number(v) || 0)) / top, at[2]]);
    });
    const group = new THREE.Group();
    group.add(mesh);
    tick((t, dt, live) => {
      values.forEach((v, i) => {
        const p = easeOut((live.since - delay - i * stagger) / 0.7);
        const h = Math.max(1e-4, ((height * Math.abs(Number(v) || 0)) / top) * p);
        dummy.position.set(tops[i][0], at[1], at[2]);
        dummy.scale.set(slot * (1 - gap), h, depth);
        dummy.updateMatrix();
        mesh.setMatrixAt(i, dummy.matrix);
      });
      mesh.instanceMatrix.needsUpdate = true;
    });
    return { object3d: group, tops };
  }

  function line(points, { color: c = PALETTE.cyan, radius = 0.014, area = false, base = 0, delay = 0.25, duration = 1, segments = 64 } = {}) {
    const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)), false, 'centripetal');
    const tube = own(new THREE.TubeGeometry(curve, segments, radius, 5, false));
    const group = new THREE.Group();
    const mesh = new THREE.Mesh(tube, light(c));
    group.add(mesh);
    let curtain = null;
    if (area) {
      const pts = curve.getPoints(segments);
      const pos = [];
      const idx = [];
      pts.forEach((p, i) => {
        pos.push(p.x, p.y, p.z, p.x, base, p.z);
        if (i) idx.push(2 * i - 2, 2 * i - 1, 2 * i, 2 * i - 1, 2 * i + 1, 2 * i);
      });
      const g = own(new THREE.BufferGeometry());
      g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
      g.setIndex(idx);
      curtain = new THREE.Mesh(g, light(c, 0.28, { side: THREE.DoubleSide }));
      group.add(curtain);
    }
    let manual = null;
    const apply = (p) => {
      tube.setDrawRange(0, Math.ceil(tube.index.count * p / 30) * 30);
      curtain?.geometry.setDrawRange(0, Math.floor(segments * p) * 6);
    };
    tick((t, dt, live) => apply(manual ?? easeOut((live.since - delay) / duration)));
    return { object3d: group, curve, progress: (p) => { manual = p == null ? null : clamp01(p); } };
  }

  function ring(value, { at = [0, 0.4, 0], radius = 0.28, width = 0.06, color: c = PALETTE.cyan, flat = false, delay = 0.3, duration = 1.1 } = {}) {
    const seg = 72;
    const group = new THREE.Group();
    group.position.set(...at);
    if (flat) group.rotation.x = -Math.PI / 2;
    const track = new THREE.Mesh(own(new THREE.RingGeometry(radius - width / 2, radius + width / 2, seg, 1)), light(c, 0.22, { side: THREE.DoubleSide }));
    const arcGeo = own(new THREE.RingGeometry(radius - width / 2, radius + width / 2, seg, 1, Math.PI / 2, Math.PI * 2));
    const arc = new THREE.Mesh(arcGeo, light(c, 1, { side: THREE.DoubleSide }));
    arc.scale.x = -1;
    arc.position.z = 0.002;
    group.add(track, arc);
    let target = clamp01(value);
    tick((t, dt, live) => {
      const p = easeOut((live.since - delay) / duration) * target;
      arcGeo.setDrawRange(0, Math.round(seg * p) * 6);
    });
    return { object3d: group, set: (v) => { target = clamp01(v); } };
  }

  function timeline(count, { at = [-0.8, 0.05, 0.75], length = 1.6, done = 0, current = null, color: c = PALETTE.cyan, delay = 0.2 } = {}) {
    const n = Math.max(2, count);
    const group = new THREE.Group();
    group.position.set(...at);
    const rail = new THREE.Mesh(own(new THREE.BoxGeometry(length, 0.012, 0.012).translate(length / 2, 0, 0)), light(c, 0.35));
    const fill = new THREE.Mesh(own(new THREE.BoxGeometry(1, 0.02, 0.02).translate(0.5, 0, 0)), light(c));
    group.add(rail, fill);
    const node = own(new THREE.OctahedronGeometry(0.035, 0));
    const points = [];
    const nodes = [];
    for (let i = 0; i < n; i++) {
      const x = (length * i) / (n - 1);
      const m = new THREE.Mesh(node, i < done ? light(c) : light(PALETTE.white, 0.45));
      m.position.set(x, 0, 0);
      group.add(m);
      nodes.push(m);
      points.push([at[0] + x, at[1], at[2]]);
    }
    const end = clamp01(current ?? (done > 0 ? (done - 1) / (n - 1) : 0));
    tick((t, dt, live) => {
      const p = easeOut((live.since - delay) / 1.2);
      fill.scale.x = Math.max(1e-4, length * end * p);
      nodes.forEach((m, i) => {
        const s = easeOut((live.since - delay - i * 0.07) / 0.4) * (i === done - 1 ? 1.25 + 0.2 * Math.sin(t * 4) : 1);
        m.scale.setScalar(Math.max(1e-4, s));
        m.rotation.y = t * 0.8;
      });
    });
    return { object3d: group, points };
  }

  function path(points, { color: c = PALETTE.amber, radius = 0.012, marker = true, markerColor = PALETTE.white, period = 4, delay = 0.3, closed = false, sharp = false } = {}) {
    let curve = points;
    if (!(points instanceof THREE.Curve)) {
      const v = points.map((p) => new THREE.Vector3(...p));
      if (sharp) {
        curve = new THREE.CurvePath();
        const ring = closed ? [...v, v[0]] : v;
        for (let i = 1; i < ring.length; i++) curve.add(new THREE.LineCurve3(ring[i - 1], ring[i]));
      } else {
        curve = new THREE.CatmullRomCurve3(v, closed, 'centripetal');
      }
    }
    const tube = own(new THREE.TubeGeometry(curve, sharp ? 24 * Math.max(1, points.length) : 72, radius, 5, closed && !sharp));
    const group = new THREE.Group();
    group.add(new THREE.Mesh(tube, light(c, 0.85)));
    let dot = null;
    if (marker) {
      dot = new THREE.Mesh(own(new THREE.IcosahedronGeometry(radius * 3.2, 0)), light(markerColor));
      group.add(dot);
    }
    const tmp = new THREE.Vector3();
    tick((t, dt, live) => {
      const p = easeOut((live.since - delay) / 0.9);
      tube.setDrawRange(0, Math.ceil(tube.index.count * p / 30) * 30);
      if (dot) {
        const u = ((live.since - delay) / period) % 1.15;
        dot.visible = p >= 1;
        curve.getPointAt(Math.min(1, Math.max(0, u)), tmp);
        dot.position.copy(tmp);
      }
    });
    return { object3d: group, curve, marker: dot };
  }

  function arc(a, b, { height = 0.5, ...options } = {}) {
    const va = new THREE.Vector3(...a);
    const vb = new THREE.Vector3(...b);
    const mid = va.clone().add(vb).multiplyScalar(0.5);
    mid.y += height;
    return path(new THREE.QuadraticBezierCurve3(va, mid, vb), options);
  }

  function island(outline, { thickness = 0.14, top = PALETTE.grass, sides = PALETTE.earth, b = null } = {}) {
    const shape = new THREE.Shape(outline.map(([x, z]) => new THREE.Vector2(x, -z)));
    const g = new THREE.ExtrudeGeometry(shape, { depth: thickness, bevelEnabled: false, curveSegments: 4 });
    const target = b ?? batch();
    target.add(g, { color: top, sides, rot: [-90, 0, 0], at: [0, -thickness, 0] });
    return b ? null : target.mesh();
  }

  function patch(outline, { y = 0.004, color: c = PALETTE.soil, b } = {}) {
    const shape = new THREE.Shape(outline.map(([x, z]) => new THREE.Vector2(x, -z)));
    b.add(new THREE.ShapeGeometry(shape), { color: c, rot: [-90, 0, 0], at: [0, y, 0] });
  }

  function plantGeometry(kind) {
    const b = batch();
    if (kind === 'maiz') {
      b.add(new THREE.CylinderGeometry(0.05, 0.07, 1, 3, 1), { color: PALETTE.crop, at: [0, 0.5, 0] });
      for (let i = 0; i < 3; i++) {
        b.add(new THREE.ConeGeometry(0.06, 0.62, 3, 1), { color: i % 2 ? PALETTE.cropLight : PALETTE.crop, at: [0, 0.45 + i * 0.16, 0], rot: [0, i * 120, 62] , scale: [1, 1, 0.4] });
      }
    } else if (kind === 'soja') {
      b.add(new THREE.IcosahedronGeometry(0.5, 0), { color: PALETTE.crop, at: [0, 0.45, 0], scale: [1, 0.9, 1] });
    } else {
      b.add(new THREE.ConeGeometry(0.22, 1, 4, 1), { color: PALETTE.cropLight, at: [0, 0.5, 0] });
    }
    return b.geometry();
  }

  function cropRows(polygon, { crop = 'maiz', stage = 0.5, rowGap = null, spacing = null, inset = 0.04, angle = 0, height = null, delay = 0.15 } = {}) {
    const kind = ['maiz', 'soja', 'generico'].includes(crop) ? crop : cropKind(crop);
    const limit = { low: 420, medium: 900, high: 1500 }[quality] ?? 900;
    const xs = polygon.map((p) => p[0]);
    const zs = polygon.map((p) => p[1]);
    const area = Math.abs(polygon.reduce((s, p, i) => { const q = polygon[(i + 1) % polygon.length]; return s + p[0] * q[1] - q[0] * p[1]; }, 0) / 2);
    const gap = rowGap ?? Math.max(0.045, Math.sqrt(area / limit) * 1.35);
    const step = spacing ?? gap * 0.55;
    const cos = Math.cos(angle * DEG);
    const sin = Math.sin(angle * DEG);
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
    const cz = (Math.min(...zs) + Math.max(...zs)) / 2;
    const r = Math.hypot(Math.max(...xs) - cx, Math.max(...zs) - cz);
    const spots = [];
    for (let v = -r; v <= r; v += gap) {
      for (let u = -r; u <= r; u += step) {
        const x = cx + u * cos - v * sin;
        const z = cz + u * sin + v * cos;
        if (insidePolygon(x, z, polygon) && edgeDistance(x, z, polygon) > inset) spots.push([x, z, v]);
      }
    }
    while (spots.length > limit) spots.splice(Math.floor(Math.random() * spots.length), 1);
    const g = plantGeometry(kind);
    const late = clamp01((stage - 0.82) / 0.18);
    const material = own(new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true, color: color(PALETTE.white).lerp(color(PALETTE.straw), late) }));
    const grow = { value: 0 };
    material.onBeforeCompile = (shader) => {
      shader.uniforms.uTime = shared.time;
      shader.uniforms.uGrow = grow;
      shader.vertexShader = shader.vertexShader
        .replace('#include <common>', '#include <common>\nuniform float uTime;\nuniform float uGrow;')
        .replace('#include <begin_vertex>', `#include <begin_vertex>
#ifdef USE_INSTANCING
  vec2 rootXZ = vec2(instanceMatrix[3].x, instanceMatrix[3].z);
#else
  vec2 rootXZ = vec2(0.0);
#endif
  float g = clamp(uGrow * 1.8 - 0.8 * (0.5 - rootXZ.y * 0.4), 0.0, 1.0);
  transformed.y *= g * g * (3.0 - 2.0 * g);
  float gust = sin(uTime * 1.3 - rootXZ.x * 3.0 + rootXZ.y * 1.7);
  transformed.x += (0.05 + 0.05 * gust) * sin(uTime * 2.1 + rootXZ.x * 9.0 + rootXZ.y * 7.0) * transformed.y * transformed.y;`);
    };
    material.customProgramCacheKey = () => 'kit-crop';
    const mesh = new THREE.InstancedMesh(g, material, Math.max(1, spots.length));
    mesh.count = spots.length;
    const h = height ?? { maiz: 0.2, soja: 0.07, generico: 0.1 }[kind];
    const size = (0.25 + 0.75 * clamp01(stage)) * h;
    const width = kind === 'maiz' ? size * 0.9 : kind === 'soja' ? Math.min(gap * 0.9, size * 1.6) : size * 0.5;
    const dummy = new THREE.Object3D();
    spots.forEach(([x, z], i) => {
      dummy.position.set(x, 0.004, z);
      dummy.rotation.set(0, (i * 2.399) % (Math.PI * 2), 0);
      const jitter = 0.85 + 0.3 * ((i * 0.618) % 1);
      dummy.scale.set(width, size * jitter, width);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    });
    mesh.frustumCulled = false;
    tick((t, dt, live) => {
      grow.value = clamp01((live.since - delay) / 1.0);
    });
    return { object3d: mesh, count: spots.length, kind };
  }

  function vigourCells(monitoreo, toWorld, { lift = 0.3, opacity = 0.72, gapShare = 0.12, delay = 0.3 } = {}) {
    const grid = monitoreo?.grilla;
    const rows = grid?.filas ?? grid?.ndvi?.length ?? 0;
    const cols = grid?.columnas ?? grid?.ndvi?.[0]?.length ?? 0;
    const zones = Array.isArray(monitoreo?.zonas) ? monitoreo.zonas.filter((z) => z && typeof z === 'object') : [];
    const lower = (name) => zones.find((z) => z.nombre === name)?.ndvi?.[0];
    const medioFrom = lower('medio') ?? 0.44;
    const altoFrom = lower('alto') ?? 0.56;
    const cells = [];
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const v = grid.ndvi?.[r]?.[c];
        if (v == null || !Number.isFinite(Number(v))) continue;
        const [x, z] = toWorld((c + 0.5) / cols, (r + 0.5) / rows);
        cells.push({ x, z, ndvi: Number(v), zone: v >= altoFrom ? 'alto' : v >= medioFrom ? 'medio' : 'bajo' });
      }
    }
    const [x0, z0] = toWorld(0, 0);
    const [x1, z1] = toWorld(1 / Math.max(1, cols), 1 / Math.max(1, rows));
    const cw = Math.abs(x1 - x0) * (1 - gapShare);
    const cd = Math.abs(z1 - z0) * (1 - gapShare);
    const geometry = own(new THREE.BoxGeometry(1, 1, 1));
    const mesh = new THREE.InstancedMesh(geometry, light(PALETTE.white, opacity), Math.max(1, cells.length));
    mesh.count = cells.length;
    const zoneColor = { alto: PALETTE.high, medio: PALETTE.medium, bajo: PALETTE.low };
    cells.forEach((cell, i) => mesh.setColorAt(i, color(zoneColor[cell.zone])));
    const dummy = new THREE.Object3D();
    tick((t, dt, live) => {
      cells.forEach((cell, i) => {
        const p = easeOut((live.since - delay - (cell.x + cell.z + 2) * 0.12) / 0.6);
        const bob = cell.zone === 'bajo' ? 0.012 * Math.sin(t * 3 + i) : 0;
        dummy.position.set(cell.x, lift * p + bob, cell.z);
        dummy.scale.set(cw * Math.max(1e-3, p), 0.016, cd * Math.max(1e-3, p));
        dummy.updateMatrix();
        mesh.setMatrixAt(i, dummy.matrix);
      });
      mesh.instanceMatrix.needsUpdate = true;
    });
    return { object3d: mesh, cells };
  }

  function tree(b, x, z, { h = 0.22, color: c = PALETTE.leaf } = {}) {
    b.add(new THREE.CylinderGeometry(h * 0.05, h * 0.07, h * 0.45, 4), { color: PALETTE.trunk, at: [x, h * 0.22, z] });
    b.add(new THREE.IcosahedronGeometry(h * 0.32, 0), { color: c, at: [x, h * 0.64, z], scale: [1, 1.25, 1], rot: [0, (x * 97 + z * 41) % 360, 0] });
  }

  function treeLine(b, from, to, { count = 8, h = 0.22 } = {}) {
    for (let i = 0; i < count; i++) {
      const t = count === 1 ? 0.5 : i / (count - 1);
      const k = 0.82 + 0.3 * ((i * 0.618) % 1);
      tree(b, from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t, { h: h * k, color: i % 3 ? PALETTE.leaf : PALETTE.leafLight });
    }
  }

  function silo(b, x, z, { r = 0.07, h = 0.3, color: c = PALETTE.metal } = {}) {
    b.add(new THREE.CylinderGeometry(r, r, h, 8, 1), { color: c, sides: c, at: [x, h / 2, z] });
    b.add(new THREE.ConeGeometry(r * 1.08, r * 0.7, 8, 1), { color: PALETTE.white, at: [x, h + r * 0.35, z] });
  }

  function shed(b, x, z, { w = 0.28, d = 0.2, h = 0.13, rot = 0, color: c = PALETTE.red } = {}) {
    b.add(new THREE.BoxGeometry(w, h, d), { color: c, at: [x, h / 2, z], rot: [0, rot, 0] });
    const gable = new THREE.Shape([new THREE.Vector2(-d * 0.58, 0), new THREE.Vector2(d * 0.58, 0), new THREE.Vector2(0, d * 0.45)]);
    const roof = new THREE.ExtrudeGeometry(gable, { depth: w * 1.06, bevelEnabled: false }).translate(0, 0, -w * 0.53);
    b.add(roof, { color: PALETTE.roof, sides: PALETTE.roof, at: [x, h, z], rot: [0, rot + 90, 0] });
  }

  function truck({ len = 0.36, cab = PALETTE.cab, body = PALETTE.white, grain = true } = {}) {
    const b = batch();
    const u = len / 0.36;
    b.add(new THREE.BoxGeometry(0.08 * u, 0.075 * u, 0.075 * u), { color: cab, at: [0.14 * u, 0.06 * u, 0] });
    b.add(new THREE.BoxGeometry(0.035 * u, 0.03 * u, 0.068 * u), { color: PALETTE.blue, at: [0.172 * u, 0.072 * u, 0] });
    b.add(new THREE.BoxGeometry(0.22 * u, 0.06 * u, 0.08 * u), { color: body, at: [-0.03 * u, 0.06 * u, 0] });
    b.add(new THREE.BoxGeometry(0.22 * u, 0.012 * u, 0.064 * u), { color: PALETTE.red, at: [-0.03 * u, 0.04 * u, 0.0405 * u] });
    if (grain) b.add(new THREE.BoxGeometry(0.2 * u, 0.02 * u, 0.07 * u), { color: PALETTE.grain, at: [-0.03 * u, 0.095 * u, 0] });
    for (const wx of [0.14, 0.03, -0.1]) {
      for (const s of [-1, 1]) {
        b.add(new THREE.CylinderGeometry(0.022 * u, 0.022 * u, 0.016 * u, 7), { color: PALETTE.steel, at: [wx * u, 0.022 * u, s * 0.04 * u], rot: [90, 0, 0] });
      }
    }
    const group = new THREE.Group();
    group.add(b.mesh());
    return group;
  }

  function cloud({ w = 0.4, rain = true, color: c = PALETTE.white, rainColor = PALETTE.water, drops = 40 } = {}) {
    const b = batch();
    const puffs = [[0, 0, 0, 0.12], [-0.12, -0.02, 0.02, 0.09], [0.12, -0.02, -0.01, 0.1], [0.05, 0.05, 0.03, 0.09], [-0.05, 0.03, -0.04, 0.08]];
    for (const [x, y, z, r] of puffs) b.add(new THREE.IcosahedronGeometry(r * (w / 0.4), 0), { color: c, at: [x * (w / 0.4), y * (w / 0.4), z * (w / 0.4)] });
    const group = new THREE.Group();
    group.add(b.mesh());
    if (rain) {
      const g = own(new THREE.BoxGeometry(0.006, 0.06, 0.006));
      const mesh = new THREE.InstancedMesh(g, light(rainColor, 0.9), drops);
      const seeds = Array.from({ length: drops }, (_, i) => [((i * 0.618) % 1 - 0.5) * w * 0.9, ((i * 0.377) % 1 - 0.5) * w * 0.4, (i * 0.137) % 1]);
      const dummy = new THREE.Object3D();
      group.add(mesh);
      tick((t) => {
        const fall = Math.max(0.05, group.position.y);
        seeds.forEach(([x, z, phase], i) => {
          const f = (t * 1.6 + phase) % 1;
          dummy.position.set(x, -0.05 - f * fall, z);
          dummy.scale.set(1, 1, 1);
          dummy.updateMatrix();
          mesh.setMatrixAt(i, dummy.matrix);
        });
        mesh.instanceMatrix.needsUpdate = true;
      });
    }
    return group;
  }

  function loteIsland(data, { crop = true, yard = true, trees = true, stage = null, size = 1.3, centre = [0.18, -0.02] } = {}) {
    const lote = data?.lote ?? {};
    let contour = Array.isArray(lote.contorno) && lote.contorno.length >= 3 ? lote.contorno : [[0, 0], [1, 0], [1, 1], [0, 1]];
    contour = contour.filter((p) => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]));
    if (contour.length < 3) contour = [[0, 0], [1, 0], [1, 1], [0, 1]];
    const us = contour.map((p) => p[0]);
    const vs = contour.map((p) => p[1]);
    const u0 = Math.min(...us);
    const v0 = Math.min(...vs);
    const du = Math.max(1e-6, Math.max(...us) - u0);
    const dv = Math.max(1e-6, Math.max(...vs) - v0);
    const ratio = Number(lote.proporcion) > 0 ? Math.min(3, Math.max(0.33, Number(lote.proporcion))) : dv / du;
    const width = ratio <= 1 ? size : size / ratio;
    const depth = ratio <= 1 ? size * ratio : size;
    const toWorld = (u, v) => [centre[0] + (u - 0.5) * width, centre[1] + (v - 0.5) * depth];
    const polygon = contour.map(([u, v]) => toWorld((u - u0) / du, (v - v0) / dv));
    const rim = offsetPolygon(polygon, 0.09);

    const group = new THREE.Group();
    const b = batch();
    const west = rim.reduce((a, p) => (p[0] < a[0] ? p : a), rim[0]);
    const yardAt = { x: Math.max(-0.8, west[0] + 0.05), z: Math.min(0.72, west[1] + 0.38) };
    const pad = [[yardAt.x - 0.2, yardAt.z - 0.2], [yardAt.x + 0.24, yardAt.z - 0.2], [yardAt.x + 0.24, yardAt.z + 0.2], [yardAt.x - 0.2, yardAt.z + 0.2]];
    const outline = yard ? convexHull([...rim, ...pad]) : rim;
    island(outline, { b });
    if (yard) {
      const { x, z } = yardAt;
      patch([[x - 0.16, z - 0.15], [x + 0.18, z - 0.15], [x + 0.18, z + 0.16], [x - 0.16, z + 0.16]], { b, color: PALETTE.sand, y: 0.003 });
      silo(b, x - 0.08, z - 0.07, { r: 0.055, h: 0.26 });
      silo(b, x + 0.05, z - 0.08, { r: 0.055, h: 0.26 });
      shed(b, x - 0.01, z + 0.08, { w: 0.22, d: 0.13, h: 0.1 });
      tree(b, x - 0.17, z + 0.17, { h: 0.18 });
    }
    patch(polygon, { b, color: PALETTE.soil });
    if (trees) {
      let best = 0;
      let bestZ = Infinity;
      polygon.forEach((p, i) => {
        const q = polygon[(i + 1) % polygon.length];
        const mz = (p[1] + q[1]) / 2;
        if (mz < bestZ) { bestZ = mz; best = i; }
      });
      const p = rim[best];
      const q = rim[(best + 1) % rim.length];
      const pi = polygon[best];
      const qi = polygon[(best + 1) % polygon.length];
      const mid = (a, c) => [a[0] * 0.55 + c[0] * 0.45, a[1] * 0.55 + c[1] * 0.45];
      const len = Math.hypot(q[0] - p[0], q[1] - p[1]);
      treeLine(b, mid(p, pi), mid(q, qi), { count: Math.max(4, Math.round(len / 0.11)), h: 0.2 });
    }
    group.add(b.mesh());
    let rows = null;
    if (crop) {
      const share = data?.campana?.calculos?.avance_pct;
      const pct = share == null || share === '' ? NaN : Number(share);
      const st = stage ?? clamp01((Number.isFinite(pct) ? pct : 50) / 100);
      rows = cropRows(polygon, { crop: cropKind(lote.cultivo), stage: st, angle: 0 });
      group.add(rows.object3d);
    }
    return { object3d: group, toWorld, polygon, outline, yard: yardAt, centre, width, depth, crop: rows };
  }

  return {
    THREE, PALETTE, TRACK_COLORS, BOX, quality,
    mat, light, batch, label, counter, bars, line, ring, timeline, path, arc, island, patch, cropRows, vigourCells,
    tree, treeLine, silo, shed, truck, cloud, loteIsland, plantGeometry,
    formatNumber, formatUnit, formatMoney, formatDelta, formatDate, isExample, exampleMark, insidePolygon, edgeDistance, offsetPolygon, convexHull, cropKind,
    ease, easeOut, clamp01,
    tick,
    own,
    get labels() {
      return labels;
    },
    update(t, dt, live) {
      shared.time.value = t % 600;
      for (const fn of tickers) fn(t, dt, live);
    },
    dispose() {
      for (const x of owned) x.dispose?.();
      owned.clear();
      tickers.length = 0;
      labels.length = 0;
      materials.clear();
    },
  };
}
