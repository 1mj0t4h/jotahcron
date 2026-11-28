import * as THREE from '../../vendor/holo-deps.js';
import { analysePortrait } from './photo-analysis.js';
import { buildPhotoMesh } from './photo-mesh.js';
import { PhotoRig } from './photo-rig.js';
import { LIPS_INNER_UPPER, LIPS_INNER_LOWER } from './photo-landmarks.js';

export { isImageSource, warmUpPortraitRuntime } from './photo-analysis.js';

const EYE_HEIGHT = 1.5;
const EYE_DISTANCE = 0.063;
const TEETH_HEIGHT = 0.075;
const LIFT = [0.05, 0.075, 0.1];
const RIM = [0.03, 0.06, 0.08];
const REAL_DECAST = 0.85;

const DECAST =  `
vec3 decast(vec3 g, float amount) {
  float hi = max(g.r, max(g.g, g.b));
  float lo = min(g.r, min(g.g, g.b));
  float chroma = hi - lo;
  if (amount <= 0.0 || chroma < 1e-4) return g;
  float h = hi == g.r ? mod((g.g - g.b) / chroma, 6.0) : hi == g.g ? (g.b - g.r) / chroma + 2.0 : (g.r - g.g) / chroma + 4.0;
  h /= 6.0;
  float cold = smoothstep(0.42, 0.5, h) * (1.0 - smoothstep(0.64, 0.7, h));
  return mix(g, vec3(dot(g, vec3(0.299, 0.587, 0.114))), cold * amount);
}`;

const SKIN_VERT =  `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const SKIN_FRAG =  `
uniform sampler2D tPhoto;
uniform sampler2D tRim;
uniform vec3 uLift;
uniform vec3 uRim;
uniform float uAlpha;
uniform float uDecast;
varying vec2 vUv;
${DECAST}
void main() {
  vec4 c = texture2D(tPhoto, vUv);
  vec3 g = decast(pow(max(c.rgb, 0.0), vec3(1.0 / 2.2)), uDecast);
  float l = dot(g, vec3(0.299, 0.587, 0.114));
  g += uLift * (1.0 - smoothstep(0.02, 0.42, l)) * smoothstep(0.6, 1.0, c.a);
  g += uRim * texture2D(tRim, vUv).r * (1.0 - 0.7 * l);
  gl_FragColor = vec4(pow(g, vec3(2.2)) * c.a, c.a) * uAlpha;
}`;

const DEPTH_FRAG =  `
uniform sampler2D tPhoto;
varying vec2 vUv;
void main() {
  if (texture2D(tPhoto, vUv).a < 0.5) discard;
  gl_FragColor = vec4(0.0);
}`;

const CAVITY_VERT =  `
attribute vec2 aMouth;
attribute float aDist;
attribute float aOpen;
varying vec2 vMouth;
varying float vDist;
varying float vOpen;
varying vec2 vUv;
void main() {
  vMouth = aMouth;
  vDist = aDist;
  vOpen = aOpen;
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const CAVITY_FRAG =  `
uniform sampler2D tPhoto;
uniform vec3 uLip;
uniform vec3 uSkin;
uniform vec3 uLift;
uniform float uTeethH;
uniform float uTeeth;
uniform float uAlpha;
uniform float uDecast;
varying vec2 vMouth;
varying float vDist;
varying float vOpen;
varying vec2 vUv;
const vec3 LUMA = vec3(0.299, 0.587, 0.114);
${DECAST}
void main() {
  vec3 photo = decast(pow(max(texture2D(tPhoto, vUv).rgb, 0.0), vec3(1.0 / 2.2)), uDecast);
  photo += uLift * (1.0 - smoothstep(0.02, 0.42, dot(photo, LUMA)));

  float u = vMouth.x;
  float au = abs(u);
  float side = clamp(vMouth.y, 0.0, 1.0);
  float dUp = vDist;
  float dLo = max(0.0, vDist / max(side, 0.05) - vDist);
  float inside = smoothstep(0.0, 0.07, min(dUp, dLo));
  vec3 g = uLip * mix(0.3, 0.17, inside);
  float tongue = smoothstep(0.5, 0.92, side) * (1.0 - smoothstep(0.3, 0.75, au));
  g = mix(g, uLip * (0.4 + 0.12 * smoothstep(0.5, 0.75, side)), tongue * 0.75);
  float h = uTeethH * (1.0 - 0.35 * au * au);
  float t = dUp / h;
  float band = (1.0 - smoothstep(0.82, 1.0, t)) * (1.0 - smoothstep(0.3, 0.62, au));
  float l = dot(uSkin, LUMA);
  vec3 teeth = mix(vec3(l), uSkin, 0.25) * (0.5 + 0.42 * smoothstep(0.05, 0.75, t));
  teeth *= 1.0 + 0.1 * smoothstep(0.65, 0.85, t);
  teeth *= 1.0 - 0.55 * smoothstep(0.12, 0.55, au);
  float sep = (1.0 - smoothstep(0.0, 0.025, au)) + (1.0 - smoothstep(0.0, 0.03, abs(au - 0.27)))
            + (1.0 - smoothstep(0.0, 0.035, abs(au - 0.48)));
  teeth *= 1.0 - 0.35 * sep * smoothstep(0.2, 0.7, t);
  g = mix(g, teeth, band * uTeeth);
  g = mix(g, uLip * 0.24, smoothstep(0.55, 0.95, au));
  g += uLift * 0.4;
  float edge = 1.0 - smoothstep(0.0, 0.016, min(dUp, dLo));
  g = mix(g, photo * 0.8, edge * 0.55);
  vec3 col = mix(photo, g, smoothstep(0.004, 0.06, vOpen));
  gl_FragColor = vec4(pow(col, vec3(2.2)), 1.0) * uAlpha;
}`;

function photoTexture(analysis) {
  const tex = new THREE.DataTexture(analysis.rgba, analysis.width, analysis.height, THREE.RGBAFormat, THREE.UnsignedByteType);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = true;
  tex.needsUpdate = true;
  return tex;
}

function rimTexture(analysis) {
  const tex = new THREE.DataTexture(analysis.rim, analysis.width, analysis.height, THREE.RedFormat, THREE.UnsignedByteType);
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.needsUpdate = true;
  return tex;
}

export async function loadPhotoAvatar(source) {
  const analysis = await analysePortrait(source);
  const t0 = performance.now();
  const avatar = new PhotoAvatar(analysis);
  avatar.timing = { analysis: analysis.ms, cached: analysis.cached, steps: analysis.steps ?? null, build: Math.round(performance.now() - t0) };
  return avatar;
}

export class PhotoAvatar {
  constructor(analysis) {
    this.isPhoto = true;
    this.look = { ownColours: true, glow: 0.4 };
    this.label = analysis.label;
    this.stats = analysis.stats;
    const mesh = buildPhotoMesh(analysis);
    this.mesh = mesh;
    this.rig = new PhotoRig(mesh);
    const { ED } = mesh.frame;
    const s = EYE_DISTANCE / ED;
    this.scale = s;

    const count = mesh.count;
    this.positions = new THREE.BufferAttribute(new Float32Array(count * 3), 3).setUsage(THREE.DynamicDrawUsage);
    this.uvs = new THREE.BufferAttribute(Float32Array.from(mesh.uv), 2).setUsage(THREE.DynamicDrawUsage);
    this.dist = new THREE.BufferAttribute(new Float32Array(count), 1).setUsage(THREE.DynamicDrawUsage);
    this.open = new THREE.BufferAttribute(new Float32Array(count), 1).setUsage(THREE.DynamicDrawUsage);
    const mouthAttr = new THREE.BufferAttribute(mesh.mouthAttr, 2);
    const geometry = (index) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', this.positions);
      g.setAttribute('uv', this.uvs);
      g.setAttribute('aMouth', mouthAttr);
      g.setAttribute('aDist', this.dist);
      g.setAttribute('aOpen', this.open);
      g.setIndex(new THREE.BufferAttribute(index, 1));
      return g;
    };
    const all = new Uint32Array(mesh.skinIndex.length + mesh.eyeIndex.length + mesh.cavityIndex.length);
    all.set(mesh.eyeIndex);
    all.set(mesh.cavityIndex, mesh.eyeIndex.length);
    all.set(mesh.skinIndex, mesh.eyeIndex.length + mesh.cavityIndex.length);
    this.geometries = [geometry(mesh.eyeIndex), geometry(mesh.cavityIndex), geometry(mesh.skinIndex), geometry(all)];

    this.textures = [photoTexture(analysis), rimTexture(analysis)];
    const blend = {
      transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation,
      blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
      blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
    };
    const lift = new THREE.Vector3(...LIFT);
    this.lift = lift;
    this.decast = { value: 0 };
    this.skinMaterial = new THREE.ShaderMaterial({
      vertexShader: SKIN_VERT, fragmentShader: SKIN_FRAG, ...blend,
      uniforms: { tPhoto: { value: this.textures[0] }, tRim: { value: this.textures[1] }, uLift: { value: lift }, uRim: { value: new THREE.Vector3(...RIM) }, uAlpha: { value: 1 }, uDecast: this.decast },
    });
    const st = analysis.stats;
    this.cavityMaterial = new THREE.ShaderMaterial({
      vertexShader: CAVITY_VERT, fragmentShader: CAVITY_FRAG, ...blend,
      uniforms: {
        tPhoto: { value: this.textures[0] },
        uLip: { value: new THREE.Vector3(...warm(st.lipColor ?? [0.45, 0.3, 0.32])) },
        uSkin: { value: new THREE.Vector3(...(st.skinColor ?? [0.75, 0.72, 0.7])) },
        uLift: { value: lift }, uTeethH: { value: TEETH_HEIGHT }, uTeeth: { value: 0 }, uAlpha: { value: 1 }, uDecast: this.decast,
      },
    });
    this.depthMaterial = new THREE.ShaderMaterial({
      vertexShader: SKIN_VERT, fragmentShader: DEPTH_FRAG, side: THREE.DoubleSide, colorWrite: false, depthWrite: true, depthTest: true,
      uniforms: { tPhoto: { value: this.textures[0] } },
    });
    const layer = (geo, material, order) => {
      const m = new THREE.Mesh(geo, material);
      m.frustumCulled = false;
      m.renderOrder = order;
      return m;
    };
    const sheet = new THREE.Group();
    sheet.scale.set(s, -s, 1);
    sheet.position.set(-mesh.frame.origin[0] * s, EYE_HEIGHT + mesh.frame.origin[1] * s, 0);
    sheet.add(
      layer(this.geometries[0], this.skinMaterial, 1),
      layer(this.geometries[1], this.cavityMaterial, 2),
      layer(this.geometries[2], this.skinMaterial, 3),
      layer(this.geometries[3], this.depthMaterial, 4),
    );
    this.object3d = new THREE.Group();
    this.object3d.add(sheet);
    this.sheet = sheet;

    const a = mesh.anchors;
    const y = (py) => EYE_HEIGHT - (py - mesh.frame.origin[1]) * s;
    const chin = y(a.chin);
    const bottom = y(a.bottom);
    this.anchors = {
      top: y(a.top), eye: EYE_HEIGHT, neck: chin - 0.03, hips: bottom, feet: bottom,
      shoulder: Math.max(a.shoulderHalf * s, 0.12), depth: 0,
    };
    this.chin = chin;
    this.chinLow = y(a.chinLow ?? a.chin);
    this.imageBottom = bottom;
    this.innerUpper = LIPS_INNER_UPPER.map((i) => mesh.landmarkVertex[i]);
    this.innerLower = LIPS_INNER_LOWER.map((i) => mesh.landmarkVertex[i]);
    const r = mesh.rest;
    this.restGap = this.innerUpper.map((up, i) => (r[this.innerLower[i] * 3 + 1] - r[up * 3 + 1]) / mesh.frame.ED);
    this.time = 0;
    this.lean = 0;
    this.update(0, NEUTRAL_POSE, NEUTRAL_LIPS);
  }

  framingAnchors(framing) {
    const a = this.anchors;
    if (framing === 'face') return { ...a, neck: Math.min(this.chin - 0.02, this.chinLow - 0.012) };
    const bottom = a.neck - 1.3 * (a.top - a.neck);
    if (bottom >= this.imageBottom) return a;
    return { ...a, neck: (this.imageBottom + 1.3 * a.top) / 2.3 };
  }

  update(dt, pose, lips) {
    this.time += dt;
    const state = this.rig.apply(pose, lips, this.positions.array, this.uvs.array);
    this.positions.needsUpdate = true;
    this.uvs.needsUpdate = true;
    const p = this.positions.array;
    const ED = this.mesh.frame.ED;
    const dist = this.dist.array;
    const open = this.open.array;
    for (let i = 0; i < this.innerUpper.length; i++) {
      const up = this.innerUpper[i];
      const lo = this.innerLower[i];
      const gap = (p[lo * 3 + 1] - p[up * 3 + 1]) / ED;
      dist[up] = 0;
      dist[lo] = Math.max(0, gap);
      open[up] = open[lo] = Math.max(0, gap - this.restGap[i]);
    }
    this.dist.needsUpdate = true;
    this.open.needsUpdate = true;
    this.cavityMaterial.uniforms.uTeeth.value = smoothstep(0.015, 0.05, state.gap);
    this.lean += ((pose.lean || 0) - this.lean) * Math.min(1, dt * 3);
    const k = 1 + this.lean * 0.08;
    this.object3d.scale.setScalar(k);
    this.object3d.position.y = (1 - k) * this.imageBottom;
  }

  setRealLook(on) {
    this.decast.value = on ? REAL_DECAST : 0;
    this.lift.fromArray(on ? [0, 0, 0] : LIFT);
    this.skinMaterial.uniforms.uRim.value.fromArray(on ? [0, 0, 0] : RIM);
  }

  setOpacity(alpha) {
    this.skinMaterial.uniforms.uAlpha.value = alpha;
    this.cavityMaterial.uniforms.uAlpha.value = alpha;
    this.object3d.visible = alpha > 0.004;
  }

  features() {
    const p = this.positions.array;
    const lv = this.mesh.landmarkVertex;
    this.object3d.updateMatrixWorld(true);
    const world = (...ids) => {
      const v = new THREE.Vector3();
      for (const i of ids) v.add(new THREE.Vector3(p[lv[i] * 3], p[lv[i] * 3 + 1], 0));
      return v.multiplyScalar(1 / ids.length).applyMatrix4(this.sheet.matrixWorld);
    };
    const eyes = [[33, 133], [263, 362]].map((ids) => world(...ids));
    return { mouth: world(13, 14), mouthCorners: [world(61), world(291)], eyes, chin: world(152), ed: eyes[0].distanceTo(eyes[1]) };
  }

  dispose() {
    this.object3d.removeFromParent();
    for (const g of this.geometries) g.dispose();
    for (const t of this.textures) t.dispose();
    this.skinMaterial.dispose();
    this.cavityMaterial.dispose();
    this.depthMaterial.dispose();
  }
}

const smoothstep = (e0, e1, x) => {
  const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0)));
  return t * t * (3 - 2 * t);
};

function warm([r, g, b]) {
  const l = 0.299 * r + 0.587 * g + 0.114 * b;
  return [Math.min(1, l * 0.55 + r * 0.45 + 0.08), l * 0.6 + g * 0.2, l * 0.6 + b * 0.2];
}

export const NEUTRAL_POSE = Object.freeze({
  breath: 0, lean: 0, sway: 0, energy: 0, blink: 0,
  head: Object.freeze({ yaw: 0, pitch: 0, roll: 0 }), gaze: Object.freeze({ yaw: 0, pitch: 0 }),
  emotion: Object.freeze({ happy: 0, sad: 0, angry: 0, surprised: 0, relaxed: 0 }),
});
export const NEUTRAL_LIPS = Object.freeze({ open: 0, visemes: Object.freeze({ aa: 0, ih: 0, ou: 0, ee: 0, oh: 0 }) });
