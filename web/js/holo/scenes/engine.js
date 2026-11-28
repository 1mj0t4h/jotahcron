import * as THREE from '../../../vendor/holo-deps.js';
import { createKit, PALETTE, TRACK_COLORS, PERSONA_TRACK, BOX } from './kit.js';
import { sceneWindow, SCENE_SWAY_DEG, SCENE_SWAY_S } from './layout.js';
import { originNote } from './format.js';

const TYPE_RE = /^[a-z][a-z0-9_-]{0,39}$/;
const FALLBACK = 'tarjeta';
const FOV = 28;
const ELEVATION_DEG = 31;
const LOOK_AT = new THREE.Vector3(0, 0.2, 0);
const FIT_RADIUS = 1.2;
const CROSS_S = 0.4;
const OUT_S = 0.5;
const CUT_LOW = BOX.bottom - 0.4;
const CUT_HIGH = 2.0;
const DEG = Math.PI / 180;
const ease = (t) => { const x = Math.min(1, Math.max(0, t)); return x * x * (3 - 2 * x); };
const POSITION = new THREE.Vector3();
const QUATERNION = new THREE.Quaternion();
const SCALE = new THREE.Vector3();

export class SceneEngine {
  #onError;
  #getQuality;
  #anisotropy = 1;
  #modules = new Map();
  #current = null;
  #leaving = [];
  #pending = null;
  #token = 0;
  #time = 0;
  #region = { cx: 0.5, cy: 0.5, size: 0.8 };
  #aspect = 16 / 9;
  #labelScale = 1;

  constructor({ onError = () => {}, getQuality = () => 'medium', anisotropy = 1 } = {}) {
    this.#onError = onError;
    this.#getQuality = getQuality;
    this.#anisotropy = anisotropy;
    this.world = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(FOV, 16 / 9, 0.1, 40);
    const distance = FIT_RADIUS / Math.sin((FOV * DEG) / 2);
    this.camera.position.set(0, LOOK_AT.y + Math.sin(ELEVATION_DEG * DEG) * distance, Math.cos(ELEVATION_DEG * DEG) * distance);
    this.camera.lookAt(LOOK_AT);
    this.root = new THREE.Group();
    const sun = new THREE.DirectionalLight(0xfff1dc, 2.1);
    sun.position.set(-1.6, 3.2, 2.4);
    const back = new THREE.DirectionalLight(0xcfe4ff, 0.7);
    back.position.set(2, 1.6, -2.5);
    this.world.add(new THREE.HemisphereLight(0xeef6ff, 0x9a8460, 1.55), sun, back, this.root);
  }

  async show({ id, type, spec = null, data = null, persona = null, form = 0.6 } = {}) {
    const token = ++this.#token;
    const kind = TYPE_RE.test(String(type ?? '')) ? String(type) : FALLBACK;
    this.#pending = { id: id ?? kind, type: kind, since: 0 };
    let module = await this.#load(kind);
    if (token !== this.#token) return false;
    let slot = module && this.#build(module, kind, { id, spec, data, persona, form });
    if (!slot && kind !== FALLBACK) {
      module = await this.#load(FALLBACK);
      if (token !== this.#token) return false;
      slot = module && this.#build(module, FALLBACK, { id, spec, data, persona, form });
    }
    this.#pending = null;
    if (!slot) return false;
    if (this.#current) this.#retire(this.#current, CROSS_S);
    this.#current = slot;
    this.root.add(slot.group);
    return true;
  }

  clear({ instant = false } = {}) {
    this.#token++;
    this.#pending = null;
    if (this.#current) this.#retire(this.#current, instant ? 0 : OUT_S);
    this.#current = null;
    if (instant) for (const slot of this.#leaving.splice(0)) this.#dispose(slot);
  }

  get state() {
    const c = this.#current;
    if (this.#pending) return { id: this.#pending.id, type: this.#pending.type, phase: 'loading', seconds: 0 };
    if (c) return { id: c.id, type: c.type, phase: c.enter < 1 ? 'in' : 'on', seconds: Math.round(c.since * 10) / 10 };
    const l = this.#leaving[this.#leaving.length - 1];
    return l ? { id: l.id, type: l.type, phase: 'out', seconds: Math.round(l.since * 10) / 10 } : null;
  }

  get active() {
    return Boolean(this.#current || this.#leaving.length);
  }

  get shown() {
    return Boolean(this.#current);
  }

  get busy() {
    return Boolean(this.#current || this.#pending);
  }

  layout(region, aspect) {
    this.#region = { ...region };
    this.#aspect = aspect;
    this.#labelScale = aspect < 0.9 ? Math.min(1, Math.max(0.5, region.size / 0.86)) : 1;
    const w = sceneWindow(region);
    this.camera.setViewOffset(aspect, 1, w.x * aspect, w.y, w.w * aspect, w.h);
  }

  update(dt, voice = 0) {
    this.#time += dt;
    const t = this.#time;
    if (this.#pending) this.#pending.since += dt;
    this.root.rotation.y = Math.sin((t / SCENE_SWAY_S) * Math.PI * 2) * SCENE_SWAY_DEG * DEG;
    for (const slot of [...this.#leaving, this.#current]) {
      if (!slot) continue;
      slot.since += dt;
      slot.enter = Math.min(1, slot.since / slot.form);
      if (slot.out != null) slot.exit = slot.out <= 0 ? 1 : Math.min(1, slot.exit + dt / slot.out);
      const height = CUT_LOW + (CUT_HIGH - CUT_LOW) * ease(slot.enter) * (1 - ease(slot.exit));
      slot.plane.constant = height;
      const live = { t, since: slot.since, enter: slot.enter, exit: slot.exit, voice };
      try {
        slot.kit.update(t, dt, live);
        slot.inst.update?.(t, dt, live);
      } catch (error) {
        this.#onError(error);
        if (slot === this.#current) this.#current = null;
        this.#dispose(slot);
      }
    }
    for (const slot of this.#leaving.filter((s) => s.exit >= 1)) this.#dispose(slot);
    this.#sizeLabels();
  }

  dispose() {
    this.clear({ instant: true });
    this.#modules.clear();
  }

  #load(type) {
    if (!this.#modules.has(type)) {
      const url = new URL(`./${type}.js`, import.meta.url).href;
      this.#modules.set(type, import(url).catch((error) => {
        if (type !== FALLBACK) console.warn(`[holo] escena «${type}» sin módulo: se muestra una tarjeta`, error?.message ?? error);
        else this.#onError(error);
        this.#modules.delete(type);
        return null;
      }));
    }
    return this.#modules.get(type);
  }

  #build(module, type, { id, spec, data, persona, form }) {
    const create = module?.default ?? module?.create;
    if (typeof create !== 'function') return null;
    const quality = this.#getQuality();
    const kit = createKit(THREE, { quality, anisotropy: this.#anisotropy });
    const track = spec?.track ?? PERSONA_TRACK[persona] ?? 'C';
    const ctx = {
      THREE, kit, data: data ?? {}, spec: spec ?? { id, type, title: '' }, persona: persona ?? null, quality,
      track, accent: TRACK_COLORS[track] ?? PALETTE.cyan, palette: PALETTE,
    };
    let inst;
    try {
      inst = create(ctx);
      if (!inst?.object3d?.isObject3D) throw new Error(`la escena «${type}» no devolvió object3d`);
    } catch (error) {
      this.#onError(error);
      try { inst?.dispose?.(); } catch {  }
      kit.dispose();
      return null;
    }
    const group = new THREE.Group();
    group.add(inst.object3d);
    const note = originNote(data, type);
    if (note) {
      group.add(kit.label(note, { color: PALETTE.muted, pct: 2.6, at: [-0.75, BOX.bottom, 0.95], align: 'left', mark: false, delay: 0.6 }));
    }
    const plane = new THREE.Plane(new THREE.Vector3(0, -1, 0), CUT_LOW);
    group.traverse((o) => {
      for (const m of [o.material].flat()) if (m) m.clippingPlanes = [plane];
    });
    return {
      id: id ?? type, type, inst, kit, group, plane, form: Math.max(0.05, Number(form) || 0.6),
      since: 0, enter: 0, exit: 0, out: null,
    };
  }

  #retire(slot, seconds) {
    if (slot.out == null || seconds < slot.out) slot.out = seconds;
    if (!this.#leaving.includes(slot)) this.#leaving.push(slot);
    if (seconds <= 0) slot.exit = 1;
  }

  #dispose(slot) {
    this.#leaving = this.#leaving.filter((s) => s !== slot);
    slot.group.removeFromParent();
    try {
      slot.inst.dispose?.();
    } catch (error) {
      this.#onError(error);
    }
    slot.group.traverse((o) => {
      if (o.isInstancedMesh) o.dispose();
    });
    slot.kit.dispose();
  }

  #sizeLabels() {
    const p5 = this.camera.projectionMatrix.elements[5];
    if (!p5) return;
    this.world.updateMatrixWorld();
    const s = SCALE;
    for (const slot of [...this.#leaving, this.#current]) {
      for (const sprite of slot?.kit.labels ?? []) {
        sprite.parent?.matrixWorld.decompose(POSITION, QUATERNION, s);
        const h = (2 * (sprite.userData.pct / 100) * this.#labelScale) / p5 / (s.y || 1);
        sprite.scale.set(h * (sprite.userData.aspect ?? 1), h, 1);
      }
    }
  }
}
