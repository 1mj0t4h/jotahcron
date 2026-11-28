import * as THREE from '../../vendor/holo-deps.js';

const GRID = 128;
const FILL = 0.35;
const EDGE = 3.2;
const DARK_FLOOR = 0.16;

function sourceSize(source) {
  const w = source.naturalWidth || source.videoWidth || source.width || 0;
  const h = source.naturalHeight || source.videoHeight || source.height || 0;
  return [w, h];
}

export function fitToSquare(source, size) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d', { willReadFrequently: size <= GRID });
  const [w, h] = sourceSize(source);
  if (w > 0 && h > 0) {
    const k = (size / Math.max(w, h)) * 0.96;
    ctx.drawImage(source, (size - w * k) / 2, (size - h * k) / 2, w * k, h * k);
  }
  return canvas;
}

const HILBERT = (() => {
  const order = new Uint32Array(GRID * GRID);
  for (let d = 0; d < GRID * GRID; d++) {
    let x = 0;
    let y = 0;
    let t = d;
    for (let s = 1; s < GRID; s *= 2) {
      const rx = 1 & (t >> 1);
      const ry = 1 & (t ^ rx);
      if (ry === 0) {
        if (rx === 1) {
          x = s - 1 - x;
          y = s - 1 - y;
        }
        [x, y] = [y, x];
      }
      x += s * rx;
      y += s * ry;
      t >>= 2;
    }
    order[d] = y * GRID + x;
  }
  return order;
})();

function lifted(r, g, b) {
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  const lift = Math.max(0, DARK_FLOOR - lum);
  return [Math.min(1, r + lift), Math.min(1, g + lift), Math.min(1, b + lift)];
}

export function sampleDrawing(source, count, seed = 1) {
  const canvas = fitToSquare(source, GRID);
  const { data } = canvas.getContext('2d').getImageData(0, 0, GRID, GRID);
  const n = GRID * GRID;
  const alpha = new Float32Array(n);
  const tone = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const a = data[i * 4 + 3] / 255;
    alpha[i] = a;
    tone[i] = a * (0.2126 * data[i * 4] + 0.7152 * data[i * 4 + 1] + 0.0722 * data[i * 4 + 2]) / 255;
  }
  const weights = new Float32Array(n);
  const edges = new Float32Array(n);
  let total = 0;
  let covered = 0;
  for (let y = 1; y < GRID - 1; y++) {
    for (let x = 1; x < GRID - 1; x++) {
      const i = y * GRID + x;
      if (alpha[i] < 0.3) continue;
      covered++;
      const sob = (f) => {
        const gx = f[i - GRID + 1] + 2 * f[i + 1] + f[i + GRID + 1] - f[i - GRID - 1] - 2 * f[i - 1] - f[i + GRID - 1];
        const gy = f[i + GRID - 1] + 2 * f[i + GRID] + f[i + GRID + 1] - f[i - GRID - 1] - 2 * f[i - GRID] - f[i - GRID + 1];
        return Math.hypot(gx, gy) / 4;
      };
      const edge = Math.min(1, sob(alpha) * 1.2 + sob(tone) * 2.5);
      edges[i] = edge;
      weights[i] = alpha[i] * (FILL + EDGE * edge);
      total += weights[i];
    }
  }
  if (!covered || total <= 0) return null;

  let state = (seed * 2654435761) >>> 0 || 1;
  const random = () => {
    state ^= state << 13; state >>>= 0;
    state ^= state >>> 17;
    state ^= state << 5; state >>>= 0;
    return state / 4294967296;
  };
  const positions = new Float32Array(count * 3);
  const colours = new Float32Array(count * 3);
  const sizes = new Float32Array(count);
  const step = total / count;
  let next = random() * step;
  let acc = 0;
  let k = 0;
  for (let h = 0; h < n && k < count; h++) {
    const i = HILBERT[h];
    if (weights[i] <= 0) continue;
    acc += weights[i];
    while (acc > next && k < count) {
      const x = (i % GRID) + random() - 0.5;
      const y = Math.floor(i / GRID) + random() - 0.5;
      positions[k * 3] = (x - GRID / 2) / (GRID / 2);
      positions[k * 3 + 1] = (GRID / 2 - y) / (GRID / 2);
      positions[k * 3 + 2] = (random() - 0.5) * 0.04;
      const [r, g, b] = lifted(data[i * 4] / 255, data[i * 4 + 1] / 255, data[i * 4 + 2] / 255);
      colours.set([r ** 2.2, g ** 2.2, b ** 2.2], k * 3);
      sizes[k] = 1.15 - 0.4 * edges[i];
      k++;
      next += step;
    }
  }
  for (; k < count; k++) {
    positions.copyWithin(k * 3, 0, 3);
    colours.copyWithin(k * 3, 0, 3);
    sizes[k] = sizes[0];
  }
  return { count, positions, colours, sizes, spacing: Math.sqrt(covered / count) / (GRID / 2) };
}

const CLOUD_COUNT = 2200;
const CARD_SIZE = 512;

const CARD_VERT =  `
uniform float uScale;
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position.xy * uScale, position.z, 1.0);
}`;

const CARD_FRAG =  `
uniform sampler2D uMap;
uniform float uAlpha;
varying vec2 vUv;
void main() {
  vec4 c = texture2D(uMap, vUv);
  float a = c.a * uAlpha;
  if (a < 0.002) discard;
  vec3 col = c.rgb / max(c.a, 1e-4);
  col += max(0.0,${DARK_FLOOR.toFixed(3)} - dot(col, vec3(0.2126, 0.7152, 0.0722)));
  gl_FragColor = vec4(pow(col, vec3(2.2)) * a, a);
}`;

const CLOUD_VERT =  `
attribute vec3 aTarget;
attribute vec3 aTint;
attribute float aTSize;
attribute float aPhase;
uniform float uMorph;
uniform float uPixels;
uniform float uUnit;
uniform float uVoice;
uniform float uTime;
varying vec3 vColor;
varying float vLight;
void main() {
  float delay = fract(aPhase * 3.7) * 0.4;
  float m = smoothstep(delay, delay + 0.6, uMorph);
  vec3 t = aTarget;
  t.xy *= 1.0 + uVoice * (0.015 + 0.035 * fract(aPhase * 7.31));
  vec2 side = vec2(-(t.y - position.y), t.x - position.x) * 0.3 * (fract(aPhase * 5.3) - 0.5);
  vec3 p = mix(position, t, m) + vec3(side * sin(m * 3.14159265), 0.0);
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  float twinkle = 0.9 + 0.1 * sin(uTime * (1.0 + 2.0 * aPhase) + aPhase * 6.2831853);
  vColor = aTint;
  vLight = smoothstep(0.0, 0.35, m) * twinkle;
  gl_PointSize = max(1.5, mix(0.6, 1.0, m) * aTSize * uUnit * uPixels / -mv.z);
  gl_Position = projectionMatrix * mv;
}`;

const CLOUD_FRAG =  `
uniform float uAlpha;
varying vec3 vColor;
varying float vLight;
void main() {
  float r = length(gl_PointCoord - 0.5) * 2.0;
  float light = (smoothstep(1.0, 0.45, r) + exp(-r * r * 3.0) * 0.25) * vLight * uAlpha;
  if (light < 0.004) discard;
  gl_FragColor = vec4(vColor * light, light);
}`;

const smoothstep = (a, b, x) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

export class DrawingLayer {
  constructor() {
    this.object3d = new THREE.Group();
    this.object3d.visible = false;
    this.cardCanvas = document.createElement('canvas');
    this.cardCanvas.width = this.cardCanvas.height = CARD_SIZE;
    this.texture = new THREE.CanvasTexture(this.cardCanvas);
    this.texture.premultiplyAlpha = true;
    this.texture.colorSpace = THREE.NoColorSpace;
    this.texture.minFilter = THREE.LinearMipmapLinearFilter;
    this.texture.generateMipmaps = true;
    this.cardUniforms = { uMap: { value: this.texture }, uAlpha: { value: 0 }, uScale: { value: 1 } };
    this.card = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
      vertexShader: CARD_VERT, fragmentShader: CARD_FRAG, uniforms: this.cardUniforms,
      transparent: true, depthTest: false, depthWrite: false,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation,
      blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
      blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
    }));
    this.card.frustumCulled = false;
    this.card.renderOrder = 20;

    const geometry = new THREE.BufferGeometry();
    const attr = (name, size) => geometry.setAttribute(name, new THREE.BufferAttribute(new Float32Array(CLOUD_COUNT * size), size));
    attr('position', 3);
    attr('aTarget', 3);
    attr('aTint', 3);
    attr('aTSize', 1);
    const phases = new Float32Array(CLOUD_COUNT);
    let seed = 1125;
    for (let i = 0; i < CLOUD_COUNT; i++) {
      seed = (seed * 16807) % 2147483647;
      phases[i] = (seed - 1) / 2147483646;
    }
    geometry.setAttribute('aPhase', new THREE.BufferAttribute(phases, 1));
    this.cloudUniforms = {
      uMorph: { value: 0 }, uPixels: { value: 500 }, uUnit: { value: 0.1 }, uVoice: { value: 0 }, uTime: { value: 0 },
      uAlpha: { value: 1 },
    };
    this.cloud = new THREE.Points(geometry, new THREE.ShaderMaterial({
      vertexShader: CLOUD_VERT, fragmentShader: CLOUD_FRAG, uniforms: this.cloudUniforms,
      transparent: true, depthTest: false, depthWrite: false,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation,
      blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor,
    }));
    this.cloud.frustumCulled = false;
    this.cloud.renderOrder = 21;
    const buffer = new THREE.Vector2();
    this.cloud.onBeforeRender = (renderer, scene, camera) => {
      const target = renderer.getRenderTarget();
      const height = target ? target.height : renderer.getDrawingBufferSize(buffer).y;
      this.cloudUniforms.uPixels.value = camera.projectionMatrix.elements[5] * height * 0.5;
    };
    this.object3d.add(this.card, this.cloud);
  }

  setDrawing(source, sample) {
    const ctx = this.cardCanvas.getContext('2d');
    ctx.clearRect(0, 0, CARD_SIZE, CARD_SIZE);
    ctx.drawImage(fitToSquare(source, CARD_SIZE), 0, 0);
    this.texture.needsUpdate = true;
    const g = this.cloud.geometry;
    const start = g.attributes.position.array;
    const target = g.attributes.aTarget.array;
    const tint = g.attributes.aTint.array;
    const size = g.attributes.aTSize.array;
    let seed = 7;
    const random = () => {
      seed = (seed * 16807) % 2147483647;
      return (seed - 1) / 2147483646;
    };
    const order = [...Array(CLOUD_COUNT).keys()].sort((a, b) => sample.positions[b * 3 + 1] - sample.positions[a * 3 + 1]);
    const starts = [];
    for (let i = 0; i < CLOUD_COUNT; i++) {
      const angle = random() * Math.PI * 2;
      const r = Math.sqrt(random());
      starts.push([Math.cos(angle) * r * 0.55, Math.sin(angle) * r * 0.85 - 0.05, (random() - 0.5) * 0.1]);
    }
    starts.sort((a, b) => b[1] - a[1]);
    const dot = sample.spacing * 1.7;
    for (let j = 0; j < CLOUD_COUNT; j++) {
      const i = order[j];
      start.set(starts[j], j * 3);
      target.set(sample.positions.subarray(i * 3, i * 3 + 3), j * 3);
      tint.set(sample.colours.subarray(i * 3, i * 3 + 3), j * 3);
      size[j] = dot * sample.sizes[i];
    }
    for (const name of ['position', 'aTarget', 'aTint', 'aTSize']) g.attributes[name].needsUpdate = true;
  }

  place(centre, height) {
    this.object3d.position.copy(centre);
    this.object3d.scale.setScalar(height / 2);
    this.cloudUniforms.uUnit.value = height / 2;
  }

  setMorph(m, voice = 0, time = 0) {
    this.object3d.visible = m > 0.001;
    const card = smoothstep(0.7, 1, m);
    this.cardUniforms.uAlpha.value = card;
    this.cardUniforms.uScale.value = 0.94 + 0.06 * card + voice * 0.025;
    this.cloudUniforms.uMorph.value = Math.min(1, m / 0.85);
    this.cloudUniforms.uAlpha.value = 1 - card;
    this.cloudUniforms.uVoice.value = voice;
    this.cloudUniforms.uTime.value = time;
  }

  static get count() {
    return CLOUD_COUNT;
  }

  dispose() {
    this.object3d.removeFromParent();
    this.texture.dispose();
    this.card.geometry.dispose();
    this.card.material.dispose();
    this.cloud.geometry.dispose();
    this.cloud.material.dispose();
  }
}
