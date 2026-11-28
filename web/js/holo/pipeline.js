import * as THREE from '../../vendor/holo-deps.js';
import { FULLSCREEN_VERT, FADE_FRAG, BRIGHT_FRAG, BLUR_FRAG, FINAL_FRAG } from './shaders.js';

const MODE_INDEX = { single: 0, pepper: 1, pyramid: 2, fan: 3 };
const PYRAMID_INNER = 0.04;
const HOLO_DITHER = 0.04;
const REAL_KNEE = 0.55;

export const QUALITY = {
  low: { maxPixelRatio: 1, samples: 0, sceneSamples: 2, glow: 0, glowGain: 0, particles: false, maxFps: 30 },
  medium: { maxPixelRatio: 1.5, samples: 2, sceneSamples: 4, glow: 1, glowGain: 0.5, particles: true, maxFps: 30 },
  high: { maxPixelRatio: 2, samples: 4, sceneSamples: 4, glow: 2, glowGain: 0.7, particles: true, maxFps: 60 },
};

const QUALITY_GLOW = Object.fromEntries(Object.entries(QUALITY).map(([name, q]) => [name, q.glowGain]));

function makeTarget(width, height, options) {
  return new THREE.WebGLRenderTarget(width, height, {
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    generateMipmaps: false,
    ...options,
  });
}

export class HoloPipeline {
  constructor(canvas) {
    this.renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: false,
      alpha: false,
      powerPreference: 'high-performance',
    });
    this.renderer.setClearColor(0x000000, 1);
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2));
    this.quad.frustumCulled = false;
    this.quadScene = new THREE.Scene();
    this.quadScene.add(this.quad);
    this.quadCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.finalMaterial = this.#material(FINAL_FRAG, {
      tScene: { value: null }, tGlow: { value: null },
      uRes: { value: new THREE.Vector2(1, 1) }, uSrc: { value: new THREE.Vector2(1, 1) },
      uMode: { value: 0 }, uPyrInner: { value: PYRAMID_INNER },
      uTime: { value: 0 }, uGain: { value: 1 }, uScan: { value: 0.5 }, uRim: { value: 0.6 },
      uRimColor: { value: new THREE.Vector3(1, 1, 1) }, uGlitch: { value: 0 }, uGlitchSeed: { value: 0 },
      uGlow: { value: 0 }, uThink: { value: 0 }, uSweep: { value: 0 }, uWake: { value: 1 },
      uTintLow: { value: new THREE.Vector3(1, 1, 1) }, uTintHigh: { value: new THREE.Vector3(1, 1, 1) },
      uNatural: { value: 1 }, uError: { value: 0 }, uPhoto: { value: 0 },
      uReal: { value: 0 }, uShadows: { value: 0 }, uTone: { value: new THREE.Vector4(1, 1, 0, 1) }, uMaskView: { value: 0 },
    });
    const u = this.finalMaterial.uniforms;
    this.fadeMaterial = this.#material(FADE_FRAG, { uFade: { value: new THREE.Vector2(-1, -0.9) }, uDither: { value: HOLO_DITHER } });
    Object.assign(this.fadeMaterial, {
      transparent: true,
      blending: THREE.CustomBlending,
      blendSrc: THREE.ZeroFactor,
      blendDst: THREE.SrcColorFactor,
      blendSrcAlpha: THREE.ZeroFactor,
      blendDstAlpha: THREE.SrcAlphaFactor,
    });
    this.fade = this.fadeMaterial.uniforms.uFade.value;
    this.brightMaterial = this.#material(BRIGHT_FRAG, {
      tScene: { value: null }, uTintLow: u.uTintLow, uTintHigh: u.uTintHigh, uNatural: u.uNatural, uError: u.uError,
      uPhoto: u.uPhoto,
    });
    this.blurMaterial = this.#material(BLUR_FRAG, { tInput: { value: null }, uDir: { value: new THREE.Vector2() } });
    this.uniforms = u;
    this.glowScale = 1;
    this.real = false;
    this.sceneTarget = null;
    this.glowTargets = [];
    this.settings = null;
    this.canvasSize = '';
    this.sceneBoost = false;
    this.lastExtra = { triangles: 0, calls: 0 };
  }

  #material(fragmentShader, uniforms) {
    return new THREE.ShaderMaterial({
      vertexShader: FULLSCREEN_VERT, fragmentShader, uniforms, depthTest: false, depthWrite: false,
    });
  }

  configure({ width, height, mode, quality }) {
    const q = QUALITY[quality];
    const pixelRatio = Math.min(window.devicePixelRatio || 1, q.maxPixelRatio);
    const size = `${width}x${height}@${pixelRatio}`;
    if (size !== this.canvasSize) {
      this.canvasSize = size;
      this.renderer.setPixelRatio(pixelRatio);
      this.renderer.setSize(width, height, false);
    }
    const outW = Math.max(1, Math.round(width * pixelRatio));
    const outH = Math.max(1, Math.round(height * pixelRatio));
    let srcW = outW;
    let srcH = outH;
    if (mode === 'pyramid') srcW = srcH = Math.max(1, Math.round(Math.min(outW, outH) * (0.5 - PYRAMID_INNER)));
    if (mode === 'fan') srcW = srcH = Math.min(outW, outH);

    const samples = this.sceneBoost ? Math.max(q.samples, q.sceneSamples ?? 0) : q.samples;
    const key = `${srcW}x${srcH}:${samples}:${q.glow}`;
    if (this.settings?.key !== key) {
      this.#disposeTargets();
      this.sceneTarget = makeTarget(srcW, srcH, { samples, colorSpace: THREE.SRGBColorSpace });
      if (q.glow) {
        const gw = Math.max(1, Math.round(srcW / 2));
        const gh = Math.max(1, Math.round(srcH / 2));
        this.glowTargets = [makeTarget(gw, gh, { depthBuffer: false }), makeTarget(gw, gh, { depthBuffer: false })];
      }
    }
    this.settings = { key, glow: q.glow, quality };
    const u = this.uniforms;
    u.uRes.value.set(outW, outH);
    u.uSrc.value.set(srcW, srcH);
    u.uMode.value = MODE_INDEX[mode];
    u.tScene.value = this.sceneTarget.texture;
    u.tGlow.value = q.glow ? this.glowTargets[0].texture : this.sceneTarget.texture;
    u.uGlow.value = q.glowGain * this.glowScale;
    this.brightMaterial.uniforms.tScene.value = this.sceneTarget.texture;
    return srcW / srcH;
  }

  #pass(material, target) {
    this.renderer.setRenderTarget(target);
    this.renderer.render(this.#quadWith(material), this.quadCamera);
  }

  #glow() {
    const [a, b] = this.glowTargets;
    this.#pass(this.brightMaterial, a);
    const blur = this.blurMaterial.uniforms;
    for (let i = 0; i < this.settings.glow; i++) {
      const spread = 1 + i * 1.5;
      blur.tInput.value = a.texture;
      blur.uDir.value.set(spread / a.width, 0);
      this.#pass(this.blurMaterial, b);
      blur.tInput.value = b.texture;
      blur.uDir.value.set(0, spread / a.height);
      this.#pass(this.blurMaterial, a);
    }
  }

  setLook({ ownColours = false, glow = 1 } = {}) {
    this.uniforms.uPhoto.value = ownColours ? 1 : 0;
    this.glowScale = glow;
    if (this.settings) this.uniforms.uGlow.value = QUALITY_GLOW[this.settings.quality] * this.glowScale;
  }

  setReal(on) {
    this.real = Boolean(on);
    this.uniforms.uReal.value = this.real ? 1 : 0;
    this.fadeMaterial.uniforms.uDither.value = this.real ? 0 : HOLO_DITHER;
  }

  setTone({ exposure = 1, shadows = 0 } = {}) {
    const k = REAL_KNEE;
    const span = exposure - k;
    let c = 0;
    let n = 1;
    if (exposure > 1) {
      let lo = 1e-4;
      let hi = 1e4;
      for (let i = 0; i < 60; i++) {
        const mid = Math.sqrt(lo * hi);
        if (mid * Math.log(1 + span / mid) < 1 - k) lo = mid;
        else hi = mid;
      }
      c = Math.sqrt(lo * hi);
      n = (1 - k) / (c * Math.log(1 + span / c));
    }
    this.uniforms.uTone.value.set(exposure, k, c, n);
    this.uniforms.uShadows.value = shadows;
  }

  render(avatarScene, effectsScene, camera, extra = null) {
    const r = this.renderer;
    r.setRenderTarget(this.sceneTarget);
    r.setClearColor(0x000000, 0);
    r.render(avatarScene, camera);
    r.autoClear = false;
    if (this.fade.x >= 0) r.render(this.#quadWith(this.fadeMaterial), this.quadCamera);
    r.render(effectsScene, camera);
    if (extra) {
      r.clearDepth();
      r.localClippingEnabled = true;
      r.render(extra.scene, extra.camera);
      r.localClippingEnabled = false;
      this.lastExtra = { triangles: r.info.render.triangles, calls: r.info.render.calls };
    }
    r.autoClear = true;
    r.setClearColor(0x000000, 1);
    if (this.settings.glow && !this.real) this.#glow();
    this.#pass(this.finalMaterial, null);
  }

  #quadWith(material) {
    this.quad.material = material;
    return this.quadScene;
  }

  #disposeTargets() {
    this.sceneTarget?.dispose();
    for (const t of this.glowTargets) t.dispose();
    this.sceneTarget = null;
    this.glowTargets = [];
  }

  dispose() {
    this.#disposeTargets();
    this.quad.geometry.dispose();
    this.finalMaterial.dispose();
    this.fadeMaterial.dispose();
    this.brightMaterial.dispose();
    this.blurMaterial.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }
}
