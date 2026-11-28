import test from 'node:test';
import assert from 'node:assert/strict';
import { formatNumber, formatUnit, formatMoney, formatDelta, formatDate, isExample, exampleMark, originNote } from '../../../web/js/holo/scenes/format.js';
import { sceneLayout, stagedPlace, avatarWindow, sceneWindow, placeV, sceneRect } from '../../../web/js/holo/scenes/layout.js';
import { offsetPolygon, convexHull, insidePolygon, edgeDistance, cropKind, createKit } from '../../../web/js/holo/scenes/kit.js';
import * as THREE from '../../../web/vendor/holo-deps.js';
import { register } from 'node:module';
import { SceneEngine } from '../../../web/js/holo/scenes/engine.js';

const FIXTURES = {
  zztestok: 'export default ({ THREE }) => ({ object3d: new THREE.Group() });',
  zztestexit: `export default ({ THREE }) => ({ object3d: new THREE.Group(),
    update(t, dt, live) { if (live.exit > 0) throw new Error('falla al salir'); } });`,
  zztestupdate: `export default ({ THREE }) => ({ object3d: new THREE.Group(),
    update(t, dt, live) { if (live.since > 0.1) throw new Error('falla en update'); } });`,
  zztestinst: `export default ({ THREE }) => { const g = new THREE.Group();
    g.add(new THREE.InstancedMesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial(), 4)); return { object3d: g }; };`,
  zztestslow: `await new Promise((r) => setTimeout(r, 80));
    export default ({ THREE }) => ({ object3d: new THREE.Group() });`,
};
register('data:text/javascript,' + encodeURIComponent(`
  const FIXTURES = ${JSON.stringify(FIXTURES)};
  export async function resolve(specifier, context, next) {
    const m = /\\/scenes\\/(zztest[a-z]+)\\.js$/.exec(specifier);
    if (m && FIXTURES[m[1]]) return { url: 'data:text/javascript,' + encodeURIComponent(FIXTURES[m[1]]), shortCircuit: true };
    return next(specifier, context);
  }`));

const sp = (s) => s.replace(/ /g, ' ');
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test('numbers read the way they are said in Argentina', () => {
  assert.equal(sp(formatUnit(86.7, 'ha')), '86,7 ha');
  assert.equal(formatNumber(12355), '12.355');
  assert.equal(sp(formatUnit(8.1, '%')), '8,1 %');
  assert.equal(formatNumber(824), '824');
  assert.equal(formatNumber(1234567.891, 2), '1.234.567,89');
  assert.equal(formatNumber(-30), '-30');
  assert.equal(formatNumber(0.5), '0,5');
  assert.equal(formatNumber(9.96), '10');
  assert.equal(formatNumber(43.6), '43,6');
  assert.equal(formatNumber(437.6), '438');
  assert.equal(formatNumber(-0.01, 1), '0,0');
  assert.equal(formatNumber('x'), '–');
  assert.equal(sp(formatMoney(12355)), '12.355 US$');
  assert.equal(sp(formatMoney(5.5, 'US$', 1)), '5,5 US$');
  assert.equal(sp(formatDelta(4.2, '%')), '+4,2 %');
  assert.equal(sp(formatDelta(-30, '%')), '-30 %');
  assert.equal(sp(formatDate('2026-12-12')), '12 dic');
  assert.equal(formatDate('mañana'), 'mañana');
});

test('a scene says whether its data is an example or where a real lot\'s data comes from', () => {
  const example = { ejemplo: true };
  const own = { ejemplo: false };
  const real = { ejemplo: false, fuente: { nombre: 'LoTestigo', nota: 'datos abiertos de la NASA' },
    de_ejemplo: ['lote.rinde_esperado_t_ha', 'campana.tareas', 'monitoreo.zonas', 'clima.pronostico', 'logistica', 'finanzas'] };
  for (const type of ['lote', 'clima', 'flete', 'margen', 'una-escena-nueva']) {
    assert.equal(originNote(example, type), 'datos de ejemplo');
    assert.equal(originNote(own, type), null);
  }
  for (const type of ['lote', 'satelite', 'clima', 'campana', 'trazabilidad', 'tarjeta']) {
    assert.equal(originNote(real, type), 'datos abiertos de la NASA', type);
  }
  for (const type of ['sanidad', 'cosecha', 'flete', 'acopio', 'puerto', 'caminos', 'margen', 'precio', 'seguro', 'credito', 'compras']) {
    assert.equal(originNote(real, type), 'datos de ejemplo', type);
  }
  assert.equal(originNote(null, 'lote'), null);
  assert.equal(originNote({ fuente: { nota: 7 } }, 'lote'), null);
  assert.equal(isExample(real, 'finanzas.precio_us_t'), true);
  assert.equal(isExample(real, 'clima.pronostico'), true);
  assert.equal(isExample(real, 'clima'), false);
  assert.equal(isExample(real, 'monitoreo'), false);
  assert.equal(isExample(example, 'lote'), true);
  assert.equal(exampleMark(real, 'clima.pronostico'), ' · ejemplo');
  assert.equal(exampleMark(real, 'clima'), '');
  assert.equal(exampleMark(example, 'clima.pronostico'), '');
  assert.equal(exampleMark(own, 'clima.pronostico'), '');
});

const CASES = [['single', 16 / 9], ['pepper', 16 / 9], ['single', 4 / 3], ['single', 21 / 9], ['single', 0.46], ['single', 1],
  ['pyramid', 1], ['fan', 1]];

test('the scene and the small character stay on the source image', () => {
  for (const [mode, aspect] of CASES) {
    const { scene, avatar } = sceneLayout(mode, aspect);
    const r = sceneRect(scene, aspect);
    assert.ok(r.left >= -0.001 && r.right <= 1.001 && r.top >= -0.001 && r.bottom <= 1.001, `${mode} ${aspect}: scene ${JSON.stringify(r)}`);
    assert.ok(avatar.s > 0.3 && avatar.s < 0.6, `${mode} ${aspect}: character size ${avatar.s}`);
    assert.ok(avatar.y + avatar.s <= 1.001 && avatar.y >= 0, `${mode} ${aspect}: character off the bottom`);
    const mx = avatar.x + avatar.s / 2;
    const top = avatar.y + avatar.s * 0.2;
    assert.ok(mx > r.right || top > r.bottom - 0.08, `${mode} ${aspect}: the character sits inside the scene`);
  }
});

test('the character moves smoothly from home (p 0) to its small place (p 1)', () => {
  const place = sceneLayout('single', 16 / 9).avatar;
  assert.deepEqual(stagedPlace(place, 0), { x: 0, y: 0, s: 1 });
  const end = stagedPlace(place, 1);
  close(end.x, place.x);
  close(end.y, place.y);
  close(end.s, place.s);
  const mid = stagedPlace(place, 0.5);
  assert.ok(mid.s < 1 && mid.s > place.s);
  assert.deepEqual(stagedPlace(place, 2), stagedPlace(place, 1));
});

test('the view windows map the frames where the layout says', () => {
  const place = { x: 0.6, y: 0.55, s: 0.45 };
  const w = avatarWindow(place);
  close(w.x + place.x * w.w, 0);
  close(w.x + (place.x + place.s) * w.w, 1);
  close(w.y + (place.y + place.s) * w.h, 1);
  const region = { cx: 0.42, cy: 0.54, size: 0.8 };
  const v = sceneWindow(region);
  close(v.x + region.cx * v.w, 0.5);
  close(v.y + region.cy * v.h, 0.5);
  close(v.h, 1 / region.size);
  close(placeV(0, { x: 0, y: 0.6, s: 0.4 }), 0);
  close(placeV(1, { x: 0, y: 0.6, s: 0.4 }), 0.4);
  close(placeV(0.3, { x: 0, y: 0, s: 1 }), 0.3);
});

test('polygons: grown outward, hulled, tested', () => {
  const square = [[0, 0], [1, 0], [1, 1], [0, 1]];
  for (const poly of [square, [...square].reverse()]) {
    const grown = offsetPolygon(poly, 0.1);
    for (const [x, z] of poly) assert.ok(insidePolygon(x * 0.98 + 0.01, z * 0.98 + 0.01, grown));
    assert.ok(grown.some(([x]) => x < 0) && grown.some(([x]) => x > 1));
  }
  const hull = convexHull([...square, [0.5, 0.5], [0.2, 0.8], [2, 0.5]]);
  assert.equal(hull.length, 5);
  assert.ok(insidePolygon(0.5, 0.5, square) && !insidePolygon(1.5, 0.5, square));
  close(edgeDistance(0.5, 0.5, square), 0.5);
  assert.equal(cropKind('Maíz'), 'maiz');
  assert.equal(cropKind('soja de segunda'), 'soja');
  assert.equal(cropKind('trigo'), 'generico');
  assert.equal(cropKind(undefined), 'generico');
});

const step = (engine, seconds, dt = 1 / 30) => {
  for (let t = 0; t < seconds; t += dt) engine.update(dt, 0);
};

test('a scene that throws while it leaves goes at once and does not hold up the others', async () => {
  const errors = [];
  const engine = new SceneEngine({ onError: (e) => errors.push(e.message) });
  assert.equal(await engine.show({ id: 'a', type: 'zztestexit' }), true);
  step(engine, 1);
  engine.clear();
  step(engine, 1);
  assert.deepEqual(errors, ['falla al salir']);
  assert.equal(engine.state, null);
  assert.equal(engine.active, false);
  assert.equal(engine.root.children.length, 0);
  assert.equal(await engine.show({ id: 'a', type: 'zztestexit' }), true);
  step(engine, 1);
  assert.equal(await engine.show({ id: 'b', type: 'zztestok' }), true);
  step(engine, 1);
  assert.equal(errors.length, 2);
  assert.equal(engine.state.id, 'b');
  assert.equal(engine.state.phase, 'on');
  assert.equal(engine.root.children.length, 1);
});

test('a scene that throws in update goes, and a scene still loading still comes', async () => {
  const errors = [];
  const engine = new SceneEngine({ onError: (e) => errors.push(e.message) });
  assert.equal(await engine.show({ id: 'u', type: 'zztestupdate' }), true);
  step(engine, 0.05);
  const loading = engine.show({ id: 's', type: 'zztestslow' });
  assert.equal(engine.state.phase, 'loading');
  step(engine, 0.2);
  assert.deepEqual(errors, ['falla en update']);
  assert.equal(await loading, true);
  step(engine, 1);
  assert.equal(engine.state.id, 's');
  assert.equal(engine.state.phase, 'on');
  assert.equal(engine.root.children.length, 1);
});

test('show and clear in any order: the last call wins and every promise settles', async () => {
  const engine = new SceneEngine();
  const first = engine.show({ id: 's', type: 'zztestslow' });
  const second = engine.show({ id: 'o', type: 'zztestok' });
  assert.equal(await second, true);
  assert.equal(await first, false);
  assert.equal(engine.state.id, 'o');
  const third = engine.show({ id: 's', type: 'zztestslow' });
  engine.clear();
  assert.equal(engine.state.phase, 'out');
  assert.equal(await third, false);
  step(engine, 1);
  assert.equal(engine.state, null);
  assert.equal(engine.root.children.length, 0);
});

test('a disposed kit gives the canvases of its labels back at once (WebKit frees them only on garbage collection)', () => {
  const canvases = [];
  const context = new Proxy({}, { get: (o, k) => (k === 'measureText' ? (s) => ({ width: String(s).length * 50 }) : () => {}), set: () => true });
  globalThis.document = { createElement: () => { const c = { width: 300, height: 150, getContext: () => context }; canvases.push(c); return c; } };
  try {
    const kit = createKit(THREE);
    kit.label('86,7 ha', { sub: 'Lote de prueba' });
    kit.counter(824, { unit: 't' });
    assert.equal(canvases.length, 2);
    assert.ok(canvases.every((c) => c.width > 0 && c.height > 0));
    kit.dispose();
    assert.ok(canvases.every((c) => c.width === 0 && c.height === 0));
    assert.equal(kit.labels.length, 0);
  } finally {
    delete globalThis.document;
  }
});

test('a scene that leaves frees the GPU buffers of its instanced meshes (three.js frees them only on dispose)', async () => {
  const engine = new SceneEngine();
  assert.equal(await engine.show({ id: 'i', type: 'zztestinst' }), true);
  const meshes = [];
  engine.root.traverse((o) => o.isInstancedMesh && meshes.push(o));
  assert.equal(meshes.length, 1);
  let disposed = 0;
  meshes[0].addEventListener('dispose', () => disposed++);
  engine.clear();
  step(engine, 1);
  assert.equal(disposed, 1);
  assert.equal(engine.root.children.length, 0);
});
