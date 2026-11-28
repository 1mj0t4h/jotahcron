import * as THREE from '../../vendor/holo-deps.js';

export function lightBlending(material) {
  material.transparent = true;
  material.depthWrite = false;
  material.blending = THREE.CustomBlending;
  material.blendEquation = THREE.AddEquation;
  material.blendSrc = THREE.OneFactor;
  material.blendDst = THREE.OneFactor;
  material.blendSrcAlpha = THREE.ZeroFactor;
  material.blendDstAlpha = THREE.OneFactor;
  return material;
}

export function behindBlending(material) {
  lightBlending(material);
  material.blendSrc = THREE.OneMinusDstAlphaFactor;
  return material;
}

const smooth = (current, target, rate, dt) => current + (target - current) * (1 - Math.exp(-rate * dt));

const RING_VERT =  `
varying vec2 vPos;
void main() {
  vPos = position.xy;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const RING_FRAG =  `
uniform float uTime;
uniform float uIntensity;
uniform float uMic;
uniform float uShock;
uniform float uPulse;
varying vec2 vPos;
float ring(float r, float centre, float width) { float d = (r - centre) / width; return exp(-d * d); }
void main() {
  float r = length(vPos);
  float angle = atan(vPos.y, vPos.x) / 6.2831853;
  float dashes = 0.55 + 0.45 * step(0.3, fract(angle * 48.0 + uTime * 0.04));
  float ticks = step(0.92, fract(angle * 12.0 - uTime * 0.02));
  float light = ring(r, 1.0, 0.012) * dashes * (1.0 + uPulse)
    + ring(r, 0.86, 0.006) * 0.55
    + ring(r, 0.93, 0.02) * ticks * 0.5
    + ring(r, 1.08 + uMic * 0.14, 0.01 + uMic * 0.01) * uMic * 1.4
    + ring(r, 1.0 + uShock * 0.9, 0.02) * (1.0 - uShock) * step(0.001, uShock) * 1.5;
  gl_FragColor = vec4(vec3(light * uIntensity), 1.0);
}`;

const BEAM_VERT =  `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const BEAM_FRAG =  `
uniform float uTime;
uniform float uIntensity;
varying vec2 vUv;
float hash(float n) { return fract(sin(n) * 43758.5453); }
void main() {
  float a = vUv.x * 3.14159265;
  float stripe = floor(vUv.x * 20.0);
  float lines = pow(0.5 + 0.5 * cos(a * 40.0 + sin(a * 7.0 + uTime * 0.3) * 1.5), 60.0);
  float rise = pow(fract(vUv.y * 2.0 - uTime * (0.12 + hash(stripe) * 0.1) + hash(stripe + 9.0)), 24.0);
  float fade = pow(1.0 - vUv.y, 2.2) * smoothstep(0.0, 0.04, vUv.y);
  gl_FragColor = vec4(vec3((lines * 0.5 + rise * lines * 2.0) * fade * uIntensity), 1.0);
}`;

const DUST_VERT =  `
attribute vec4 aSeed;
uniform float uTime;
uniform float uSize;
varying float vLight;
void main() {
  vec3 p = position;
  p.y = fract(p.y + uTime * (0.006 + aSeed.x * 0.012));
  p.x += sin(uTime * 0.21 + aSeed.y * 6.28) * 0.02;
  p.z += cos(uTime * 0.17 + aSeed.z * 6.28) * 0.02;
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = uSize * (0.5 + aSeed.w) / -mv.z;
  vLight = (0.35 + 0.65 * pow(0.5 + 0.5 * sin(uTime * (0.6 + aSeed.y) + aSeed.z * 30.0), 3.0))
         * smoothstep(0.0, 0.15, p.y) * smoothstep(1.0, 0.75, p.y);
}`;

const POINT_FRAG =  `
uniform float uIntensity;
varying float vLight;
void main() {
  float d = length(gl_PointCoord - 0.5);
  float light = smoothstep(0.5, 0.0, d);
  gl_FragColor = vec4(vec3(light * light * vLight * uIntensity), 1.0);
}`;

const SWIRL_VERT =  `
attribute vec2 aSeed;
uniform float uProgress;
uniform vec3 uFrom;
uniform vec3 uTo;
uniform float uRadius;
uniform float uSize;
uniform float uBack;
varying float vLight;
void main() {
  vec3 p;
  float light;
  float size = uSize;
  if (aSeed.y < 0.0) {
    p = uTo - vec3(0.0, 0.0, uBack);
    float k = (uProgress - 0.86) * 9.0;
    light = exp(-k * k) * 2.0;
    size *= 5.0;
  } else {
    float t = clamp(uProgress * 1.3 - aSeed.x * 0.3 - aSeed.y, 0.0, 1.0);
    float angle = aSeed.x * 6.2831853 * 7.0 + t * 12.566;
    float radius = uRadius * pow(1.0 - t, 0.8);
    float e = t * t * (3.0 - 2.0 * t);
    p = vec3(uTo.x + cos(angle) * radius, mix(uFrom.y, uTo.y, e), uTo.z - abs(sin(angle)) * radius - uBack);
    light = sin(t * 3.14159) * (1.0 - aSeed.y * 9.0) * step(0.001, t) * step(t, 0.999);
    size *= 1.0 - aSeed.y * 6.0;
  }
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = size / -mv.z;
  vLight = light;
}`;

function shader(vertexShader, fragmentShader, uniforms, extra = {}, blending = lightBlending) {
  return blending(new THREE.ShaderMaterial({ vertexShader, fragmentShader, uniforms, ...extra }));
}

function makeDust(count) {
  const positions = new Float32Array(count * 3);
  const seeds = new Float32Array(count * 4);
  for (let i = 0; i < count; i++) {
    const r = Math.sqrt(Math.random()) * 0.5;
    const a = Math.random() * Math.PI * 2;
    positions.set([Math.cos(a) * r, Math.random(), -0.02 - Math.abs(Math.sin(a)) * r * 0.6], i * 3);
    seeds.set([Math.random(), Math.random(), Math.random(), Math.random()], i * 4);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 4));
  return geometry;
}

function makeSwirl(particles, trail) {
  const seeds = [];
  for (let i = 0; i < particles; i++) {
    const phase = i / particles;
    for (let k = 0; k < trail; k++) seeds.push(phase, k * 0.035);
  }
  seeds.push(0, -1);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(seeds.length / 2 * 3), 3));
  geometry.setAttribute('aSeed', new THREE.BufferAttribute(new Float32Array(seeds), 2));
  return geometry;
}

export class Effects {
  constructor() {
    this.group = new THREE.Group();
    this.time = { value: 0 };

    this.ringUniforms = {
      uTime: this.time, uIntensity: { value: 1 }, uMic: { value: 0 }, uShock: { value: 0 }, uPulse: { value: 0 },
    };
    this.ring = new THREE.Mesh(
      new THREE.RingGeometry(0.6, 2.0, 192, 1),
      shader(RING_VERT, RING_FRAG, this.ringUniforms, { side: THREE.DoubleSide }),
    );
    this.ring.rotation.x = -Math.PI / 2;

    this.beamUniforms = { uTime: this.time, uIntensity: { value: 0.5 } };
    this.beam = new THREE.Mesh(
      new THREE.CylinderGeometry(1.08, 1.0, 1, 48, 1, true, Math.PI / 2, Math.PI),
      shader(BEAM_VERT, BEAM_FRAG, this.beamUniforms, { side: THREE.DoubleSide }),
    );

    this.dustUniforms = { uTime: this.time, uSize: { value: 6 }, uIntensity: { value: 0.8 } };
    this.dust = new THREE.Points(makeDust(240), shader(DUST_VERT, POINT_FRAG, this.dustUniforms, {}, behindBlending));

    this.swirlUniforms = {
      uProgress: { value: 0 }, uFrom: { value: new THREE.Vector3() }, uTo: { value: new THREE.Vector3() },
      uRadius: { value: 0.3 }, uSize: { value: 8 }, uIntensity: { value: 1.2 }, uBack: { value: 0.03 },
    };
    this.swirl = new THREE.Points(makeSwirl(36, 4), shader(SWIRL_VERT, POINT_FRAG, this.swirlUniforms, {}, behindBlending));
    this.swirl.visible = false;

    for (const obj of [this.ring, this.beam, this.dust, this.swirl]) {
      obj.frustumCulled = false;
      this.group.add(obj);
    }
    this.mic = 0;
    this.swirlTime = -1;
    this.shockTime = -1;
  }

  place(frame, focalPx) {
    const { ringY, ringRadius, bottom, top, head } = frame;
    this.ring.position.set(0, ringY, 0);
    this.ring.scale.setScalar(ringRadius);
    const beamHeight = Math.max(0.1, top - ringY);
    this.beam.position.set(0, ringY + beamHeight / 2, 0);
    this.beam.scale.set(ringRadius, beamHeight, ringRadius);
    const height = top - bottom;
    this.dust.position.set(0, bottom, head.z);
    this.dust.scale.set(height * 1.6, height, height * 1.2);
    this.dustUniforms.uSize.value = 0.007 * height * focalPx;
    this.swirlUniforms.uFrom.value.set(0, ringY, 0);
    this.swirlUniforms.uTo.value.copy(head);
    this.swirlUniforms.uRadius.value = ringRadius * 1.1;
    this.swirlUniforms.uSize.value = 0.014 * height * focalPx;
  }

  setOptions({ beam, particles }) {
    this.beam.visible = beam;
    this.dust.visible = particles;
  }

  startSwirl() {
    this.swirlTime = 0;
    this.swirl.visible = true;
  }

  startShock() {
    this.shockTime = 0;
  }

  update(dt, time, { mic, listening, speakingLevel }) {
    this.time.value = time;
    this.mic = smooth(this.mic, listening ? mic : 0, mic > this.mic ? 30 : 6, dt);
    this.ringUniforms.uMic.value = Math.min(1, this.mic * 1.6);
    this.ringUniforms.uPulse.value = speakingLevel * 0.6;
    if (this.shockTime >= 0) {
      this.shockTime += dt / 1.1;
      if (this.shockTime >= 1) this.shockTime = -1;
    }
    this.ringUniforms.uShock.value = Math.max(0, this.shockTime);
    if (this.swirlTime >= 0) {
      this.swirlTime += dt / 1.8;
      if (this.swirlTime >= 1) {
        this.swirlTime = -1;
        this.swirl.visible = false;
      }
      this.swirlUniforms.uProgress.value = Math.max(0, this.swirlTime);
    }
  }

  dispose() {
    for (const obj of [this.ring, this.beam, this.dust, this.swirl]) {
      obj.geometry.dispose();
      obj.material.dispose();
    }
  }
}
