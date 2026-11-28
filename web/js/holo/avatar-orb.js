import * as THREE from '../../vendor/holo-deps.js';

const RADIUS = 0.15;
const CENTRE_Y = 1.45;
const CORONA = 3.0;

const LAYOUT = {
  face: { size: 0.58, centre: 0.55, ring: 0.12 },
  bust: { size: 0.44, centre: 0.57, ring: 0.13 },
  half: { size: 0.36, centre: 0.59, ring: 0.13 },
  full: { size: 0.3, centre: 0.61, ring: 0.13 },
};
const MIN_HALF_WIDTH = 1.9;
const RING_RADIUS = 1.6;

export const ORB_ANCHORS = Object.freeze({
  top: CENTRE_Y + RADIUS * 1.8, eye: CENTRE_Y, neck: CENTRE_Y - RADIUS * 1.3, hips: CENTRE_Y - RADIUS * 3,
  feet: CENTRE_Y - RADIUS * 3, shoulder: RADIUS * 1.5, depth: 0,
});

const STATE_LOOK = {
  idle: { flow: 1, size: 1, bright: 1, glow: 1 },
  listening: { flow: 1.35, size: 1.035, bright: 1.1, glow: 1.2 },
  thinking: { flow: 4, size: 1, bright: 0.97, glow: 1.05 },
  speaking: { flow: 1.6, size: 1.01, bright: 1, glow: 1.08 },
};
const TURN_RATE = 0.04;

const LAYERS = [
  { name: 'A', axis: [0.18, 1, 0.08], turn: 1, drift: 2.6, lap: 70 },
  { name: 'B', axis: [-0.12, 1, 0.2], turn: 0.8, drift: 1.8, lap: 110 },
  { name: 'C', axis: [0.5, 1, -0.3], turn: 0.55, drift: 1.2, lap: 160 },
].map((l) => ({ ...l, axis: new THREE.Vector3(...l.axis).normalize() }));

const COLOURS = {
  uDeep: [0.02, 0.08, 0.38], uBlue: [0.1, 0.36, 0.98], uPale: [0.52, 0.78, 1.0], uWhite: [0.9, 0.96, 1.0],
  uRimColor: [0.45, 0.72, 1.0], uNear: [0.6, 0.82, 1.0], uFar: [0.08, 0.28, 0.95],
};

const NOISE =  `
vec3 orbHash(vec3 p) {
  p = fract(p * vec3(0.1031, 0.1030, 0.0973));
  p += dot(p, p.yxz + 33.33);
  return fract((p.xxy + p.yxx) * p.zyx) * 2.0 - 1.0;
}
float snoise(vec3 p) {
  vec3 s = floor(p + dot(p, vec3(1.0 / 3.0)));
  vec3 x = p - s + dot(s, vec3(1.0 / 6.0));
  vec3 e = step(vec3(0.0), x - x.yzx);
  vec3 i1 = e * (1.0 - e.zxy);
  vec3 i2 = 1.0 - e.zxy * (1.0 - e);
  vec3 x1 = x - i1 + 1.0 / 6.0;
  vec3 x2 = x - i2 + 1.0 / 3.0;
  vec3 x3 = x - 0.5;
  vec4 w = max(0.6 - vec4(dot(x, x), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
  vec4 d = vec4(dot(orbHash(s), x), dot(orbHash(s + i1), x1), dot(orbHash(s + i2), x2), dot(orbHash(s + 1.0), x3));
  w *= w;
  return dot(w * w, d) * 42.0;
}`;

const SPHERE_VERT =  `
uniform mat3 uSpinA;
uniform mat3 uSpinB;
uniform mat3 uSpinC;
uniform vec3 uDriftA;
uniform vec3 uDriftB;
uniform vec3 uDriftC;
varying vec3 vA;
varying vec3 vB;
varying vec3 vC;
varying vec3 vNormal;
varying vec3 vView;
void main() {
  vA = uSpinA * position * 17.0 + uDriftA;
  vB = uSpinB * position * 6.0 + uDriftB;
  vC = uSpinC * position * 2.2 + uDriftC;
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vNormal = normalMatrix * normal;
  vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`;

const SPHERE_FRAG =  `
uniform vec3 uDeep;
uniform vec3 uBlue;
uniform vec3 uPale;
uniform vec3 uWhite;
uniform vec3 uRimColor;
uniform float uBright;
uniform float uGrain;
uniform float uWarp;
uniform float uAlpha;
varying vec3 vA;
varying vec3 vB;
varying vec3 vC;
varying vec3 vNormal;
varying vec3 vView;
${NOISE}
vec3 ramp(float x) {
  vec3 c = mix(uDeep, uBlue, smoothstep(0.0, 0.4, x));
  c = mix(c, uPale, smoothstep(0.36, 0.74, x));
  return mix(c, uWhite, smoothstep(0.72, 1.0, x));
}
void main() {
  float mu = clamp(dot(normalize(vNormal), normalize(vView)), 0.0, 1.0);
  float w1 = snoise(vC);
  float w2 = snoise(vC.yzx + vec3(7.3, 1.9, 4.1));
  vec3 warp = vec3(w1, w2, w1 - w2) * uWarp;
  float granules = smoothstep(0.0, 0.6, abs(snoise(vA + warp * 1.2)));
  float cells = smoothstep(0.0, 0.7, abs(snoise(vB + warp * 1.5)));
  float detail = smoothstep(0.03, 0.5, mu) * uGrain;
  float surface = mix(0.86, 0.6 + 0.3 * granules + 0.14 * cells + 0.06 * w1, detail);
  float limb = 0.5 + 0.5 * pow(mu, 0.5);
  vec3 col = ramp(limb * surface * uBright);
  col += uRimColor * pow(1.0 - mu, 5.0) * 0.5;
  gl_FragColor = vec4(pow(col, vec3(2.2)) * uAlpha, uAlpha);
}`;

const CORONA_VERT =  `
uniform float uRadius;
varying vec2 vXY;
void main() {
  vXY = position.xy;
  vec4 centre = modelViewMatrix * vec4(0.0, 0.0, 0.0, 1.0);
  float dist = length(centre.xyz);
  float outline = uRadius * dist / sqrt(max(dist * dist - uRadius * uRadius, 1e-6));
  gl_Position = projectionMatrix * vec4(centre.xyz + vec3(position.xy * outline, 0.0), 1.0);
}`;

const CORONA_FRAG =  `
uniform mat2 uWisp;
uniform float uWispZ;
uniform float uGlow;
uniform float uAlpha;
uniform vec3 uNear;
uniform vec3 uFar;
varying vec2 vXY;
${NOISE}
void main() {
  float r = length(vXY);
  float d = max(r - 1.0, 0.0);
  vec2 dir = vXY / max(r, 1e-3);
  float streaks = smoothstep(0.15, 0.95, snoise(vec3(uWisp * dir * 4.5, d * 1.1 + uWispZ)));
  float corona = exp(-d * 12.0) * 0.4;
  float glow = exp(-d * 1.8) * 0.42 + exp(-d * 0.9) * 0.12;
  float wisps = streaks * exp(-d * 1.6) * smoothstep(0.0, 0.25, d) * 0.15;
  float light = (corona + glow + wisps) * uGlow;
  light *= smoothstep(${CORONA.toFixed(2)},${(CORONA * 0.65).toFixed(3)}, r);
  vec3 col = mix(uFar, uNear, exp(-d * 4.0)) * light;
  gl_FragColor = vec4(pow(col, vec3(2.2)) * uAlpha, 0.0);
}`;

const DOT_COUNT = 1600;
const DOT_SIZE = 0.022;
const DOT_TILT = -0.32;
const DOT_TURN = 0.22;
const DOT_TIME_WRAP = 600;
const DOT_COLOUR = [0.9, 0.95, 1.0];
const DRAW_EXTRA = 1400;
const DRAW_HALF = 1.25;
const DRAW_LIGHT = 0.62;

const DOT_VERT =  `
attribute float aSize;
attribute float aPhase;
attribute vec3 aTarget;
attribute vec3 aTint;
attribute float aTSize;
attribute float aExtra;
uniform float uMorph;
uniform float uUnit;
uniform vec3 uColor;
uniform float uTime;
uniform float uSpin;
uniform mat3 uTilt;
uniform float uPixels;
uniform float uDot;
uniform float uVoice;
uniform float uBright;
varying float vLight;
varying vec3 vColor;
void main() {
  float c = cos(uSpin);
  float s = sin(uSpin);
  vec3 p = uTilt * vec3(c * position.x + s * position.z, position.y, c * position.z - s * position.x);
  p *= 1.0 + uVoice * (0.03 + 0.09 * fract(aPhase * 7.31));
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  vec3 outward = normalize(mat3(modelViewMatrix) * p);
  float front = smoothstep(-0.3, 0.3, dot(outward, normalize(-mv.xyz)));
  float twinkle = 0.82 + 0.18 * sin(uTime * (0.8 + 1.6 * aPhase) + aPhase * 6.2831853);
  vLight = mix(0.3, 1.0, front) * twinkle * uBright * (1.0 - aExtra);
  vColor = uColor;
  float size = aSize * uDot * mix(0.7, 1.0, front);
  if (uMorph > 0.0) {
    float delay = fract(aPhase * 3.7) * 0.4;
    float m = smoothstep(delay, delay + 0.6, uMorph);
    vec3 t = aTarget;
    t.xy *= 1.0 + uVoice * (0.02 + 0.05 * fract(aPhase * 7.31));
    vec3 there = (modelViewMatrix * vec4(t, 1.0)).xyz;
    vec3 side = vec3(mv.y - there.y, there.x - mv.x, 0.0) * 0.35 * (fract(aPhase * 5.3) - 0.5);
    mv = vec4(mix(mv.xyz, there, m) + side * sin(m * 3.14159265), 1.0);
    vLight = mix(vLight,${DRAW_LIGHT.toFixed(3)} * (0.92 + 0.08 * twinkle) * uBright, m);
    vColor = mix(uColor, aTint, m);
    size = mix(size, aTSize * uUnit, m);
  }
  gl_PointSize = max(1.5, size * uPixels / -mv.z);
  gl_Position = projectionMatrix * mv;
}`;

const DOT_FRAG =  `
uniform float uAlpha;
varying float vLight;
varying vec3 vColor;
void main() {
  float r = length(gl_PointCoord - 0.5) * 2.0;
  float light = (smoothstep(1.0, 0.45, r) + exp(-r * r * 3.0) * 0.25) * vLight * uAlpha;
  if (light < 0.004) discard;
  gl_FragColor = vec4(vColor * light, light);
}`;

const SHELL_VERT =  `
varying float vMu;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vMu = abs(dot(normalize(normalMatrix * normal), normalize(-mv.xyz)));
  gl_Position = projectionMatrix * mv;
}`;

const SHELL_FRAG =  `
uniform float uAlpha;
varying float vMu;
void main() {
  gl_FragColor = vec4(0.0, 0.0, 0.0, uAlpha * smoothstep(0.0, 0.25, vMu));
}`;

const smooth = (current, target, rate, dt) => (dt > 0 ? current + (target - current) * (1 - Math.exp(-rate * dt)) : target);

export class OrbAvatar {
  constructor(label = 'orb', style = 'dots') {
    this.label = label;
    this.style = style === 'plasma' ? 'plasma' : 'dots';
    this.isOrb = true;
    this.look = { ownColours: true, glow: this.style === 'dots' ? 0.5 : 0.6, streams: false };
    this.object3d = new THREE.Group();
    this.body = new THREE.Group();
    this.body.position.set(0, CENTRE_Y, 0);
    this.object3d.add(this.body);
    this.alpha = { value: 1 };
    this.meshes = this.style === 'dots' ? this.#buildDots() : this.#buildPlasma();
    for (const mesh of this.meshes) {
      mesh.frustumCulled = false;
      this.body.add(mesh);
    }

    this.anchors = ORB_ANCHORS;
    this.spin = 0;
    this.boil = 0;
    this.time = 0;
    this.eased = { ...STATE_LOOK.idle };
    this.morph = 0;
    this.voice = 0;
    this.mic = 0;
    this.matrix = new THREE.Matrix4();
    this.update(0, { state: 'idle', breath: 0, emotion: {} }, { open: 0 });
  }

  #buildDots() {
    let seed = 20261125;
    const random = () => {
      seed = (seed * 16807) % 2147483647;
      return (seed - 1) / 2147483646;
    };
    const total = DOT_COUNT + DRAW_EXTRA;
    const positions = new Float32Array(total * 3);
    const sizes = new Float32Array(total);
    const phases = new Float32Array(total);
    const extra = new Float32Array(total);
    for (let i = 0; i < total; i++) {
      const y = random() * 2 - 1;
      const angle = random() * Math.PI * 2;
      const ring = Math.sqrt(1 - y * y);
      positions.set([ring * Math.cos(angle), y, ring * Math.sin(angle)], i * 3);
      sizes[i] = 0.6 + 1.7 * random() ** 3;
      phases[i] = random();
      extra[i] = i < DOT_COUNT ? 0 : 1;
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute('aSize', new THREE.BufferAttribute(sizes, 1));
    geometry.setAttribute('aPhase', new THREE.BufferAttribute(phases, 1));
    geometry.setAttribute('aExtra', new THREE.BufferAttribute(extra, 1));
    geometry.setAttribute('aTarget', new THREE.BufferAttribute(positions.slice(), 3));
    geometry.setAttribute('aTint', new THREE.BufferAttribute(new Float32Array(total * 3).fill(DOT_COLOUR[0] ** 2.2), 3));
    geometry.setAttribute('aTSize', new THREE.BufferAttribute(sizes.map((v) => v * DOT_SIZE), 1));
    this.dotsByHeight = [...Array(total).keys()].sort((a, b) => positions[b * 3 + 1] - positions[a * 3 + 1]);
    this.dotUniforms = {
      uTime: { value: 0 }, uSpin: { value: 0 }, uPixels: { value: 500 }, uDot: { value: DOT_SIZE * RADIUS },
      uTilt: { value: new THREE.Matrix3().setFromMatrix4(new THREE.Matrix4().makeRotationX(DOT_TILT)) },
      uVoice: { value: 0 }, uBright: { value: 1 }, uAlpha: this.alpha,
      uColor: { value: new THREE.Vector3(...DOT_COLOUR.map((c) => c ** 2.2)) },
      uMorph: { value: 0 }, uUnit: { value: RADIUS },
    };
    const dots = new THREE.Points(geometry, new THREE.ShaderMaterial({
      vertexShader: DOT_VERT, fragmentShader: DOT_FRAG, uniforms: this.dotUniforms,
      transparent: true, depthTest: false, depthWrite: false,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation,
      blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor,
      blendSrcAlpha: THREE.ZeroFactor, blendDstAlpha: THREE.OneFactor,
    }));
    dots.scale.setScalar(RADIUS);
    dots.renderOrder = 2;
    this.dots = dots;
    const buffer = new THREE.Vector2();
    dots.onBeforeRender = (renderer, scene, camera) => {
      const target = renderer.getRenderTarget();
      const height = target ? target.height : renderer.getDrawingBufferSize(buffer).y;
      this.dotUniforms.uPixels.value = camera.projectionMatrix.elements[5] * height * 0.5;
    };
    this.shellAlpha = { value: 1 };
    const shell = new THREE.Mesh(new THREE.SphereGeometry(1, 32, 20), new THREE.ShaderMaterial({
      vertexShader: SHELL_VERT, fragmentShader: SHELL_FRAG, uniforms: { uAlpha: this.shellAlpha },
      transparent: true, depthTest: true, depthWrite: true,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation,
      blendSrc: THREE.ZeroFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
      blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
    }));
    shell.scale.setScalar(RADIUS * 1.04);
    shell.renderOrder = 1;
    this.shell = shell;
    return [shell, dots];
  }

  #buildPlasma() {
    const alpha = this.alpha;
    const colour = (key) => ({ value: new THREE.Vector3(...COLOURS[key]) });
    this.sphereUniforms = {
      uDeep: colour('uDeep'), uBlue: colour('uBlue'), uPale: colour('uPale'), uWhite: colour('uWhite'),
      uRimColor: colour('uRimColor'), uBright: { value: 1 }, uGrain: { value: 1 }, uWarp: { value: 0.35 }, uAlpha: alpha,
    };
    for (const l of LAYERS) {
      this.sphereUniforms[`uSpin${l.name}`] = { value: new THREE.Matrix3() };
      this.sphereUniforms[`uDrift${l.name}`] = { value: new THREE.Vector3() };
    }
    this.sphereMaterial = new THREE.ShaderMaterial({
      vertexShader: SPHERE_VERT, fragmentShader: SPHERE_FRAG, uniforms: this.sphereUniforms,
      transparent: true, depthWrite: true, depthTest: true,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation,
      blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
      blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
    });
    this.sphere = new THREE.Mesh(new THREE.SphereGeometry(1, 64, 40), this.sphereMaterial);
    this.sphere.scale.setScalar(RADIUS);
    this.sphere.renderOrder = 1;

    this.coronaUniforms = {
      uRadius: { value: RADIUS }, uWisp: { value: new THREE.Matrix2() }, uWispZ: { value: 0 }, uGlow: { value: 1 },
      uAlpha: alpha, uNear: colour('uNear'), uFar: colour('uFar'),
    };
    this.coronaMaterial = new THREE.ShaderMaterial({
      vertexShader: CORONA_VERT, fragmentShader: CORONA_FRAG, uniforms: this.coronaUniforms,
      blending: THREE.NoBlending, depthTest: false, depthWrite: false,
    });
    this.corona = new THREE.Mesh(new THREE.RingGeometry(0.92, CORONA, 72, 1), this.coronaMaterial);
    this.corona.renderOrder = -1;
    return [this.sphere, this.corona];
  }

  framingAnchors(framing) {
    const l = LAYOUT[framing] ?? LAYOUT.bust;
    const height = (2 * RADIUS) / l.size;
    const bottom = CENTRE_Y - l.centre * height;
    return {
      ...ORB_ANCHORS,
      whole: { top: bottom + height, bottom, half: RADIUS * MIN_HALF_WIDTH, ring: RADIUS * RING_RADIUS, ringY: bottom + l.ring * height },
    };
  }

  update(dt, pose, lips, cues) {
    const target = STATE_LOOK[pose.state] ?? STATE_LOOK.idle;
    const s = this.eased;
    for (const key in target) s[key] = smooth(s[key], target[key], 3, dt);
    const level = Math.min(1, Math.max(0, lips?.open || 0));
    this.voice = smooth(this.voice, level, level > this.voice ? 18 : 7, dt);
    const mic = Math.min(1, Math.max(0, cues?.mic || 0));
    this.mic = smooth(this.mic, mic, mic > this.mic ? 20 : 4, dt);
    const em = (name) => pose.emotion?.[name] || 0;
    const breath = pose.breath || 0;

    const flow = Math.max(0.3, s.flow + this.voice * 1.2 + em('angry') * 0.6 - em('relaxed') * 0.25 - em('sad') * 0.3);
    const turnRate = this.style === 'dots' ? DOT_TURN : TURN_RATE;
    this.spin = (this.spin + dt * turnRate * (0.6 + 0.4 * flow)) % (Math.PI * 200);
    this.boil += dt * flow;
    this.time = (this.time + dt) % DOT_TIME_WRAP;
    const size = s.size * (1 + breath * 0.012 + this.voice * 0.035 + this.mic * 0.02 + em('surprised') * 0.02);
    this.body.scale.setScalar(size);
    this.body.position.y = CENTRE_Y + breath * RADIUS * 0.02;

    if (this.style === 'dots') {
      const d = this.dotUniforms;
      d.uSpin.value = this.spin;
      d.uTime.value = this.time;
      d.uVoice.value = this.voice;
      d.uDot.value = DOT_SIZE * RADIUS * size;
      d.uUnit.value = RADIUS * size;
      d.uMorph.value = this.morph;
      this.shellAlpha.value = this.alpha.value * (1 - this.morph);
      d.uBright.value = s.bright * (1 + breath * 0.04 + this.voice * 0.55 + this.mic * 0.3 + em('happy') * 0.06
        + em('surprised') * 0.08 - em('sad') * 0.1);
      return;
    }
    const bright = s.bright * (1 + breath * 0.03 + this.voice * 0.15 + this.mic * 0.14 + em('happy') * 0.06
      + em('surprised') * 0.08 - em('sad') * 0.1);
    const glow = s.glow * (1 + breath * 0.04 + this.voice * 0.65 + this.mic * 0.3 + em('happy') * 0.08 - em('sad') * 0.1);

    const u = this.sphereUniforms;
    u.uBright.value = bright;
    u.uGrain.value = 1 + em('angry') * 0.2;
    u.uWarp.value = 0.35 + 0.1 * Math.min(1, flow / 4);
    for (const l of LAYERS) {
      u[`uSpin${l.name}`].value.setFromMatrix4(this.matrix.makeRotationAxis(l.axis, this.spin * l.turn));
      const a = (2 * Math.PI * this.boil) / l.lap;
      u[`uDrift${l.name}`].value.set(Math.cos(a) * l.drift, Math.sin(a) * l.drift, Math.sin(a * 0.618 + 1.3) * l.drift * 0.6);
    }
    const c = this.coronaUniforms;
    c.uRadius.value = RADIUS * size;
    c.uGlow.value = glow;
    const turn = this.spin * 0.5;
    c.uWisp.value.set(Math.cos(turn), -Math.sin(turn), Math.sin(turn), Math.cos(turn));
    c.uWispZ.value = Math.sin(this.boil * 0.05) * 1.5;
  }

  setRealLook(on) {
    if (!this.dots) return;
    this.shell.visible = !on;
    this.dots.material.blendSrcAlpha = on ? THREE.OneFactor : THREE.ZeroFactor;
  }

  get drawingPoints() {
    return this.dots ? DOT_COUNT + DRAW_EXTRA : 0;
  }

  setDrawing(sample) {
    if (!this.dots || !sample) return;
    const g = this.dots.geometry;
    const target = g.attributes.aTarget.array;
    const tint = g.attributes.aTint.array;
    const size = g.attributes.aTSize.array;
    const order = [...Array(sample.count).keys()].sort((a, b) => sample.positions[b * 3 + 1] - sample.positions[a * 3 + 1]);
    const dot = sample.spacing * DRAW_HALF * 1.7;
    this.dotsByHeight.forEach((d, j) => {
      const i = order[Math.min(j, order.length - 1)];
      target[d * 3] = sample.positions[i * 3] * DRAW_HALF;
      target[d * 3 + 1] = sample.positions[i * 3 + 1] * DRAW_HALF;
      target[d * 3 + 2] = sample.positions[i * 3 + 2] * DRAW_HALF;
      tint.set(sample.colours.subarray(i * 3, i * 3 + 3), d * 3);
      size[d] = dot * sample.sizes[i];
    });
    for (const name of ['aTarget', 'aTint', 'aTSize']) g.attributes[name].needsUpdate = true;
  }

  setMorph(m) {
    this.morph = Math.min(1, Math.max(0, Number(m) || 0));
    if (this.dotUniforms) this.dotUniforms.uMorph.value = this.morph;
  }

  setOpacity(alpha) {
    this.alpha.value = alpha;
    this.object3d.visible = alpha > 0.004;
  }

  dispose() {
    this.object3d.removeFromParent();
    for (const mesh of this.meshes) {
      mesh.geometry.dispose();
      mesh.material.dispose();
    }
  }
}
