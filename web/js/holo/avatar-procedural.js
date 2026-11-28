import * as THREE from '../../vendor/holo-deps.js';
import { lightBlending } from './effects.js';

const PIVOT = new THREE.Vector3(0, 1.4, -0.01);
const BUN_DIR = new THREE.Vector3(0, 0.8, -0.6).normalize();
const EYE = { x: 0.031, y: 1.492, halfWidth: 0.0155, arch: 0.0085 };
const MOUTH = { y: 1.444, halfWidth: 0.0135 };

export const PROCEDURAL_ANCHORS = Object.freeze({
  top: 1.67, eye: EYE.y, neck: 1.37, hips: 1.0, feet: 0.95, shoulder: 0.17, depth: 0,
});

const lerp = (a, b, t) => a + (b - a) * t;
const clamp01 = (v) => Math.min(1, Math.max(0, v));
const smoothstep = (t) => t * t * (3 - 2 * t);

function seeded(seed) {
  let s = seed >>> 0;
  return (lo = 0, hi = 1) => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return lo + (((t ^ (t >>> 14)) >>> 0) / 4294967296) * (hi - lo);
  };
}

class HeadShape {
  constructor(spec) {
    Object.assign(this, spec);
  }

  jaw(sy) {
    return sy < 0 ? 1 - this.jawTaper * Math.pow(-sy, this.jawPow) : 1 - 0.06 * sy * sy;
  }

  chin(sy) {
    return sy < -this.chinFrom ? 1 - (-sy - this.chinFrom) * this.chinTaper : 1;
  }

  ridge(sx, sy, sz) {
    if (!this.ridgeDepth) return 0;
    return this.ridgeDepth * Math.exp(-(((sy - 0.1) / 0.075) ** 2) - (sx / 0.7) ** 4) * Math.min(1, sz * 3);
  }

  point(d, inflate = 1) {
    const z = d.z > 0 ? d.z * this.front * this.chin(d.y) + this.ridge(d.x, d.y, d.z) : d.z * this.back;
    return new THREE.Vector3(d.x * this.w * this.jaw(d.y) * inflate, this.cy + d.y * this.h * inflate, z * inflate);
  }

  face(x, y, lift = 0.0015) {
    const sy = (y - this.cy) / this.h;
    const sx = x / (this.w * this.jaw(sy));
    const s = 1 - sx * sx - sy * sy;
    const sz = s > 0 ? Math.sqrt(s) : 0;
    return new THREE.Vector3(x, y, (s > 0 ? sz * this.front * this.chin(sy) + this.ridge(sx, sy, sz) : 0) + lift);
  }

  normal(d) {
    return new THREE.Vector3(d.x / this.w, d.y / this.h, d.z / (d.z > 0 ? this.front : this.back)).normalize();
  }
}

function profile(knots, phi) {
  const a = Math.abs(phi);
  for (let i = 1; i < knots.length; i++) {
    const [a1, y1] = knots[i];
    if (a <= a1) {
      const [a0, y0] = knots[i - 1];
      return lerp(y0, y1, smoothstep((a - a0) / (a1 - a0)));
    }
  }
  return knots[knots.length - 1][1];
}

const HAIRLINE = [[0, 0.47], [0.55, 0.4], [0.95, 0.2], [1.35, 0.13], [1.75, 0.03], [2.3, -0.33], [Math.PI, -0.55]];
const CURLY_HAIRLINE = [[0, 0.43], [0.3, 0.42], [0.62, 0.33], [0.95, 0.27], [1.22, 0.12], [1.38, -0.12], [1.52, 0.1],
  [1.9, 0.08], [2.4, -0.22], [Math.PI, -0.42]];
const hairlineY = (phi) => profile(HAIRLINE, phi);
const curlyHairlineY = (phi) => profile(CURLY_HAIRLINE, phi);

function direction(phi, y) {
  const c = Math.sqrt(Math.max(0, 1 - y * y));
  return new THREE.Vector3(Math.sin(phi) * c, y, Math.cos(phi) * c);
}

function bunEntry(start) {
  return BUN_DIR.clone().addScaledVector(start.clone().sub(BUN_DIR), 0.16).normalize();
}

function hairStrand(head, phi, steps = 22) {
  const start = direction(phi, hairlineY(phi));
  const end = bunEntry(start);
  const points = [];
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const d = start.clone().lerp(end, t).normalize();
    points.push(head.point(d, hairInflate(phi, t)));
  }
  return points;
}

function hairInflate(phi, t) {
  const back = Math.max(0, -Math.cos(phi));
  const side = Math.abs(Math.sin(phi));
  return 1.028 + Math.sin(Math.PI * t) * (0.028 + back * 0.025 + side * 0.018);
}

function curlyInflate(phi, y) {
  const t = clamp01((y - curlyHairlineY(phi)) / 0.28);
  const up = Math.max(0, y);
  const side = Math.abs(Math.sin(phi)) * (1 - up);
  const temple = Math.abs(Math.sin(phi)) * Math.max(0, Math.sin(Math.PI * clamp01((y - 0.05) / 0.9)));
  const volume = 1.045 + 0.07 * temple - 0.025 * up * up - 0.02 * side;
  return 1.01 + (volume - 1.01) * smoothstep(t);
}

const TORSO_ROWS = [
  [0.046, 0.042, 1.38], [0.072, 0.05, 1.363], [0.106, 0.058, 1.343], [0.138, 0.064, 1.323], [0.16, 0.068, 1.302],
  [0.17, 0.072, 1.278], [0.166, 0.078, 1.248], [0.152, 0.086, 1.212], [0.142, 0.088, 1.17], [0.13, 0.08, 1.11],
  [0.121, 0.073, 1.04], [0.117, 0.07, 0.96],
];
const TORSO_ROWS_M = [
  [0.057, 0.05, 1.38], [0.088, 0.057, 1.364], [0.128, 0.063, 1.346], [0.164, 0.069, 1.327], [0.188, 0.073, 1.306],
  [0.198, 0.077, 1.281], [0.192, 0.081, 1.25], [0.177, 0.085, 1.212], [0.164, 0.085, 1.17], [0.152, 0.081, 1.11],
  [0.143, 0.077, 1.04], [0.139, 0.075, 0.96],
];

function torsoRow(rows, v) {
  const last = rows.length - 1;
  const f = v * last;
  const i = Math.min(last - 1, Math.floor(f));
  const t = f - i;
  const row = (k) => rows[Math.max(0, Math.min(last, k))];
  const [p0, p1, p2, p3] = [row(i - 1), row(i), row(i + 1), row(i + 2)];
  return p1.map((_, k) => 0.5 * (2 * p1[k] + (p2[k] - p0[k]) * t
    + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t
    + (3 * p1[k] - p0[k] - 3 * p2[k] + p3[k]) * t * t * t));
}

function torsoPoint(rows, chest, u, v) {
  const [w, d, y] = torsoRow(rows, v);
  const c = Math.cos(u), s = Math.sin(u);
  const x = Math.sign(c) * Math.pow(Math.abs(c), 0.88) * w;
  let z = Math.sign(s) * Math.pow(Math.abs(s), 0.9) * d;
  if (s > 0) {
    const [amount, cx, cy, sx, sy] = chest;
    for (const side of [-1, 1]) {
      const dx = (x - side * cx) / sx, dy = (y - cy) / sy;
      z += amount * Math.exp(-dx * dx - dy * dy) * s;
    }
  }
  return new THREE.Vector3(x, y, z - 0.012);
}

const VARIANTS = {
  f: {
    head: { cy: 1.503, h: 0.109, w: 0.077, front: 0.088, back: 0.097, jawTaper: 0.42, jawPow: 1.7, chinFrom: 0.55, chinTaper: 0.45, ridgeDepth: 0 },
    torso: TORSO_ROWS,
    chest: [0.026, 0.054, 1.19, 0.036, 0.045],
    neck: [0.043, 0.047],
    fabric: 1,
    anchors: PROCEDURAL_ANCHORS,
    eye: { halfWidth: EYE.halfWidth, arch: EYE.arch, rise: 0.0025, lashes: 3, wing: true },
    brow: { inner: 1.512, outer: 1.513, from: 0.012, to: 0.047, arch: 0.004, strokes: 1, alpha: [0.5, 0.85] },
    mouth: { halfWidth: MOUTH.halfWidth, lip: 1 },
    ear: [1.508, 1.476, 0.006],
    nose: [[0.0035, 1.474], [0.0015, 1.467], [-0.002, 1.4665]],
  },
  m: {
    head: { cy: 1.503, h: 0.111, w: 0.0805, front: 0.09, back: 0.1, jawTaper: 0.27, jawPow: 2.2, chinFrom: 0.6, chinTaper: 0.36, ridgeDepth: 0.0032 },
    torso: TORSO_ROWS_M,
    chest: [0.009, 0.062, 1.225, 0.05, 0.04],
    neck: [0.052, 0.056],
    fabric: 2,
    anchors: Object.freeze({ top: 1.655, eye: EYE.y, neck: 1.37, hips: 1.0, feet: 0.95, shoulder: 0.198, depth: 0 }),
    eye: { halfWidth: 0.015, arch: 0.0072, rise: 0.0012, lashes: 2, wing: false },
    brow: { inner: 1.5085, outer: 1.5095, from: 0.009, to: 0.05, arch: 0.0022, strokes: 3, alpha: [0.7, 0.9] },
    mouth: { halfWidth: 0.0145, lip: 0.45 },
    ear: [1.511, 1.473, 0.0068],
    nose: [[0.004, 1.476], [0.0018, 1.4672], [-0.0024, 1.4665]],
  },
};

function inBeard(p) {
  const ax = Math.abs(p.x);
  if (p.z < (p.y > 1.462 ? -0.004 : -0.022)) return false;
  const cheek = ax < 0.019 ? 1.4612 : 1.452 + (ax - 0.019) * 0.4;
  const top = ax > 0.068 && p.z < 0.035 ? 1.503 : cheek;
  if (p.y > top) return false;
  const mx = p.x / 0.0198, my = (p.y - 1.4392) / 0.0104;
  return mx * mx + my * my > 1;
}

function gridGeometry(cols, rows, fn, invert = false) {
  const positions = [];
  const index = [];
  const stride = cols + 1;
  for (let r = 0; r <= rows; r++) {
    for (let c = 0; c <= cols; c++) positions.push(...fn(c / cols, r / rows).toArray());
  }
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const a = r * stride + c, b = a + 1, e = a + stride, f = e + 1;
      if (invert) index.push(a, b, e, b, f, e);
      else index.push(a, e, b, b, e, f);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setIndex(index);
  geometry.computeVertexNormals();
  fixSeamNormals(geometry, cols, rows);
  return geometry;
}

function fixSeamNormals(geometry, cols, rows) {
  const n = geometry.attributes.normal;
  const v = new THREE.Vector3(), w = new THREE.Vector3();
  for (let r = 0; r <= rows; r++) {
    const a = r * (cols + 1), b = a + cols;
    v.fromBufferAttribute(n, a).add(w.fromBufferAttribute(n, b)).normalize();
    n.setXYZ(a, v.x, v.y, v.z);
    n.setXYZ(b, v.x, v.y, v.z);
  }
}

const SHELL_VERT =  `
varying vec3 vNormal;
varying vec3 vView;
varying vec3 vRest;
void main() {
  vec4 world = modelMatrix * vec4(position, 1.0);
  vRest = position;
  vNormal = normalize(mat3(modelMatrix) * normal);
  vView = cameraPosition - world.xyz;
  gl_Position = projectionMatrix * (modelViewMatrix * vec4(position, 1.0));
}`;

const SHELL_FRAG =  `
uniform float uFill;
uniform float uRim;
uniform float uFabric;
varying vec3 vNormal;
varying vec3 vView;
varying vec3 vRest;
void main() {
  vec3 n = normalize(vNormal);
  float facing = abs(dot(n, normalize(vView)));
  float rim = pow(1.0 - facing, 2.2);
  float key = max(dot(n, normalize(vec3(0.35, 0.6, 0.75))), 0.0);
  float light = uFill * (0.55 + 0.45 * key) + rim * uRim;
  if (uFabric > 1.5) {
    vec3 p = vRest;
    float crew = 1.352 - 0.014 * exp(-p.x * p.x / 0.0012) + step(p.z, 0.0) * 0.014;
    float cloth = 1.0 - smoothstep(-0.002, 0.002, p.y - crew);
    float edge = 0.026 + clamp(p.y - 1.16, 0.0, 0.2) * 0.3;
    float open = step(0.0, p.z) * (1.0 - smoothstep(-0.0015, 0.0015, abs(p.x) - edge));
    vec2 q = vec2(atan(p.x, p.z) * 0.15, p.y) * 30.0;
    vec2 f = abs(fract(q) - 0.5);
    vec2 w = fwidth(q);
    vec2 band = 1.0 - smoothstep(0.17 - w, 0.17 + w, f);
    vec2 thin = 1.0 - smoothstep(vec2(0.025), 0.025 + w * 1.2, abs(f - 0.36));
    float plaid = max(band.x, band.y) * 0.45 + band.x * band.y * 0.45 + max(thin.x, thin.y) * 0.5;
    float shirt = light * (0.6 + 1.4 * plaid) + max(thin.x, thin.y) * 0.3 * (0.5 + rim) + band.x * band.y * 0.12;
    float tee = light * 1.3 + 0.05;
    float hem = exp(-pow((p.y - crew) / 0.002, 2.0)) * 0.4 * max(open, step(p.z, 0.0) * 0.4);
    float placket = exp(-pow((abs(p.x) - edge) / 0.0018, 2.0)) * step(0.0, p.z) * cloth * 0.5;
    light = mix(light, mix(shirt, tee, open), cloth) + hem + placket;
  } else if (uFabric > 0.0) {
    vec3 p = vRest;
    float neckline = 1.262 - 0.032 * exp(-p.x * p.x / 0.0036) + step(p.z, 0.0) * 0.03;
    float top = 1.0 - smoothstep(-0.002, 0.002, p.y - neckline);
    float stripe = p.y * 110.0;
    float line = 1.0 - smoothstep(0.0, fwidth(stripe) * 1.2, abs(fract(stripe) - 0.5) - 0.42);
    float hem = exp(-pow((p.y - neckline) / 0.002, 2.0)) * 0.45;
    light = mix(light, light * 0.4 + line * 0.25 * (0.4 + rim), top) + hem;
  }
  gl_FragColor = vec4(vec3(light), 1.0);
}`;

const LINE_VERT =  `
attribute float aAlpha;
varying float vAlpha;
void main() {
  vAlpha = aAlpha;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const LINE_FRAG =  `
uniform float uIntensity;
varying float vAlpha;
void main() { gl_FragColor = vec4(vec3(vAlpha * uIntensity), 0.0); }`;

const POINTS_VERT =  `
attribute float aSeed;
uniform float uTime;
uniform float uSize;
varying float vLight;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = uSize / -mv.z;
  vLight = 0.3 + 0.7 * pow(0.5 + 0.5 * sin(uTime * (1.0 + aSeed * 2.0) + aSeed * 40.0), 4.0);
}`;

const POINTS_FRAG =  `
uniform float uIntensity;
varying float vLight;
void main() {
  float d = length(gl_PointCoord - 0.5);
  gl_FragColor = vec4(vec3(smoothstep(0.5, 0.1, d) * vLight * uIntensity), 0.0);
}`;

const SHELL_OFFSET = { polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 2 };
const DEPTH_OFFSET = { polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 6 };

function shellMaterial(fill, rim, fabric = 0) {
  const material = lightBlending(new THREE.ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: SHELL_FRAG,
    uniforms: { uFill: { value: fill }, uRim: { value: rim }, uFabric: { value: fabric } },
    ...SHELL_OFFSET,
  }));
  material.blendSrcAlpha = THREE.OneFactor;
  material.transparent = false;
  return material;
}

class Strands {
  constructor(maxPoints, intensity) {
    this.positions = new Float32Array(maxPoints * 6);
    this.alphas = new Float32Array(maxPoints * 2);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(this.positions, 3).setUsage(THREE.DynamicDrawUsage));
    geometry.setAttribute('aAlpha', new THREE.BufferAttribute(this.alphas, 1).setUsage(THREE.DynamicDrawUsage));
    this.uniforms = { uIntensity: { value: intensity } };
    this.object = new THREE.LineSegments(geometry, lightBlending(new THREE.ShaderMaterial({
      vertexShader: LINE_VERT, fragmentShader: LINE_FRAG, uniforms: this.uniforms,
    })));
    this.object.frustumCulled = false;
    this.object.renderOrder = 1;
    this.count = 0;
  }

  begin() { this.count = 0; }

  add(points, alphaStart = 1, alphaEnd = 1) {
    for (let i = 0; i < points.length - 1; i++) {
      if (this.count + 2 > this.alphas.length) return;
      const k = this.count;
      this.positions.set(points[i].toArray(), k * 3);
      this.positions.set(points[i + 1].toArray(), k * 3 + 3);
      this.alphas[k] = lerp(alphaStart, alphaEnd, i / (points.length - 1));
      this.alphas[k + 1] = lerp(alphaStart, alphaEnd, (i + 1) / (points.length - 1));
      this.count += 2;
    }
  }

  end() {
    const g = this.object.geometry;
    g.setDrawRange(0, this.count);
    g.attributes.position.needsUpdate = true;
    g.attributes.aAlpha.needsUpdate = true;
  }
}

function curve(fn, steps) {
  const out = [];
  for (let i = 0; i <= steps; i++) out.push(fn(i / steps));
  return out;
}

function bezier(p0, p1, p2, steps = 16) {
  return curve((t) => p0.clone().multiplyScalar((1 - t) ** 2).addScaledVector(p1, 2 * (1 - t) * t).addScaledVector(p2, t * t), steps);
}

function pointCloud(sample, count) {
  const positions = new Float32Array(count * 3);
  const seeds = new Float32Array(count);
  for (let i = 0; i < count; i++) {
    positions.set(sample().toArray(), i * 3);
    seeds[i] = Math.random();
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 1));
  return geometry;
}

function tangentFrame(normal) {
  const t1 = Math.abs(normal.y) > 0.95 ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 1, 0).cross(normal).normalize();
  return [t1, new THREE.Vector3().crossVectors(normal, t1).normalize()];
}

function curl(base, normal, radius, turns, phase, steps, lift) {
  const [t1, t2] = tangentFrame(normal);
  return curve((s) => {
    const a = phase + s * Math.PI * 2 * turns;
    const r = radius * (0.65 + 0.35 * Math.sin(Math.PI * s));
    return base.clone()
      .addScaledVector(t1, Math.cos(a) * r)
      .addScaledVector(t2, Math.sin(a) * r * 1.2 - radius * 0.3 * s)
      .addScaledVector(normal, lift + radius * 0.55 * Math.sin(Math.PI * s));
  }, steps);
}

export class ProceduralAvatar {
  constructor(variant = 'f', label = variant === 'm' ? 'procedural-m' : 'procedural') {
    this.variant = VARIANTS[variant] ? variant : 'f';
    this.spec = VARIANTS[this.variant];
    this.shape = new HeadShape(this.spec.head);
    this.label = label;
    this.object3d = new THREE.Group();
    this.body = new THREE.Group();
    this.body.position.set(0, 0.98, 0);
    this.object3d.add(this.body);
    this.bodyContent = new THREE.Group();
    this.bodyContent.position.set(0, -0.98, 0);
    this.body.add(this.bodyContent);
    this.head = new THREE.Group();
    this.head.position.copy(PIVOT);
    this.bodyContent.add(this.head);
    this.headContent = new THREE.Group();
    this.headContent.position.copy(PIVOT).negate();
    this.head.add(this.headContent);

    this.time = 0;
    this.materials = [];
    this.depthMaterial = this.#track(new THREE.MeshBasicMaterial({ colorWrite: false, ...DEPTH_OFFSET }));
    this.#buildBody();
    this.#buildHead();
    if (this.variant === 'm') {
      this.#buildCurlyHair();
      this.#buildBeard();
    } else {
      this.#buildHair();
    }
    this.face = new Strands(900, 1.4);
    this.headContent.add(this.face.object);
    this.#track(this.face.object.material);
    if (this.variant === 'f') {
      this.loose = new Strands(200, 1.4);
      this.headContent.add(this.loose.object);
      this.#track(this.loose.object.material);
    }
    this.anchors = this.spec.anchors;
  }

  #track(material) {
    this.materials.push(material);
    return material;
  }

  #addShell(parent, geometry, material) {
    const depth = new THREE.Mesh(geometry, this.depthMaterial);
    depth.renderOrder = -1;
    parent.add(depth, new THREE.Mesh(geometry, this.#track(material)));
  }

  #buildBody() {
    const { torso, chest, neck, fabric } = this.spec;
    const torsoAt = (u, v) => torsoPoint(torso, chest, u, v);
    this.#addShell(this.bodyContent, gridGeometry(96, 48, (u, v) => torsoAt(u * Math.PI * 2, v), true), shellMaterial(0.09, 0.85, fabric));
    this.#addShell(this.bodyContent, gridGeometry(48, 12, (u, v) => {
      const a = u * Math.PI * 2;
      const r = lerp(neck[0], neck[1], v);
      return new THREE.Vector3(Math.cos(a) * r, lerp(1.43, 1.36, v), Math.sin(a) * r * 0.9 - 0.01 + v * 0.004);
    }, true), shellMaterial(0.09, 0.8));

    const lines = new Strands(600, 0.55);
    lines.begin();
    for (const side of [-1, 1]) {
      lines.add(curve((t) => torsoAt(Math.PI / 2 - side * lerp(0.12, 0.95, t), 0.2 + 0.05 * Math.sin(t * Math.PI)).add(new THREE.Vector3(0, 0, 0.003)), 16), 0.9, 0.2);
    }
    for (let k = 0; k < 6; k++) {
      const v = 0.42 + k * 0.1;
      lines.add(curve((t) => torsoAt(lerp(0.15, Math.PI - 0.15, t), v).multiply(new THREE.Vector3(1.006, 1, 1.006)), 48), 0.35, 0.35);
    }
    lines.end();
    this.bodyContent.add(lines.object);
    this.#track(lines.object.material);

    this.pointUniforms = { uTime: { value: 0 }, uSize: { value: 2.5 }, uIntensity: { value: 0.7 } };
    const points = new THREE.Points(pointCloud(
      () => torsoAt(Math.random() * Math.PI * 2, 0.3 + Math.random() * 0.7).multiplyScalar(1.004),
      1400,
    ), this.#track(lightBlending(new THREE.ShaderMaterial({
      vertexShader: POINTS_VERT, fragmentShader: POINTS_FRAG, uniforms: this.pointUniforms,
    }))));
    points.renderOrder = 1;
    this.bodyContent.add(points);
  }

  #buildHead() {
    const head = this.shape;
    const skull = gridGeometry(72, 54, (u, v) => {
      const phi = u * Math.PI * 2;
      const y = Math.cos(v * Math.PI);
      return head.point(direction(phi, y));
    });
    this.#addShell(this.headContent, skull, shellMaterial(0.11, 0.9));
  }

  #buildHair() {
    const head = this.shape;
    const cap = gridGeometry(96, 20, (u, v) => {
      const phi = (u - 0.5) * Math.PI * 2;
      const start = direction(phi, hairlineY(phi));
      return head.point(start.clone().lerp(bunEntry(start), v).normalize(), hairInflate(phi, v) - 0.004);
    }, true);
    this.#addShell(this.headContent, cap, shellMaterial(0.05, 0.7));

    const hair = new Strands(4800, 0.9);
    hair.begin();
    for (let i = 0; i < 110; i++) {
      const phi = -Math.PI + (i + 0.5) * (Math.PI * 2 / 110) + Math.sin(i * 7.31) * 0.02;
      hair.add(hairStrand(head, phi), 0.6, 1.0);
    }
    const centre = head.point(BUN_DIR).addScaledVector(BUN_DIR, 0.03);
    const e1 = new THREE.Vector3(1, 0, 0);
    const e2 = new THREE.Vector3().crossVectors(BUN_DIR, e1).normalize();
    const R = 0.026, r = 0.018;
    for (let k = 0; k < 14; k++) {
      const phase = (k / 14) * Math.PI * 2;
      hair.add(curve((t) => {
        const u = t * Math.PI * 2 * 1.25 + phase * 0.3;
        const w = u * 2.4 + phase;
        return centre.clone()
          .addScaledVector(e1, (R + r * Math.cos(w)) * Math.cos(u))
          .addScaledVector(e2, (R + r * Math.cos(w)) * Math.sin(u))
          .addScaledVector(BUN_DIR, r * Math.sin(w) * 0.9);
      }, 60), 0.9, 0.9);
    }
    for (let k = 0; k < 22; k++) {
      const s = k / 21;
      const phi = lerp(-0.8, 0.8, s);
      const root = head.point(direction(phi * 0.75, 0.74), 1.06);
      const side = root.x > 0.008 ? 1 : -1;
      const tipX = root.x * 1.2 + side * (0.008 + 0.006 * Math.abs(Math.sin(k * 2.3)));
      const tip = head.face(tipX, 1.546 - 0.01 * Math.abs(Math.cos(k * 1.7)) - (1 - Math.abs(root.x) / 0.06) * 0.007, 0.009);
      const mid = root.clone().lerp(tip, 0.5).add(new THREE.Vector3(side * 0.004, 0.006, 0.018));
      hair.add(bezier(root, mid, tip), 1.0, 0.3);
      const offset = new THREE.Vector3(0.0016, 0.0005, 0.001);
      hair.add(bezier(root.clone().add(offset), mid.clone().add(offset), tip.clone().add(offset).setY(tip.y + 0.003)), 0.7, 0.15);
    }
    hair.end();
    this.headContent.add(hair.object);
    this.#track(hair.object.material);

    const uniforms = { uTime: this.pointUniforms.uTime, uSize: this.pointUniforms.uSize, uIntensity: { value: 0.8 } };
    const sparkle = new THREE.Points(pointCloud(() => {
      const phi = (Math.random() - 0.5) * Math.PI * 2;
      const t = Math.random();
      const start = direction(phi, hairlineY(phi));
      return head.point(start.lerp(BUN_DIR, t).normalize(), hairInflate(phi, t));
    }, 700), this.#track(lightBlending(new THREE.ShaderMaterial({
      vertexShader: POINTS_VERT, fragmentShader: POINTS_FRAG, uniforms,
    }))));
    sparkle.renderOrder = 1;
    this.headContent.add(sparkle);
  }

  #buildCurlyHair() {
    const head = this.shape;
    const rand = seeded(11);
    const cap = gridGeometry(96, 24, (u, v) => {
      const phi = (u - 0.5) * Math.PI * 2;
      const y = lerp(curlyHairlineY(phi), 1, v);
      return head.point(direction(phi, y), curlyInflate(phi, y) - 0.004);
    }, true);
    this.#addShell(this.headContent, cap, shellMaterial(0.045, 0.65));

    const hair = new Strands(9000, 0.75);
    hair.begin();
    const addCurl = (phi, y, radius, alpha) => {
      const d = direction(phi, y);
      const base = head.point(d, curlyInflate(phi, y));
      hair.add(curl(base, head.normal(d), radius, rand(0.55, 0.95), rand(0, Math.PI * 2), 8, 0.0008), alpha * 0.4, alpha);
    };
    for (let placed = 0, tries = 0; placed < 880 && tries < 6000; tries++) {
      const phi = rand(-Math.PI, Math.PI);
      const y = rand(-0.5, 1);
      if (y < curlyHairlineY(phi) + 0.03) continue;
      addCurl(phi, y, rand(0.0026, 0.0042) * (y > 0.5 ? 1.12 : 1), rand(0.7, 1));
      placed++;
    }
    for (let k = 0; k < 56; k++) {
      const phi = lerp(-1.2, 1.2, k / 55) + rand(-0.03, 0.03);
      addCurl(phi, curlyHairlineY(phi) + rand(-0.025, 0.04), rand(0.0024, 0.0036), rand(0.6, 0.9));
    }
    hair.end();
    this.headContent.add(hair.object);
    this.#track(hair.object.material);

    const uniforms = { uTime: this.pointUniforms.uTime, uSize: this.pointUniforms.uSize, uIntensity: { value: 0.6 } };
    const sparkle = new THREE.Points(pointCloud(() => {
      const phi = rand(-Math.PI, Math.PI);
      const y = lerp(curlyHairlineY(phi), 1, Math.sqrt(rand()));
      return head.point(direction(phi, y), curlyInflate(phi, y) + 0.01);
    }, 500), this.#track(lightBlending(new THREE.ShaderMaterial({
      vertexShader: POINTS_VERT, fragmentShader: POINTS_FRAG, uniforms,
    }))));
    sparkle.renderOrder = 1;
    this.headContent.add(sparkle);
  }

  #buildBeard() {
    const head = this.shape;
    const rand = seeded(23);
    const beard = new Strands(6000, 0.55);
    beard.begin();
    for (let placed = 0, tries = 0; placed < 900 && tries < 14000; tries++) {
      const phi = rand(-1.75, 1.75);
      const y = rand(-1, 0.1);
      const d = direction(phi, y);
      const base = head.point(d, 1.006);
      if (!inBeard(base)) continue;
      const near = Math.hypot(base.x / 0.03, (base.y - MOUTH.y) / 0.02) < 1.3;
      const radius = rand(0.0011, 0.0019) * (near ? 0.8 : 1);
      beard.add(curl(base, head.normal(d), radius, rand(0.5, 0.9), rand(0, Math.PI * 2), 6, 0.0006), 0.3, rand(0.55, 0.95));
      placed++;
    }
    beard.end();
    this.headContent.add(beard.object);
    this.#track(beard.object.material);
  }

  #at(x, y, lift) {
    return this.shape.face(x, y, lift);
  }

  #drawEye(side, open, gaze, e) {
    const spec = this.spec.eye;
    const cx = side * EYE.x;
    const inner = cx - side * spec.halfWidth;
    const outer = cx + side * spec.halfWidth;
    const yInner = EYE.y - 0.001;
    const yOuter = EYE.y + spec.rise;
    const smile = e.happy * 0.7 + e.relaxed * 0.25;
    const arc = (t) => Math.sin(Math.PI * t);
    const upperY = (t) => lerp(yInner, yOuter, t) + lerp(-arc(t) * 0.0018, Math.pow(arc(t), 0.75) * spec.arch, open);
    const lowerY = (t) => lerp(yInner, yOuter, t) - arc(t) * 0.0032 * (1 - smile) + smile * 0.0022 * arc(t);
    const at = (t, y) => this.#at(lerp(inner, outer, t), y);
    for (let k = 0; k < spec.lashes; k++) this.face.add(curve((t) => at(t, upperY(t) + k * 0.0005), 18), 1.0 - k * 0.25, 0.9);
    this.face.add(curve((t) => { const s = lerp(0.18, 0.88, t); return at(s, upperY(s) + 0.0032 * open); }, 12), 0.12, 0.3);
    this.face.add(curve((t) => { const s = lerp(0.2, 0.92, t); return at(s, lowerY(s)); }, 12), 0.15, 0.55);
    if (spec.wing) this.face.add([at(1, upperY(1)), this.#at(outer + side * 0.0045, yOuter + 0.0032)], 0.9, 0.2);
    if (open > 0.15) {
      const ix = cx + (gaze.yaw / 30) * 0.004;
      const iy = EYE.y + 0.0006 + (gaze.pitch / 30) * 0.003;
      const visible = (x, y) => {
        const t = (x - inner) / (outer - inner);
        return t > 0 && t < 1 && y < upperY(t) - 0.0004 && y > lowerY(t) + 0.0002;
      };
      this.#clippedCircle(ix, iy, 0.0068, visible, 0.85);
      this.#clippedCircle(ix, iy, 0.0029, visible, 1.0);
      this.#clippedCircle(ix, iy, 0.0015, visible, 0.8);
      const gx = ix - side * 0.0024, gy = iy + 0.0021;
      if (visible(gx, gy)) this.face.add([this.#at(gx, gy, 0.0025), this.#at(gx + 0.0011, gy + 0.0007, 0.0025)], 1.0, 1.0);
    }
  }

  #clippedCircle(cx, cy, r, visible, alpha) {
    let run = [];
    for (let i = 0; i <= 40; i++) {
      const a = (i / 40) * Math.PI * 2;
      const x = cx + Math.cos(a) * r, y = cy + Math.sin(a) * r;
      if (visible(x, y)) {
        run.push(this.#at(x, y, 0.002));
        continue;
      }
      if (run.length > 1) this.face.add(run, alpha, alpha);
      run = [];
    }
    if (run.length > 1) this.face.add(run, alpha, alpha);
  }

  #drawBrow(side, e) {
    const b = this.spec.brow;
    const lift = e.surprised * 0.004 + e.sad * 0.002;
    const innerY = b.inner + e.sad * 0.004 - e.angry * 0.004 + lift;
    const outerY = b.outer + e.surprised * 0.003 - e.sad * 0.002;
    for (let k = 0; k < b.strokes; k++) {
      const dy = (k - (b.strokes - 1) / 2) * 0.0008;
      const fade = 1 - k * 0.2;
      this.face.add(curve((t) => this.#at(side * lerp(b.from, b.to, t), lerp(innerY, outerY, t) + dy * (1 - 0.6 * t) + Math.sin(Math.PI * t) * b.arch), 14),
        b.alpha[0] * fade, b.alpha[1] * fade);
    }
  }

  #drawMouth(lips, e) {
    const v = lips.visemes;
    const m = this.spec.mouth;
    const width = m.halfWidth * (1 + 0.16 * v.ee + 0.1 * v.ih - 0.32 * v.ou - 0.18 * v.oh + 0.12 * e.happy);
    const opening = 0.016 * v.aa + 0.012 * v.oh + 0.007 * v.ou + 0.005 * v.ee + 0.006 * v.ih + 0.006 * e.surprised;
    const round = Math.min(1, (v.ou + v.oh) / (lips.open + 0.05));
    const corner = 0.0022 * (e.happy + e.relaxed * 0.6) - 0.0022 * e.sad - 0.001 * e.angry;
    const y = MOUTH.y;
    const shape = (u) => Math.pow(1 - u * u, lerp(0.9, 0.5, round));
    const upper = (t) => {
      const u = t * 2 - 1;
      const bow = 0.0009 * (1 - u * u) - 0.0007 * Math.exp(-((u / 0.14) ** 2));
      return this.#at(u * width, y + bow + opening * 0.25 * shape(u) + corner * u * u);
    };
    const lower = (t) => {
      const u = t * 2 - 1;
      return this.#at(u * width * 0.96, y - opening * 0.75 * shape(u) - 0.0006 * (1 - u * u) + corner * u * u);
    };
    this.face.add(curve(upper, 20), 0.85, 0.85);
    if (opening > 0.0015) this.face.add(curve(lower, 20), 0.75, 0.75);
    const lipY = y - opening * 0.75 - 0.0038;
    this.face.add(curve((t) => this.#at(lerp(-0.6, 0.6, t) * width, lipY - Math.sin(Math.PI * t) * 0.0008), 10), 0.1 * m.lip, 0.1 * m.lip);
    this.face.add(curve((t) => this.#at(lerp(-0.25, 0.25, t) * width, lipY - 0.0005 - Math.sin(Math.PI * t) * 0.0005), 6), 0.35 * m.lip, 0.35 * m.lip);
  }

  #drawFace(pose, lips) {
    const e = pose.emotion;
    const open = Math.max(0, Math.min(1.2, (1 - pose.blink) * (1 - e.happy * 0.55 - e.relaxed * 0.12) + e.surprised * 0.2));
    const [earTop, earBottom, earBulge] = this.spec.ear;
    this.face.begin();
    for (const side of [-1, 1]) {
      this.#drawEye(side, open, pose.gaze, e);
      this.#drawBrow(side, e);
      this.face.add(curve((t) => new THREE.Vector3(side * (this.shape.w - 0.001 + Math.sin(Math.PI * t) * earBulge), lerp(earTop, earBottom, t), -0.006 - Math.sin(Math.PI * t) * 0.004), 10), 0.6, 0.3);
    }
    this.face.add(this.spec.nose.map(([x, y]) => this.#at(x, y, 0.002)), 0.15, 0.6);
    this.#drawMouth(lips, e);
    this.face.end();
  }

  #drawLooseStrands(pose) {
    const t = this.time;
    this.loose.begin();
    for (const side of [-1, 1]) {
      for (let k = 0; k < 2; k++) {
        const sway = Math.sin(t * 1.3 + k * 1.7 + side) * 0.002 - pose.head.roll * 0.03 * side - pose.head.yaw * 0.01;
        const x = side * (0.064 + k * 0.006);
        const root = this.#at(x - side * 0.004, 1.545 - k * 0.006, 0.012);
        const c1 = new THREE.Vector3(side * (0.079 + k * 0.004) + sway * 0.5, 1.49, 0.036 - k * 0.006);
        const c2 = new THREE.Vector3(side * (0.06 + k * 0.006) + sway, 1.43, 0.05 - k * 0.006);
        const tip = new THREE.Vector3(side * (0.07 + k * 0.004) + sway * 1.4, 1.385 + k * 0.012, 0.042 - k * 0.008);
        this.loose.add(curve((s) => {
          const a = (1 - s) ** 3, b = 3 * (1 - s) ** 2 * s, c = 3 * (1 - s) * s * s, d = s ** 3;
          return root.clone().multiplyScalar(a).addScaledVector(c1, b).addScaledVector(c2, c).addScaledVector(tip, d);
        }, 24), 1.0, 0.15);
      }
    }
    this.loose.end();
  }

  update(dt, pose, lips) {
    this.time += dt;
    this.pointUniforms.uTime.value = this.time;
    this.body.rotation.set(pose.lean * 0.6, pose.sway * 0.02, pose.sway * 0.012);
    this.bodyContent.scale.set(1 + pose.breath * 0.004, 1, 1 + pose.breath * 0.012);
    this.bodyContent.position.y = -0.98 + pose.breath * 0.0012;
    this.head.rotation.set(pose.head.pitch, pose.head.yaw, pose.head.roll);
    this.#drawFace(pose, lips);
    if (this.loose) this.#drawLooseStrands(pose);
  }

  setPixelScale(focalPx) {
    this.pointUniforms.uSize.value = 0.0035 * focalPx;
  }

  dispose() {
    this.object3d.removeFromParent();
    this.object3d.traverse((obj) => obj.geometry?.dispose());
    for (const m of this.materials) m.dispose();
  }
}
