import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as THREE from '../../../web/vendor/holo-deps.js';
import { createKit, TRACK_COLORS } from '../../../web/js/holo/scenes/kit.js';
import { asWritten, short, shortPlace, season, innerPoint } from '../../../web/js/holo/scenes/_props-c.js';
import { insidePolygon, edgeDistance } from '../../../web/js/holo/scenes/kit.js';

const SCENES_DIR = fileURLToPath(new URL('../../../web/js/holo/scenes/', import.meta.url));
const SCENES = ['lote', 'satelite', 'sanidad', 'clima', 'campana', 'trazabilidad', 'cosecha', 'flete', 'acopio', 'puerto',
  'caminos', 'margen', 'precio', 'seguro', 'credito', 'compras'];

function fakeCanvas() {
  const canvas = { texts: [], _w: 0, _h: 0 };
  Object.defineProperty(canvas, 'width', { get: () => canvas._w, set: (v) => { canvas._w = v; canvas.texts = []; } });
  Object.defineProperty(canvas, 'height', { get: () => canvas._h, set: (v) => { canvas._h = v; canvas.texts = []; } });
  const ctx = {
    font: '', fillStyle: '', textBaseline: '',
    measureText: (s) => ({ width: String(s).length * 50 }),
    clearRect: () => { canvas.texts = []; },
    fillText: (s) => { canvas.texts.push(String(s)); },
    beginPath() {}, arc() {}, fill() {},
  };
  canvas.getContext = () => ctx;
  return canvas;
}
globalThis.document ??= { createElement: () => fakeCanvas() };

function payloads() {
  const dir = process.env.JOTAHCRON_SCENE_PAYLOADS;
  if (!dir) return [['ejemplo', JSON.parse(readFileSync(join(SCENES_DIR, 'ejemplo.json'), 'utf8'))]];
  return readdirSync(dir).filter((f) => f.endsWith('.json')).sort()
    .map((f) => [f.replace(/\.json$/, ''), JSON.parse(readFileSync(join(dir, f), 'utf8'))]);
}

async function run(type, message, seconds = 8) {
  const { default: create } = await import(`../../../web/js/holo/scenes/${type}.js`);
  const spec = message.current.scenes.find((s) => s.type === type) ?? { id: type, type, track: 'C', title: '' };
  const kit = createKit(THREE, { quality: 'medium' });
  const ctx = { THREE, kit, data: message.current.data, spec, persona: 'jota', quality: 'medium', track: spec.track,
    accent: TRACK_COLORS[spec.track], palette: kit.PALETTE };
  const inst = create(ctx);
  for (let t = 0; t <= seconds; t += 0.25) {
    const live = { t, since: t, enter: Math.min(1, t / 0.6), exit: 0, voice: 0.3 };
    kit.update(t, 0.25, live);
    inst.update?.(t, 0.25, live);
  }
  const chips = kit.labels.map((s) => s.material.map.image.texts.slice());
  return { inst, kit, chips };
}

const crops = (object3d) => {
  let n = 0;
  object3d.traverse((o) => { if (o.isInstancedMesh && o.material?.customProgramCacheKey?.() === 'kit-crop') n++; });
  return n;
};

for (const [name, message] of payloads()) {
  const data = message.current.data;
  test(`every scene builds and its chips read right: ${name}`, async () => {
    for (const type of SCENES) {
      const { inst, kit, chips } = await run(type, message);
      const where = `${name} / ${type}`;
      assert.ok(inst.object3d?.isObject3D, where);
      assert.ok(chips.length <= 4, `${where}: ${chips.length} chips`);
      const mains = chips.map((c) => c[0]);
      assert.equal(new Set(mains).size, mains.length, `${where}: two chips say the same: ${mains}`);
      for (const [main, sub] of chips) {
        for (const text of [main, sub].filter((x) => x != null)) {
          assert.ok(text.trim(), `${where}: an empty chip`);
          assert.doesNotMatch(text, /NaN|undefined|null|Infinity|–/, `${where}: «${text}»`);
          assert.doesNotMatch(text, /(^|[^\d,.])1[  ](camiones|días|silobolsas|toneladas)/, `${where}: «${text}»`);
          assert.doesNotMatch(text, /día -\d/, `${where}: «${text}»`);
        }
        assert.ok(main.length <= 30, `${where}: a long chip «${main}»`);
        assert.ok(sub == null || sub.length <= 50, `${where}: a long second line «${sub}»`);
      }
      if (['lote', 'sanidad', 'clima', 'campana', 'seguro'].includes(type)) {
        const harvest = data.campana.etapas.find((e) => e.nombre === 'cosecha').fecha;
        const bare = data.campana.calculos.dias_desde_siembra < 0 || data.campana.calculos.hoy > harvest;
        assert.equal(crops(inst.object3d), bare ? 0 : 1, `${where}: ${bare ? 'a crop out of season' : 'no crop'}`);
      }
      kit.dispose();
    }
  });

  test(`the scenes say the lot's own numbers as the character does: ${name}`, async () => {
    const text = async (type) => (await run(type, message)).chips.flat().filter(Boolean).join(' | ');
    const lote = data.lote;
    const ha = String(lote.hectareas).replace('.', ',');
    if (lote.hectareas < 1000) assert.match(await text('lote'), new RegExp(`(^| )${ha}[  ]ha`), `lote: ${ha} ha`);
    const price = data.finanzas.precio_us_t;
    if (price < 1000) assert.match(await text('precio'), new RegExp(`(^| )${String(price).replace('.', ',')}[  ]`), 'precio');
    const caminos = await text('caminos');
    if (data.logistica.acopio.km_de_tierra === 0) {
      assert.match(caminos, /todo asfaltado/);
      assert.doesNotMatch(caminos, /de tierra|corta el camino/);
    } else {
      assert.match(caminos, /de tierra/);
    }
    const campana = await text('campana');
    const calc = data.campana.calculos;
    if (calc.dias_a_cosecha > 0) assert.match(campana, new RegExp(`(^| )${calc.dias_a_cosecha}[  ]días? \\| hasta cosecha`));
    else assert.doesNotMatch(campana, /\b0 días/);
  });
}

test('decimals as written, at most two', () => {
  assert.equal(asWritten(152.35), 2);
  assert.equal(asWritten(9.5), 1);
  assert.equal(asWritten(12), 0);
  assert.equal(asWritten(0.1 + 0.2), 1);
  assert.equal(asWritten(1 / 3), 2);
  assert.equal(asWritten('x'), 0);
});

test('long texts are cut to fit a chip', () => {
  assert.equal(short('La Herradura', 18), 'La Herradura');
  assert.equal(short('Lote La Esperanza Norte de los Hermanos Rodríguez', 18), 'Lote La Esperanza…');
  assert.equal(short('El puerto de Bahía Blanca, terminal de cereales', 40), 'El puerto de Bahía Blanca');
  assert.equal(shortPlace('Colonia Belgrano, departamento San Martín, Santa Fe', 28), 'Colonia Belgrano, Santa Fe');
  assert.equal(shortPlace('Casilda, Santa Fe', 28), 'Casilda, Santa Fe');
  assert.ok(short('a'.repeat(80), 20).length <= 20);
});

test('the crop as the season has it', () => {
  assert.deepEqual(season({ campana: { calculos: { dias_desde_siembra: -18, avance_pct: 0 } } }), { crop: false });
  assert.deepEqual(season({ campana: { calculos: { dias_desde_siembra: 0, avance_pct: 0 } } }), { stage: 0 });
  assert.deepEqual(season({ campana: { calculos: { dias_desde_siembra: 80, avance_pct: 43 } } }), { stage: 0.43 });
  const harvest = [{ nombre: 'siembra', fecha: '2026-09-07' }, { nombre: 'cosecha', fecha: '2027-03-10' }];
  assert.deepEqual(season({ campana: { etapas: harvest, calculos: { hoy: '2027-03-10', dias_desde_siembra: 184, avance_pct: 100 } } }), { stage: 1 });
  assert.deepEqual(season({ campana: { etapas: harvest, calculos: { hoy: '2027-04-02', dias_desde_siembra: 207, avance_pct: 100 } } }), { crop: false });
  assert.deepEqual(season({}), {});
});

test('a pin stands inside a concave lot', () => {
  const kit = { insidePolygon, edgeDistance };
  const square = [[0, 0], [1, 0], [1, 1], [0, 1]];
  assert.deepEqual(innerPoint(kit, square), [0.5, 0.5]);
  const ell = [[0, 0], [0.45, 0], [0.45, 0.55], [1, 0.55], [1, 1], [0.25, 1], [0.25, 0.75], [0, 0.7]];
  const [x, z] = innerPoint(kit, ell);
  assert.ok(insidePolygon(x, z, ell) && edgeDistance(x, z, ell) > 0.1, `${x}, ${z}`);
});
