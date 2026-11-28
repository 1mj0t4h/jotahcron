import * as THREE from '../../vendor/holo-deps.js';
import { DEFAULT_DISPLAY, TINTS, mergeDisplay, cloneDisplay } from './config.js';
import { Stage } from './stage.js';
import { Calibration } from './calibration.js';
import { HoloPipeline, QUALITY } from './pipeline.js';
import { Effects } from './effects.js';
import { Motion } from './motion.js';
import { LipSync } from './lipsync.js';
import { computeFrame, focalPixels, FOV_DEG } from './framing.js';
import { ProceduralAvatar, PROCEDURAL_ANCHORS } from './avatar-procedural.js';
import { OrbAvatar } from './avatar-orb.js';
import { loadVrmAvatar } from './avatar-vrm.js';
import { loadPhotoAvatar, isImageSource, NEUTRAL_LIPS } from './avatar-photo.js';
import { DrawingLayer, sampleDrawing } from './drawing.js';
import { EMOTIONS } from './motion.js';
import { VISEMES } from './lipsync.js';
import { SceneEngine } from './scenes/engine.js';
import { sceneLayout, stagedPlace, avatarWindow, placeV, STAGE_MOVE_S } from './scenes/layout.js';


const BUILTIN = new Map([['procedural', 'f'], ['procedural-f', 'f'], ['procedural-m', 'm'], ['procedural-n', 'orb'],
  ['orb', 'orb'], ['orb-plasma', 'orb-plasma']]);
const isBuiltin = (spec) => typeof spec === 'string' && BUILTIN.has(spec);

const STATES = ['idle', 'listening', 'thinking', 'speaking'];
const CONFIG_DEBOUNCE_MS = 300;
const FRAME_SLACK_MS = 4;
const NATURAL_RIM = [0.72, 0.9, 1.0];
const REAL_EXPOSURE = 1.15;
const REAL_RIM = 0.5;
const SWAP_OUT_S = 0.35;
const SWAP_IN_S = 0.5;
const SWAP_BLACK_MIN_MS = 120;
const CAST_SPACING = 2.5;
const CAST_MOVE_S = 0.6;
const GLANCE_DEG = 14;
const VISUAL_CUT_S = 0.25;
const VISUAL_RAISE = 0.06;
const VISUAL_HEIGHT = 0.58;
const VISUAL_WIDTH = 0.8;
const VISUAL_HIDE = 0.55;

const DEG = Math.PI / 180;

const rand = (lo, hi) => lo + Math.random() * (hi - lo);
const clamp01 = (v) => Math.min(1, Math.max(0, Number(v) || 0));
const smooth = (current, target, rate, dt) => current + (target - current) * (1 - Math.exp(-rate * dt));
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function builtin(spec) {
  if (!isBuiltin(spec)) return null;
  const kind = BUILTIN.get(spec);
  if (kind === 'orb') return new OrbAvatar(spec, 'dots');
  if (kind === 'orb-plasma') return new OrbAvatar(spec, 'plasma');
  return new ProceduralAvatar(kind, spec);
}
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (t) => t * t * (3 - 2 * t);
const mixFrames = (a, b, t) => ({
  camera: { y: lerp(a.camera.y, b.camera.y, t), z: lerp(a.camera.z, b.camera.z, t) },
  top: lerp(a.top, b.top, t), bottom: lerp(a.bottom, b.bottom, t), ringY: lerp(a.ringY, b.ringY, t),
  ringRadius: lerp(a.ringRadius, b.ringRadius, t), fade: [lerp(a.fade[0], b.fade[0], t), lerp(a.fade[1], b.fade[1], t)],
  head: { x: 0, y: lerp(a.head.y, b.head.y, t), z: lerp(a.head.z, b.head.z, t) },
});

class Hologram {
  #options;
  #display;
  #stage;
  #pipeline;
  #avatarScene = new THREE.Scene();
  #effectsScene = new THREE.Scene();
  #camera = new THREE.PerspectiveCamera(FOV_DEG, 1, 0.05, 50);
  #avatarRoot = new THREE.Group();
  #avatar = null;
  #cast = null;
  #layoutMode = { mode: 'solo', focus: null };
  #speaker = null;
  #castMove = { p: 1, blendFrom: 0, blendTo: 0, blend: 0 };
  #effects = new Effects();
  #drawing = new DrawingLayer();
  #visual = null;
  #visualPin = null;
  #scenes;
  #sceneView = null;
  #staging = { p: 0, place: null };
  #aspect = 16 / 9;
  #frameCost = { ms: 0 };
  #motion = new Motion();
  #lips = new LipSync();
  #calibration;
  #state = 'idle';
  #mic = 0;
  #cues = { mic: 0 };
  #loadToken = 0;
  #fallback = 'procedural';
  #raf = 0;
  #last = 0;
  #time = 0;
  #fps = { value: 0, frames: 0, since: 0 };
  #fx = { wake: 1, sweep: 0, error: 0, think: 0, glitch: 0, glitchEnd: 0, glitchSeedAt: 0, nextGlitch: 4, dip: 0, fade: 1, fadeTo: 1, fadeRate: 1 };
  #frozen = null;
  #blackShown = false;
  #lastLoad = null;
  #configTimer = 0;
  #configPending = false;
  #contextLost = false;
  #disposed = false;
  #cleanup = [];

  constructor(container, options) {
    this.#options = {
      avatarsBaseUrl: '/avatars/',
      avatarsListUrl: '/api/avatars',
      charactersBaseUrl: '/characters/',
      ...options,
    };
    this.#display = mergeDisplay(DEFAULT_DISPLAY, options.display);
    this.#stage = new Stage(container);
    this.#pipeline = new HoloPipeline(this.#stage.canvas);

    const key = new THREE.DirectionalLight(0xffffff, Math.PI * 0.62);
    key.position.set(0.5, 1.6, 2.0);
    this.#avatarScene.add(key, new THREE.AmbientLight(0xffffff, 0.35), this.#avatarRoot, this.#drawing.object3d);
    this.#effectsScene.add(this.#effects.group);
    const renderer = this.#pipeline.renderer;
    this.#scenes = new SceneEngine({
      onError: (error) => this.#reportError(error),
      getQuality: () => this.#display.quality,
      anisotropy: Math.min(4, renderer.capabilities.getMaxAnisotropy?.() ?? 1),
    });
    this.#sceneView = { scene: this.#scenes.world, camera: this.#scenes.camera };

    this.#calibration = new Calibration(this.#stage, {
      getDisplay: () => this.#display,
      onChange: (patch) => this.#userChange({ calibration: patch }),
      onFinish: () => this.setCalibrating(false),
    });

    this.#listen(container);
    this.#applyDisplay(null);
    this.#start();
  }

  #listen(container) {
    const on = (target, type, fn, opts) => {
      target.addEventListener(type, fn, opts);
      this.#cleanup.push(() => target.removeEventListener(type, fn, opts));
    };
    const resize = new ResizeObserver(() => this.#layout());
    resize.observe(container);
    this.#cleanup.push(() => resize.disconnect());
    on(window, 'resize', () => this.#layout());
    on(document, 'visibilitychange', () => (document.hidden ? this.#stop() : this.#start()));
    const canvas = this.#stage.canvas;
    on(canvas, 'webglcontextlost', (ev) => {
      ev.preventDefault();
      this.#contextLost = true;
      this.#stop();
      this.#reportError(new Error('Se perdió el contexto WebGL; esperando a que el navegador lo restaure'));
    });
    on(canvas, 'webglcontextrestored', () => {
      this.#contextLost = false;
      this.#layout();
      this.#start();
    });
    on(container, 'dragover', (ev) => {
      if (!ev.dataTransfer?.types.includes('Files')) return;
      ev.preventDefault();
      ev.dataTransfer.dropEffect = 'copy';
    });
    on(container, 'drop', (ev) => {
      const files = [...(ev.dataTransfer?.files ?? [])];
      if (!files.length) return;
      ev.preventDefault();
      const file = files.find((f) => /\.vrm$/i.test(f.name) || isImageSource(f));
      if (file) this.loadAvatar(file);
      else this.#reportError(new Error('Suelta un archivo .vrm o un retrato (.jpg, .png, .webp) para cambiar el avatar'));
    });
  }

  #start() {
    if (this.#raf || this.#disposed || this.#contextLost || document.hidden) return;
    this.#last = performance.now();
    this.#fps.since = this.#last;
    this.#fps.frames = 0;
    this.#raf = requestAnimationFrame(this.#frame);
  }

  #stop() {
    cancelAnimationFrame(this.#raf);
    this.#raf = 0;
  }

  #frame = (now) => {
    this.#raf = requestAnimationFrame(this.#frame);
    if (now - this.#last < 1000 / QUALITY[this.#display.quality].maxFps - FRAME_SLACK_MS) return;
    const dt = Math.min(0.1, Math.max(0, (now - this.#last) / 1000));
    this.#last = now;
    const frozen = this.#frozen;
    this.#time = frozen ? frozen.time : this.#time + dt;
    this.#countFrame(now);
    try {
      let lips = this.#lips.update(dt, this.#state === 'speaking');
      const step = frozen ? 0 : dt;
      this.#cues.mic = !frozen && this.#state === 'listening' ? this.#mic : 0;
      if (this.#cast) {
        if (frozen) lips = frozen.lips;
        this.#updateCast(dt, step, lips);
      } else {
        let pose = this.#motion.update(dt, lips.open);
        if (frozen) ({ lips, pose } = frozen);
        this.#avatar?.update(step, pose, lips, this.#cues);
      }
      this.#updateVisual(dt, lips);
      this.#updateScene(dt, lips);
      this.#effects.update(step, this.#time % 3600, {
        mic: frozen ? 0 : this.#mic,
        listening: !frozen && this.#state === 'listening',
        speakingLevel: this.#state === 'speaking' ? lips.open : 0,
      });
      this.#updateLook(dt);
      const black = this.#fx.fade <= 0 && this.#fx.fadeTo <= 0;
      if (!black || !this.#blackShown) {
        const t0 = performance.now();
        this.#pipeline.render(this.#avatarScene, this.#effectsScene, this.#camera, this.#scenes.active ? this.#sceneView : null);
        this.#frameCost.ms += (performance.now() - t0 - this.#frameCost.ms) * 0.05;
      }
      this.#blackShown = black;
    } catch (error) {
      this.#reportError(error);
      if (this.#cast) this.#clearCast();
      if (this.#avatar instanceof ProceduralAvatar) this.#stop();
      else this.#setAvatar((this.#avatar instanceof OrbAvatar ? null : builtin(this.#fallback)) ?? builtin('procedural'));
    }
  };

  #countFrame(now) {
    const f = this.#fps;
    f.frames++;
    if (now - f.since >= 1000) {
      f.value = Math.round((f.frames * 1000) / (now - f.since));
      f.frames = 0;
      f.since = now;
    }
  }

  #updateLook(dt) {
    const fx = this.#fx;
    const d = this.#display;
    const u = this.#pipeline.uniforms;
    const t = this.#time;

    const real = d.look === 'real';
    if (!real && d.effects.glitch > 0 && t >= fx.nextGlitch && !this.#frozen) {
      this.#glitch(d.effects.glitch * rand(0.35, 1), rand(0.08, 0.3));
      fx.nextGlitch = t + rand(3, 10) / d.effects.glitch;
    }
    const glitching = t < fx.glitchEnd;
    if (glitching && t >= fx.glitchSeedAt) {
      u.uGlitchSeed.value = Math.random() * 100;
      fx.glitchSeedAt = t + 0.05;
    }
    u.uGlitch.value = glitching && !this.#frozen ? fx.glitch : 0;

    fx.wake = Math.min(1, fx.wake + dt / 0.9);
    if (fx.sweep > 0) fx.sweep = fx.sweep >= 1 ? 0 : Math.min(1, fx.sweep + dt / 1.2);
    fx.error = Math.max(0, fx.error - dt / 1.4);
    fx.think = smooth(fx.think, this.#state === 'thinking' ? 1 : 0, 3, dt);
    if (fx.dip <= 0 && !this.#frozen && Math.random() < dt * (0.15 + 6 * fx.error) * (0.3 + d.effects.flicker)) fx.dip = rand(0.04, 0.09);
    fx.dip -= dt;
    const shimmer = Math.sin(t * 61.0) * Math.sin(t * 23.0 + 1.3) * 0.5 + 0.5;
    let gain = 1 - d.effects.flicker * (0.06 * shimmer + (fx.dip > 0 ? 0.35 : 0));
    if (fx.error > 0) gain *= 1 - fx.error * 0.4 * (Math.random() < 0.5 ? 1 : 0);
    if (this.#state === 'speaking') gain *= 1.05;
    const step = dt * fx.fadeRate;
    fx.fade = fx.fade < fx.fadeTo ? Math.min(fx.fadeTo, fx.fade + step) : Math.max(fx.fadeTo, fx.fade - step);

    u.uTime.value = t % 3600;
    u.uGain.value = real ? fx.fade * fx.fade : gain * d.brightness * fx.fade * fx.fade;
    u.uWake.value = fx.wake;
    u.uSweep.value = fx.sweep;
    u.uError.value = Math.min(1, fx.error * 1.5);
    u.uThink.value = this.#avatar?.look?.streams === false ? 0 : fx.think;
  }

  #glitch(amount, seconds) {
    this.#fx.glitch = Math.min(1, amount);
    this.#fx.glitchEnd = this.#time + seconds;
    this.#fx.glitchSeedAt = 0;
  }

  #layout() {
    if (this.#disposed || this.#contextLost) return;
    const d = this.#display;
    this.#stage.layout(d.calibration);
    const aspect = this.#pipeline.configure({ width: this.#stage.width, height: this.#stage.height, mode: d.mode, quality: d.quality });
    this.#aspect = aspect;
    this.#camera.aspect = aspect;
    this.#camera.updateProjectionMatrix();
    const staged = sceneLayout(d.mode, aspect);
    this.#staging.place = staged.avatar;
    this.#scenes.layout(staged.scene, aspect);
    this.#retarget();
    this.#reframe();
    this.#stage.styleCaption(d.look === 'real' ? null : d.tint, d.mode, d.effects.captions);
    this.#calibration.refresh();
  }

  #reframe() {
    if (this.#cast) {
      this.#reframeCast();
      return;
    }
    let framing = this.#display.framing;
    if (this.#avatar?.isPhoto && framing !== 'face') framing = 'bust';
    const anchors = this.#avatar?.framingAnchors?.(framing) ?? this.#avatar?.anchors ?? PROCEDURAL_ANCHORS;
    const margin = this.#display.mode === 'fan' ? 1.18 : 1;
    const frame = computeFrame(anchors, framing, this.#camera.aspect, margin);
    this.#camera.position.set(0, frame.camera.y, frame.camera.z);
    this.#camera.lookAt(0, frame.camera.y, anchors.depth);
    const shrink = this.#stageCamera();
    const focal = focalPixels(this.#pipeline.uniforms.uSrc.value.y) * shrink.s;
    this.#effects.place(frame, focal);
    this.#avatar?.setPixelScale?.(focal);
    this.#pipeline.fade.set(...this.#stagedFade(frame.fade, shrink));
  }

  #stageCamera() {
    const camera = this.#camera;
    const { p, place } = this.#staging;
    if (p <= 0 || !place) {
      if (camera.view?.enabled) camera.clearViewOffset();
      return { x: 0, y: 0, s: 1 };
    }
    const now = stagedPlace(place, p);
    const w = avatarWindow(now);
    const a = this.#aspect;
    camera.setViewOffset(a, 1, w.x * a, w.y, w.w * a, w.h);
    return now;
  }

  #stagedFade(fade, place) {
    if (fade[0] < 0 || place.s >= 1) return [fade[0], fade[1]];
    return [placeV(fade[0], place), placeV(fade[1], place)];
  }

  #applyLook() {
    const d = this.#display;
    const u = this.#pipeline.uniforms;
    const real = d.look === 'real';
    const tint = TINTS[d.tint];
    u.uNatural.value = tint ? 0 : 1;
    u.uTintLow.value.fromArray(tint ? tint.low : [0.55, 0.75, 1.0]);
    u.uTintHigh.value.fromArray(tint ? tint.high : [1, 1, 1]);
    u.uRimColor.value.fromArray(real ? [1, 1, 1] : tint ? tint.high : NATURAL_RIM);
    u.uScan.value = d.effects.scanlines;
    u.uRim.value = d.effects.rim * (real ? REAL_RIM : 1);
    this.#pipeline.setReal(real);
    this.#pipeline.setTone({ exposure: d.brightness * REAL_EXPOSURE, shadows: d.shadows });
    this.#effects.group.visible = !real;
    this.#effects.setOptions({ beam: d.effects.beam, particles: d.effects.particles && QUALITY[d.quality].particles });
    this.#applyRealToAvatars();
  }

  #applyRealToAvatars() {
    const real = this.#display.look === 'real';
    for (const avatar of this.#cast ? this.#cast.map((s) => s.avatar) : [this.#avatar]) avatar?.setRealLook?.(real);
  }

  #applyDisplay(prev) {
    this.#layout();
    this.#applyLook();
    if (prev && prev.avatar !== this.#display.avatar && !this.#cast) this.loadAvatar(this.#display.avatar);
  }

  #userChange(patch) {
    this.setDisplayConfig(patch);
    this.#configPending = true;
    clearTimeout(this.#configTimer);
    this.#configTimer = setTimeout(() => this.#flushConfig(), CONFIG_DEBOUNCE_MS);
  }

  #flushConfig() {
    clearTimeout(this.#configTimer);
    if (!this.#configPending) return;
    this.#configPending = false;
    try {
      this.#options.onDisplayConfigChange?.(this.getDisplayConfig());
    } catch (error) {
      this.#reportError(error);
    }
  }

  async #firstListedVrm() {
    try {
      const res = await fetch(this.#options.avatarsListUrl, { cache: 'no-store' });
      if (!res.ok) return null;
      const { avatars = [] } = await res.json();
      const vrms = avatars.filter((a) => typeof a.url === 'string' && /\.vrm$/i.test(a.url));
      return vrms[0]?.url ?? null;
    } catch {
      return null;
    }
  }

  #resolveUrl(spec) {
    if (/^(blob:|data:|https?:|\/|\.)/i.test(spec)) return spec;
    if (isImageSource(spec)) return this.#options.charactersBaseUrl + spec.split('/').map(encodeURIComponent).join('/');
    if (spec.includes('/')) return spec;
    return this.#options.avatarsBaseUrl + encodeURIComponent(spec);
  }

  async #createAvatar(spec) {
    if (typeof spec !== 'string') return isImageSource(spec) ? loadPhotoAvatar(spec) : loadVrmAvatar(spec);
    const own = builtin(spec);
    if (own) return own;
    if (isImageSource(spec)) return loadPhotoAvatar(this.#resolveUrl(spec));
    if (spec !== 'auto') return loadVrmAvatar(this.#resolveUrl(spec));
    const listed = await this.#firstListedVrm();
    if (listed) return loadVrmAvatar(listed);
    return new ProceduralAvatar();
  }

  async #createFirst(spec, fallback, current) {
    const fallbacks = [fallback].flat().filter((f) => f != null && f !== '');
    for (const candidate of [spec, ...fallbacks]) {
      const t0 = performance.now();
      try {
        const avatar = await this.#createAvatar(candidate);
        const name = typeof candidate === 'string' ? candidate : candidate?.name ?? 'archivo';
        this.#lastLoad = { spec: name, ms: Math.round(performance.now() - t0), ...(avatar.timing ?? {}) };
        return avatar;
      } catch (error) {
        this.#reportError(error);
      }
      if (!current()) return null;
    }
    return null;
  }

  #setAvatar(avatar) {
    this.#dropVisual();
    if (this.#cast) this.#clearCast();
    this.#avatar?.dispose();
    this.#avatar = avatar;
    this.#applyAvatarLook([avatar]);
    this.#applyRealToAvatars();
    this.#avatarRoot.add(avatar.object3d);
    this.#reframe();
    this.#fx.wake = 0;
    this.#effects.startShock();
    this.#fadeIn(SWAP_IN_S);
  }

  #applyAvatarLook(avatars) {
    const looks = avatars.map((a) => a?.look ?? {});
    this.#pipeline.setLook({ ownColours: looks.some((l) => l.ownColours), glow: Math.min(1, ...looks.map((l) => l.glow ?? 1)) });
  }

  #fadeIn(seconds) {
    this.#fx.fadeTo = 1;
    this.#fx.fadeRate = 1 / seconds;
  }

  #reportError(err) {
    const error = err instanceof Error ? err : new Error(String(err));
    console.error('[holo]', error);
    try {
      this.#options.onError?.(error);
    } catch (callbackError) {
      console.error('[holo] onError threw', callbackError);
    }
  }

  #castTargets() {
    const cast = this.#cast;
    const single = this.#display.mode === 'single';
    const trio = this.#layoutMode.mode === 'trio' && single;
    const wanted = (!single && this.#speaker) || this.#layoutMode.focus;
    const focus = cast.find((s) => s.id === wanted) ?? cast[Math.floor(cast.length / 2)];
    const gap = CAST_SPACING * Math.max(...cast.map((s) => this.#anchorsOf(s.avatar).shoulder));
    return {
      blend: trio ? 1 : 0, focus,
      slots: cast.map((s, i) => {
        const home = (i - (cast.length - 1) / 2) * gap;
        if (trio) return { x: home, alpha: 1 };
        return s === focus ? { x: 0, alpha: 1 } : { x: home, alpha: 0 };
      }),
    };
  }

  #anchorsOf(avatar) {
    let framing = this.#display.framing;
    if (avatar?.isPhoto && framing !== 'face') framing = 'bust';
    return avatar?.framingAnchors?.(framing) ?? avatar?.anchors ?? PROCEDURAL_ANCHORS;
  }

  #retarget(instant = false) {
    if (!this.#cast) return;
    const target = this.#castTargets();
    const move = this.#castMove;
    this.#avatar = target.focus.avatar;
    const same = move.blendTo === target.blend && this.#cast.every((s, i) => s.to.x === target.slots[i].x && s.to.alpha === target.slots[i].alpha);
    if (same && !instant) return;
    this.#cast.forEach((s, i) => {
      s.from = instant ? { ...target.slots[i] } : { x: s.x, alpha: s.alpha };
      s.to = target.slots[i];
    });
    move.blendFrom = instant ? target.blend : move.blend;
    move.blendTo = target.blend;
    move.p = instant ? 1 : 0;
    this.#stepCast(0);
  }

  #stepCast(dt) {
    const move = this.#castMove;
    const moving = move.p < 1 || dt === 0;
    move.p = Math.min(1, move.p + dt / CAST_MOVE_S);
    const e = ease(move.p);
    for (const s of this.#cast) {
      s.x = lerp(s.from.x, s.to.x, e);
      s.alpha = lerp(s.from.alpha, s.to.alpha, e);
      s.holder.position.x = s.x;
      if (s.avatar.setOpacity) s.avatar.setOpacity(s.alpha);
      else s.holder.visible = s.alpha > 0.5;
    }
    move.blend = lerp(move.blendFrom, move.blendTo, e);
    if (moving) this.#reframeCast();
  }

  #updateCast(dt, step, lips) {
    this.#stepCast(dt);
    const speaking = this.#state === 'speaking';
    const speaker = this.#cast.find((s) => s.id === this.#speaker) ?? null;
    const frozen = this.#frozen;
    for (const s of this.#cast) {
      if (s.alpha <= 0.004) continue;
      const talking = speaking && (speaker ? s === speaker : s.avatar === this.#avatar);
      s.motion.setState(talking ? 'speaking' : speaking ? 'idle' : this.#state);
      s.motion.gazeBias = speaker && s !== speaker && s.alpha > 0.5 ? Math.sign(speaker.x - s.x) * GLANCE_DEG : 0;
      const pose = frozen ? frozen.pose : s.motion.update(dt, talking ? lips.open : 0);
      s.avatar.update(step, pose, talking || (frozen && s.avatar === this.#avatar) ? lips : NEUTRAL_LIPS, this.#cues);
    }
  }

  #reframeCast() {
    const cast = this.#cast;
    const framing = this.#display.framing;
    const focus = this.#avatar ?? cast[0].avatar;
    const solo = this.#anchorsOf(focus);
    const gap = CAST_SPACING * Math.max(...cast.map((s) => this.#anchorsOf(s.avatar).shoulder));
    const all = cast.map((s) => this.#anchorsOf(s.avatar));
    const half = ((cast.length - 1) / 2) * gap + solo.shoulder * 1.3;
    const trio = { ...solo, whole: null, top: Math.max(...all.map((a) => a.top)), shoulder: half / 1.3 };
    const margin = this.#display.mode === 'fan' ? 1.18 : 1;
    const aspect = this.#camera.aspect;
    const photoFraming = focus?.isPhoto && framing !== 'face' ? 'bust' : framing;
    const frame = mixFrames(computeFrame(solo, photoFraming, aspect, margin), computeFrame(trio, photoFraming, aspect, margin),
      this.#castMove.blend);
    this.#camera.position.set(0, frame.camera.y, frame.camera.z);
    this.#camera.lookAt(0, frame.camera.y, solo.depth);
    const shrink = this.#stageCamera();
    const focal = focalPixels(this.#pipeline.uniforms.uSrc.value.y) * shrink.s;
    this.#effects.place(frame, focal);
    for (const s of cast) s.avatar.setPixelScale?.(focal);
    this.#pipeline.fade.set(...this.#stagedFade(frame.fade, shrink));
  }

  #clearCast() {
    this.#dropVisual();
    for (const s of this.#cast ?? []) {
      s.avatar.dispose();
      s.holder.removeFromParent();
    }
    this.#cast = null;
    this.#avatar = null;
  }

  #baseOpacity(avatar) {
    return this.#cast?.find((s) => s.avatar === avatar)?.alpha ?? 1;
  }

  #startVisual(next) {
    const avatar = this.#avatar;
    if (!avatar) return false;
    const orb = typeof avatar.setDrawing === 'function' && avatar.drawingPoints > 0;
    const sample = sampleDrawing(next.source, orb ? avatar.drawingPoints : DrawingLayer.count, 1);
    if (!sample) return false;
    if (orb) avatar.setDrawing(sample);
    else this.#drawing.setDrawing(next.source, sample);
    this.#visual = { ...next, avatar, orb, phase: 'form', morph: 0, left: next.seconds, next: null,
      startedAt: performance.now(), formedAt: null };
    return true;
  }

  #updateVisual(dt, lips) {
    const v = this.#visual;
    if (!v) return;
    if (v.avatar !== this.#avatar) {
      this.#dropVisual();
      return;
    }
    if (v.phase === 'form') {
      v.morph = Math.min(1, v.morph + dt / v.form);
      if (v.morph >= 1) {
        v.phase = 'hold';
        v.formedAt = performance.now();
      }
    } else if (v.phase === 'hold') {
      v.left -= dt;
      if (v.left <= 0) v.phase = 'back';
    } else {
      v.morph = Math.max(0, v.morph - dt / v.back);
    }
    const m = this.#visualPin ?? v.morph;
    if (v.orb) {
      v.avatar.setMorph(m);
    } else {
      this.#placeDrawing(v.avatar);
      this.#drawing.setMorph(m, lips?.open || 0, this.#time % 600);
      const hide = Math.min(1, m / VISUAL_HIDE);
      const shown = 1 - hide * hide * (3 - 2 * hide);
      if (v.avatar.setOpacity) v.avatar.setOpacity(this.#baseOpacity(v.avatar) * shown);
      else v.avatar.object3d.visible = shown > 0.5;
    }
    if (v.phase === 'back' && v.morph <= 0 && this.#visualPin == null) {
      const queued = v.next;
      this.#dropVisual();
      if (queued) this.#startVisual(queued);
    }
  }

  #placeDrawing(avatar) {
    const camera = this.#camera;
    const depth = this.#anchorsOf(avatar).depth ?? 0;
    const visible = 2 * Math.max(0.05, camera.position.z - depth) * Math.tan((camera.fov * DEG) / 2);
    const height = Math.min(visible * VISUAL_HEIGHT, visible * camera.aspect * VISUAL_WIDTH);
    const x = this.#cast?.find((s) => s.avatar === avatar)?.x ?? 0;
    this.#drawing.place(new THREE.Vector3(x, camera.position.y + visible * VISUAL_RAISE, depth), height);
  }

  #dropVisual() {
    const v = this.#visual;
    this.#visual = null;
    this.#drawing.setMorph(0);
    if (!v) return;
    if (v.orb) v.avatar.setMorph?.(0);
    else if (v.avatar.setOpacity) v.avatar.setOpacity(this.#baseOpacity(v.avatar));
    else if (v.avatar.object3d) v.avatar.object3d.visible = true;
  }

  #trioShown() {
    return Boolean(this.#cast) && this.#layoutMode.mode === 'trio' && this.#display.mode === 'single';
  }

  #updateScene(dt, lips) {
    const engine = this.#scenes;
    if (engine.busy && this.#trioShown()) engine.clear();
    if (engine.active || engine.busy) engine.update(this.#frozen ? 0 : dt, this.#state === 'speaking' ? lips?.open || 0 : 0);
    const staging = this.#staging;
    const want = engine.shown ? 1 : 0;
    if (staging.p !== want) {
      staging.p = want > staging.p ? Math.min(1, staging.p + dt / STAGE_MOVE_S) : Math.max(0, staging.p - dt / STAGE_MOVE_S);
      this.#reframe();
    }
    if (engine.active !== this.#pipeline.sceneBoost) {
      this.#pipeline.sceneBoost = engine.active;
      this.#layout();
    }
  }

  async showScene({ id, type, spec = null, data = null, persona = null, form = 0.6 } = {}) {
    if (this.#disposed || this.#trioShown()) return false;
    this.clearVisual();
    try {
      return await this.#scenes.show({ id, type: type ?? spec?.type ?? id, spec, data, persona, form });
    } catch (error) {
      this.#reportError(error);
      return false;
    }
  }

  clearScene({ instant = false } = {}) {
    this.#scenes.clear({ instant });
  }

  get scene() {
    return this.#scenes.state;
  }

  setTitle(text, seconds = 3.5) {
    this.#stage.setTitle(text == null || text === '' ? null : String(text), seconds);
  }

  showVisual({ source, seconds = 4, form = 0.7, back = 0.8, key = null, kind = 'drawing' } = {}) {
    if (!source || this.#disposed) return false;
    if (this.#scenes.busy) return false;
    const next = {
      source, key, kind, seconds: Math.max(0, Number(seconds) || 0), form: Math.max(0.05, Number(form) || 0.7),
      back: Math.max(0.05, Number(back) || 0.8),
    };
    const v = this.#visual;
    if (v && v.avatar === this.#avatar) {
      v.next = next;
      this.clearVisual();
      return true;
    }
    this.#dropVisual();
    return this.#startVisual(next);
  }

  clearVisual({ instant = false } = {}) {
    const v = this.#visual;
    if (!v) return;
    if (instant) {
      this.#dropVisual();
      return;
    }
    if (v.phase !== 'back') v.back = Math.min(v.back, VISUAL_CUT_S);
    v.phase = 'back';
  }

  get visual() {
    const v = this.#visual;
    return v ? { key: v.key, kind: v.kind, phase: v.phase, morph: v.morph } : null;
  }

  async setCast(list) {
    const token = ++this.#loadToken;
    const current = () => token === this.#loadToken && !this.#disposed;
    const loaded = [];
    for (const item of list ?? []) {
      const avatar = await this.#createFirst(item.spec, item.fallback, current);
      if (!current()) {
        avatar?.dispose();
        for (const l of loaded) l.avatar.dispose();
        return false;
      }
      const bust = [item.fallback].flat().find(isBuiltin) ?? 'procedural';
      loaded.push({ id: item.id, avatar: avatar ?? builtin(bust) });
    }
    if (!loaded.length) return false;
    if (this.#cast) this.#clearCast();
    else this.#avatar?.dispose();
    this.#avatar = null;
    this.#cast = loaded.map(({ id, avatar }) => {
      const holder = new THREE.Group();
      holder.add(avatar.object3d);
      this.#avatarRoot.add(holder);
      return { id, avatar, holder, motion: new Motion(), x: 0, alpha: 1, from: { x: 0, alpha: 1 }, to: { x: 0, alpha: 1 } };
    });
    this.#applyAvatarLook(this.#cast.map((s) => s.avatar));
    this.#applyRealToAvatars();
    this.#retarget(true);
    this.#fx.wake = 0;
    this.#effects.startShock();
    this.#fadeIn(SWAP_IN_S);
    return true;
  }

  setLayout(mode, focus) {
    this.#layoutMode = { mode: mode === 'trio' ? 'trio' : 'solo', focus: focus ?? this.#layoutMode.focus };
    this.#retarget();
  }

  setSpeaker(id) {
    this.#speaker = id ?? null;
    if (this.#cast && this.#display.mode !== 'single') this.#retarget();
  }

  castScreen() {
    if (!this.#cast) return [];
    const rect = this.#stage.canvas.getBoundingClientRect();
    const single = this.#display.mode === 'single';
    const spots = this.#cast.map((s) => {
      const a = this.#anchorsOf(s.avatar);
      const v = new THREE.Vector3(s.x, a.neck - (a.top - a.neck) * 1.1, a.depth).project(this.#camera);
      return { id: s.id, x: rect.left + ((v.x + 1) / 2) * rect.width, y: rect.top + ((1 - v.y) / 2) * rect.height, visible: single && s.alpha > 0.5 };
    });
    const y = Math.min(...spots.map((p) => p.y));
    return spots.map((p) => ({ ...p, y }));
  }

  get cast() {
    return this.#cast ? this.#cast.map((s) => s.id) : null;
  }

  async loadAvatar(spec, { fallback } = {}) {
    const token = ++this.#loadToken;
    const avatar = await this.#createFirst(spec, fallback, () => token === this.#loadToken && !this.#disposed);
    if (token !== this.#loadToken || this.#disposed) {
      avatar?.dispose();
      return;
    }
    if (!avatar && this.#avatar) {
      this.#fadeIn(SWAP_IN_S);
      return;
    }
    this.#setAvatar(avatar ?? builtin(this.#fallback));
  }

  async swapAvatar(spec, { tint, fallback = 'procedural' } = {}) {
    const token = ++this.#loadToken;
    const current = () => token === this.#loadToken && !this.#disposed;
    this.#glitch(1, SWAP_OUT_S);
    this.#fx.fadeTo = 0;
    this.#fx.fadeRate = 1 / SWAP_OUT_S;
    await sleep(SWAP_OUT_S * 1000 + SWAP_BLACK_MIN_MS);
    if (!current()) return false;
    const avatar = await this.#createFirst(spec, fallback, current);
    if (!current()) {
      avatar?.dispose();
      return false;
    }
    const bust = [fallback].flat().find(isBuiltin);
    if (bust) this.#fallback = bust;
    if (typeof tint === 'string') this.setDisplayConfig({ tint });
    this.#setAvatar(avatar ?? builtin(this.#fallback));
    this.#glitch(0.8, SWAP_IN_S * 0.6);
    await sleep(SWAP_IN_S * 1000);
    return current();
  }

  setState(state) {
    if (!STATES.includes(state)) return;
    this.#state = state;
    this.#motion.setState(state);
  }

  setAnalyser(node) {
    this.#lips.setAnalyser(node);
  }

  setMouth(level) {
    this.#lips.setManual(level);
  }

  setMicLevel(level) {
    this.#mic = Math.max(0, Math.min(1, Number(level) || 0));
  }

  setExpression(name, intensity = 1, ms = 2500) {
    const cast = this.#cast;
    const slot = cast && (cast.find((s) => s.id === this.#speaker) ?? cast.find((s) => s.avatar === this.#avatar));
    (slot?.motion ?? this.#motion).setExpression(name, intensity, ms);
  }

  pulse(kind) {
    switch (kind) {
      case 'memory-saved': this.#effects.startSwirl(); break;
      case 'memory-forgotten': this.#fx.sweep = 0.001; this.#glitch(0.3, 0.2); break;
      case 'wake': this.#fx.wake = 0; this.#effects.startShock(); break;
      case 'glitch': this.#glitch(1, 0.45); break;
      case 'error': this.#fx.error = 1; this.#glitch(0.5, 0.25); break;
      default: console.warn('[holo] unknown pulse', kind);
    }
  }

  setCaption(text) {
    this.#stage.setCaption(text == null ? null : String(text));
  }

  setDisplayConfig(patch) {
    const prev = this.#display;
    this.#display = mergeDisplay(prev, patch);
    this.#applyDisplay(prev);
  }

  getDisplayConfig() {
    return cloneDisplay(this.#display);
  }

  setCalibrating(on) {
    this.#calibration.setActive(Boolean(on));
    if (!on) this.#flushConfig();
  }

  get info() {
    return { avatar: this.#avatar?.label ?? null, fps: this.#fps.value, quality: this.#display.quality };
  }

  get debug() {
    return {
      freeze: (overrides) => this.#freeze(overrides),
      locate: () => this.#locate(),
      mask: (on) => {
        this.#pipeline.uniforms.uMaskView.value = on ? 1 : 0;
      },
      visual: (m) => {
        this.#visualPin = m == null ? null : clamp01(m);
      },
      scene: () => ({
        ...this.#pipeline.lastExtra, memory: { ...this.#pipeline.renderer.info.memory },
        renderMs: Math.round(this.#frameCost.ms * 100) / 100, staging: this.#staging.p,
      }),
      bench: (n = 60) => this.#bench(n),
      info: () => ({
        ...this.info, frozen: Boolean(this.#frozen), load: this.#lastLoad, kind: this.#kind(), scene: this.scene,
        visual: this.#visual && { ...this.visual, startedAt: this.#visual.startedAt, formedAt: this.#visual.formedAt },
      }),
    };
  }

  #bench(n) {
    const pipeline = this.#pipeline;
    const gl = pipeline.renderer.getContext();
    const pixel = new Uint8Array(4);
    const view = this.#scenes.active ? this.#sceneView : null;
    pipeline.render(this.#avatarScene, this.#effectsScene, this.#camera, view);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    const t0 = performance.now();
    for (let i = 0; i < n; i++) {
      this.#scenes.update(1 / 30, 0);
      pipeline.render(this.#avatarScene, this.#effectsScene, this.#camera, view);
    }
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    return Math.round(((performance.now() - t0) / n) * 100) / 100;
  }

  #kind() {
    const avatar = this.#avatar;
    if (avatar?.isPhoto) return 'photo';
    if (avatar instanceof OrbAvatar) return 'orb';
    return avatar instanceof ProceduralAvatar ? 'procedural' : 'vrm';
  }

  #locate() {
    const f = this.#avatar?.features?.();
    if (!f) return null;
    const rect = this.#stage.canvas.getBoundingClientRect();
    const screen = (v) => {
      const n = v.clone().project(this.#camera);
      return { x: rect.left + ((n.x + 1) / 2) * rect.width, y: rect.top + ((1 - n.y) / 2) * rect.height };
    };
    const mouth = screen(f.mouth);
    const corners = f.mouthCorners.map(screen);
    const eyes = f.eyes.map(screen);
    return { mouth, mouthWidth: Math.abs(corners[1].x - corners[0].x), eyes, eyeDistance: Math.abs(eyes[1].x - eyes[0].x), chin: screen(f.chin) };
  }

  #freeze(o) {
    if (!o) {
      this.#frozen = null;
      return;
    }
    const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);
    const visemes = Object.fromEntries(VISEMES.map((v) => [v, clamp01(o.visemes?.[v])]));
    const pose = {
      state: STATES.includes(o.state) ? o.state : 'idle',
      breath: Math.max(-1, Math.min(1, num(o.breath))), lean: 0, sway: 0, energy: 0, blink: clamp01(o.blink),
      head: { yaw: num(o.head?.yaw) * DEG, pitch: num(o.head?.pitch) * DEG, roll: num(o.head?.roll) * DEG },
      gaze: { yaw: num(o.gaze?.yaw), pitch: num(o.gaze?.pitch) },
      emotion: Object.fromEntries(EMOTIONS.map((e) => [e, clamp01(o.emotion?.[e])])),
    };
    const level = o.level === undefined ? Math.max(0, ...Object.values(visemes)) : clamp01(o.level);
    this.#frozen = { pose, lips: { open: level, visemes }, time: num(o.time) };
    this.#fx.wake = 1;
    this.#fx.fade = this.#fx.fadeTo;
  }

  dispose() {
    if (this.#disposed) return;
    this.#disposed = true;
    this.#loadToken++;
    this.#stop();
    clearTimeout(this.#configTimer);
    for (const off of this.#cleanup) off();
    this.#calibration.dispose();
    if (this.#cast) this.#clearCast();
    this.#avatar?.dispose();
    this.#avatar = null;
    this.#scenes.dispose();
    this.#effects.dispose();
    this.#drawing.dispose();
    this.#pipeline.dispose();
    this.#stage.dispose();
  }
}

export async function createHologram(container, options = {}) {
  const holo = new Hologram(container, options);
  await holo.loadAvatar(holo.getDisplayConfig().avatar);
  return holo;
}
