import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createScenes } from '../../../web/js/app/device/scenes.js';
import { chooserStep, modesOf } from '../../../web/js/app/device/mode-chooser.js';

const VERTICAL = JSON.parse(readFileSync(fileURLToPath(new URL('../../../vertical/agrotech/vertical.json', import.meta.url)), 'utf8'));
for (const [track, persona] of Object.entries({ A: 'mateo', B: 'marina', C: 'bruno' })) VERTICAL.tracks[track].persona = persona;
const MODES = [{ id: 'normal', name: 'Normal', summary: 'Como siempre.' }, { id: 'agrotech', name: 'Agrotech', summary: VERTICAL.summary }];
const DATA = { lote: { nombre: 'La Esperanza' } };
const AGRO = { type: 'vertical', active: 'agrotech', modes: MODES, current: { ...VERTICAL, data: DATA, example: true }, problem: null };
const NORMAL = { type: 'vertical', active: 'normal', modes: MODES, current: null, problem: null };
const NAMES = { jota: 'Jota', mateo: 'Mateo', marina: 'Marina', bruno: 'Bruno' };
const flush = () => new Promise((resolve) => setImmediate(resolve));

function clock() {
  let t = 0;
  let next = 1;
  const timers = new Map();
  return {
    now: () => t,
    set(fn, ms) {
      const id = next++;
      timers.set(id, { at: t + ms / 1000, fn });
      return id;
    },
    clear(id) { timers.delete(id); },
    advance(s) {
      const end = t + s;
      for (;;) {
        let first = null;
        for (const [id, x] of timers) if (x.at <= end + 1e-9 && (!first || x.at < first[1].at)) first = [id, x];
        if (!first) break;
        timers.delete(first[0]);
        t = first[1].at;
        first[1].fn();
      }
      t = end;
    },
  };
}

function fakeHolo({ cannot = [] } = {}) {
  const calls = [];
  return {
    calls,
    showScene(args) {
      calls.push(['show', args.id, args]);
      return Promise.resolve(!cannot.includes(args.type));
    },
    clearScene(args) { calls.push(['clear', args?.instant === true]); },
    setTitle(text, seconds) { calls.push(['title', text, seconds]); },
    clearVisual() { calls.push(['clearVisual']); },
    get shows() { return calls.filter((c) => c[0] === 'show').map((c) => c[1]); },
    get clears() { return calls.filter((c) => c[0] === 'clear'); },
    get titles() { return calls.filter((c) => c[0] === 'title').map((c) => c[1]); },
  };
}

function setup({ config = {}, vertical = AGRO, persona = 'jota', holo = fakeHolo() } = {}) {
  const c = clock();
  const scenes = createScenes({ holo, config: { scenes: true, scene_min_s: 3, scene_linger_s: 4, scene_max_s: 45, ...config },
    nameOf: (id) => NAMES[id], now: c.now, setTimer: c.set, clearTimer: c.clear });
  scenes.setPersona(persona);
  scenes.setVertical(vertical);
  holo.calls.length = 0;
  return { scenes, holo, c };
}
const said = (turn, text) => ({ type: 'transcript', turn, role: 'user', text });
const chunk = (turn, text, extra = {}) => ({ turn, text, duration: 3, persona: 'jota', reaction: false, ...extra });

test('what the person says shows its scene at once, and it stays through the reply', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', '¿Va a llover esta semana?'));
  assert.deepEqual(holo.shows, ['clima']);
  const [, , args] = holo.calls.find((x) => x[0] === 'show');
  assert.equal(args.type, 'clima');
  assert.equal(args.spec, AGRO.current.scenes.find((s) => s.id === 'clima'));
  assert.equal(args.data, DATA);
  assert.equal(args.persona, 'jota');
  assert.equal(args.form, 0.6);
  assert.equal(scenes.scene.id, 'clima');
  for (let i = 0; i < 6; i++) {
    scenes.chunkStarted(chunk('t1', 'Sí, puede que sí, depende de cómo se den las cosas.'));
    c.advance(3);
  }
  assert.equal(holo.clears.length, 0);
  scenes.turnEnded('t1', false);
  c.advance(3.9);
  assert.equal(holo.clears.length, 0);
  c.advance(0.2);
  assert.deepEqual(holo.clears, [['clear', false]]);
  assert.equal(scenes.scene, null);
});

test('a reply shows its scene at the moment the word is spoken; the filler never counts', () => {
  const { scenes, holo, c } = setup();
  scenes.chunkStarted(chunk('t1', 'Mmm… el clima, la lluvia.', { reaction: true }));
  assert.deepEqual(holo.shows, []);
  const text = 'Para mañana se espera una helada fuerte.';
  scenes.chunkStarted(chunk('t1', text, { duration: 4 }));
  const at = (4 * text.indexOf('helada')) / text.length;
  c.advance(at - 0.6 - 0.05);
  assert.deepEqual(holo.shows, []);
  assert.equal(scenes.claims('t1'), true);
  c.advance(0.1);
  assert.deepEqual(holo.shows, ['clima']);
});

test('a different scene waits for the minimum; the same scene just stays', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', '¿Cómo está mi lote?'));
  c.advance(1);
  scenes.chunkStarted(chunk('t1', 'El lote viene bien.', { duration: 2 }));
  c.advance(0.5);
  assert.deepEqual(holo.shows, ['lote']);
  scenes.chunkStarted(chunk('t1', 'Helada.', { duration: 1 }));
  c.advance(1.4);
  assert.deepEqual(holo.shows, ['lote']);
  c.advance(0.2);
  assert.deepEqual(holo.shows, ['lote', 'clima']);
  assert.equal(holo.clears.length, 0, 'a replacement is one showScene, the renderer swaps');
  c.advance(10);
  scenes.chunkStarted(chunk('t1', 'Y el camión llega mañana.', { duration: 2 }));
  c.advance(2);
  assert.deepEqual(holo.shows, ['lote', 'clima', 'flete']);
});

test('nothing stays longer than the maximum', () => {
  const { scenes, holo, c } = setup({ config: { scene_max_s: 20 } });
  scenes.heard(said('t1', 'El clima'));
  for (let i = 0; i < 8; i++) {
    c.advance(3);
    scenes.chunkStarted(chunk('t1', 'El clima, el clima.', { duration: 1 }));
  }
  assert.deepEqual(holo.shows, ['clima']);
  assert.deepEqual(holo.clears, [['clear', false]]);
  assert.equal(scenes.scene, null);
});

test('a stopped reply takes its scene away at once, and a pending one never comes', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', 'Hablemos del flete'));
  c.advance(0.5);
  scenes.chunkStarted(chunk('t1', 'Y el precio de la soja también importa.', { duration: 3 }));
  scenes.turnEnded('t1', true);
  assert.deepEqual(holo.clears, [['clear', true]]);
  c.advance(10);
  assert.deepEqual(holo.shows, ['flete']);
  scenes.heard(said('t2', 'el puerto'));
  scenes.stop('t1');
  assert.equal(scenes.scene.id, 'puerto');
  scenes.stop();
  assert.equal(scenes.scene, null);
});

test('the server going idle with nothing playing starts the linger', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', 'El crédito del banco'));
  scenes.idle();
  c.advance(4.1);
  assert.deepEqual(holo.clears, [['clear', false]]);
});

test('normal mode, the option off, or no vertical: nothing shows and a scene on stage leaves', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', 'El margen'));
  scenes.setVertical(NORMAL);
  assert.deepEqual(holo.clears, [['clear', false]]);
  scenes.heard(said('t2', 'El margen'));
  scenes.chunkStarted(chunk('t2', 'El margen es bueno.'));
  c.advance(5);
  assert.deepEqual(holo.shows, ['margen']);
  assert.equal(scenes.claims('t2'), false);

  scenes.setVertical(AGRO);
  scenes.heard(said('t3', 'El seguro'));
  scenes.setConfig({ scenes: false });
  assert.equal(holo.clears.length, 2);
  scenes.heard(said('t4', 'El seguro'));
  assert.deepEqual(holo.shows, ['margen', 'seguro']);
  assert.equal(scenes.claims('t4'), false);

  scenes.setConfig({ scenes: true });
  scenes.setVertical({ ...AGRO, current: null });
  scenes.heard(said('t5', 'El seguro'));
  assert.deepEqual(holo.shows, ['margen', 'seguro']);
});

test('scenes come before drawings', () => {
  const { scenes, holo } = setup();
  scenes.heard(said('t1', 'Muéstrame una vaca'));
  assert.equal(scenes.claims('t1'), false);
  scenes.heard(said('t2', '¿Y el acopio?'));
  assert.equal(scenes.claims('t2'), true);
  assert.deepEqual(holo.calls.slice(0, 2).map((x) => x[0]), ['clearVisual', 'show'], 'a drawing on stage leaves first');
});

test('a renderer without scenes does nothing; one that cannot draw a type frees the turn', async () => {
  const bare = { calls: [], clearScene() { this.calls.push('clear'); }, setTitle() {} };
  const c = clock();
  const none = createScenes({ holo: bare, config: {}, now: c.now, setTimer: c.set, clearTimer: c.clear });
  none.setVertical(AGRO);
  none.heard(said('t1', 'el lote'));
  assert.equal(none.claims('t1'), false);
  assert.equal(none.scene, null);

  const { scenes, holo, c: c2 } = setup({ holo: fakeHolo({ cannot: ['caminos'] }) });
  scenes.heard(said('t1', 'El camino está cortado'));
  assert.equal(scenes.claims('t1'), true);
  await flush();
  assert.equal(scenes.claims('t1'), false);
  assert.equal(scenes.scene, null);
  scenes.heard(said('t1', 'El camino de tierra'));
  assert.deepEqual(holo.shows, ['caminos'], 'not asked again in that turn');
  scenes.heard(said('t3', 'El lote'));
  c2.advance(0.1);
  assert.deepEqual(holo.shows, ['caminos', 'lote']);
});

test('a scene the renderer refused once (the trio on screen) is asked for again in a later turn', async () => {
  let trio = true;
  const holo = fakeHolo();
  holo.showScene = (args) => {
    holo.calls.push(['show', args.id, args]);
    return Promise.resolve(!trio);
  };
  const { scenes } = setup({ holo });
  scenes.heard(said('t1', '¿Va a llover esta semana?'));
  await flush();
  assert.equal(scenes.scene, null);
  trio = false;
  scenes.heard(said('t2', '¿Y el pronóstico?'));
  await flush();
  assert.deepEqual(holo.shows, ['clima', 'clima']);
  assert.equal(scenes.scene?.id, 'clima');
  assert.equal(scenes.claims('t2'), true);
});

test('the title of the character: its track, or the vertical for the host', () => {
  const holo = fakeHolo();
  const c = clock();
  const scenes = createScenes({ holo, config: {}, nameOf: (id) => NAMES[id], now: c.now, setTimer: c.set, clearTimer: c.clear });
  scenes.setPersona('jota');
  assert.deepEqual(holo.titles, [], 'normal mode: no title');
  scenes.setVertical(AGRO);
  assert.deepEqual(holo.titles, ['Jota · Agrotech']);
  assert.equal(holo.calls.find((x) => x[0] === 'title')[2], 3.5);
  scenes.setVertical(AGRO);
  scenes.setPersona('jota');
  scenes.setPersona('mateo');
  scenes.setPersona('marina');
  scenes.setPersona('bruno');
  assert.deepEqual(holo.titles, ['Jota · Agrotech', 'Mateo · Logística', 'Marina · Finanzas', 'Bruno · General']);
  scenes.setVertical(NORMAL);
  scenes.setPersona('mateo');
  assert.equal(holo.titles.length, 4);
  scenes.setVertical(AGRO);
  assert.equal(holo.titles.at(-1), 'Mateo · Logística');
  scenes.setConfig({ scenes: false });
  scenes.setPersona('marina');
  assert.equal(holo.titles.at(-1), 'Marina · Finanzas', 'the title goes with the mode, not with the scenes');
});

test('a tie in a reply goes to the track of whoever says it', () => {
  const { scenes, holo, c } = setup();
  scenes.chunkStarted(chunk('t1', 'La póliza cubre heladas.', { persona: 'marina', duration: 1 }));
  c.advance(1);
  scenes.chunkStarted(chunk('t2', 'La póliza cubre heladas.', { persona: 'bruno', duration: 1 }));
  c.advance(5);
  assert.deepEqual(holo.shows, ['seguro', 'clima']);
});

test('the chooser: M and the arrows move, Enter or a number chooses, anything else closes', () => {
  assert.deepEqual(chooserStep({ index: 0, count: 2 }, 'm'), { index: 1 });
  assert.deepEqual(chooserStep({ index: 1, count: 2 }, 'm'), { index: 0 });
  assert.deepEqual(chooserStep({ index: 1, count: 2 }, 'arrowdown'), { index: 0 });
  assert.deepEqual(chooserStep({ index: 0, count: 2 }, 'arrowup'), { index: 1 });
  assert.deepEqual(chooserStep({ index: 1, count: 2 }, 'enter'), { choose: 1 });
  assert.deepEqual(chooserStep({ index: 0, count: 2 }, '2'), { choose: 1 });
  assert.deepEqual(chooserStep({ index: 0, count: 2 }, '1'), { choose: 0 });
  assert.deepEqual(chooserStep({ index: 0, count: 2 }, '7'), { index: 0 });
  assert.deepEqual(chooserStep({ index: 0, count: 2 }, 'escape'), { close: true });
  assert.deepEqual(chooserStep({ index: 0, count: 2 }, 's'), { close: true });
  assert.deepEqual(chooserStep({ index: 5, count: 2 }, 'enter'), { choose: 0 });
  assert.deepEqual(chooserStep({ index: 0, count: 0 }, 'enter'), { close: true });
});

test('the chooser always offers Normal first, so there is a way back', () => {
  assert.deepEqual(modesOf(AGRO).map((m) => m.id), ['normal', 'agrotech']);
  assert.deepEqual(modesOf({ modes: [{ id: 'agrotech', name: 'Agrotech' }] }).map((m) => m.id), ['normal', 'agrotech']);
  assert.deepEqual(modesOf(null).map((m) => m.name), ['Normal']);
});

test('the scene of the question stays through the reply, whatever else the reply names', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', '¿Cuántos camiones necesito?'));
  assert.deepEqual(holo.shows, ['flete']);
  c.advance(4);
  scenes.chunkStarted(chunk('t1', 'Necesitas 28 camiones para la cosecha.', { duration: 2 }));
  c.advance(2);
  scenes.chunkStarted(chunk('t1', 'El margen no cambia y el puerto queda a 62 kilómetros.', { duration: 3 }));
  c.advance(3);
  assert.deepEqual(holo.shows, ['flete']);
  assert.equal(scenes.scene.id, 'flete');
  scenes.turnEnded('t1', false);
  scenes.heard(said('t2', '¿Cuál es mi margen?'));
  c.advance(0.1);
  assert.deepEqual(holo.shows, ['flete', 'margen']);
  c.advance(4);
  scenes.chunkStarted(chunk('t2', 'por hectárea.', { duration: 1 }));
  c.advance(2);
  assert.deepEqual(holo.shows, ['flete', 'margen']);
});

test('a question that only names the lot lets the reply bring a particular scene, and not the other way', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', '¿Cómo está mi lote?'));
  c.advance(4);
  scenes.chunkStarted(chunk('t1', 'La floración llega el 12 de diciembre.', { duration: 2 }));
  c.advance(2);
  assert.deepEqual(holo.shows, ['lote', 'campana']);
  c.advance(4);
  scenes.chunkStarted(chunk('t1', 'Tu lote tiene 86,7 hectáreas de maíz.', { duration: 2 }));
  c.advance(3);
  assert.deepEqual(holo.shows, ['lote', 'campana']);
});

test('a reply to a question that named nothing shows the lot only on an empty stage', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', '¿Y qué me cuentas?'));
  assert.deepEqual(holo.shows, []);
  scenes.chunkStarted(chunk('t1', 'Tu lote tiene 86,7 hectáreas de maíz.', { duration: 2 }));
  c.advance(2);
  assert.deepEqual(holo.shows, ['lote']);
  c.advance(3);
  scenes.chunkStarted(chunk('t1', 'El pronóstico es de 38 milímetros.', { duration: 2 }));
  c.advance(2);
  assert.deepEqual(holo.shows, ['lote', 'clima']);
  c.advance(4);
  scenes.chunkStarted(chunk('t1', 'Eso es bueno para el lote.', { duration: 2 }));
  c.advance(3);
  assert.deepEqual(holo.shows, ['lote', 'clima']);
});

test('the greeting of a character who has just come brings no scene; its next reply does', () => {
  const { scenes, holo, c } = setup();
  scenes.heard(said('t1', 'Pásame con Mateo'));
  scenes.setPersona('mateo');
  scenes.chunkStarted(chunk('t1', 'Hola, soy Mateo.', { persona: 'mateo', duration: 1 }));
  scenes.chunkStarted(chunk('t1', 'Logística: fletes, acopio y puerto.', { persona: 'mateo', duration: 2 }));
  c.advance(5);
  assert.deepEqual(holo.shows, []);
  assert.equal(scenes.claims('t1'), true);
  scenes.chunkStarted(chunk('t2', 'Necesitas 28 camiones.', { persona: 'mateo', duration: 2 }));
  c.advance(2);
  assert.deepEqual(holo.shows, ['flete']);
  scenes.turnEnded('t2', false);
  c.advance(10);
  scenes.heard(said('t3', '¿Cuánto me sale el seguro?'));
  scenes.setPersona('marina');
  scenes.chunkStarted(chunk('t3', 'Finanzas: margen, precios, seguro y crédito.', { persona: 'marina', duration: 2 }));
  c.advance(3);
  assert.deepEqual(holo.shows, ['flete', 'seguro']);
  scenes.turnEnded('t3', false);
  c.advance(10);
  scenes.setPersona('bruno');
  scenes.chunkStarted(chunk('t4', 'Hola, soy Bruno.', { persona: 'bruno', duration: 1 }));
  scenes.chunkStarted(chunk('t4', 'General: el cultivo, el clima y la trazabilidad.', { persona: 'bruno', duration: 2 }));
  c.advance(3);
  assert.deepEqual(holo.shows, ['flete', 'seguro']);
  assert.equal(scenes.claims('t4'), true);
  scenes.chunkStarted(chunk('t5', 'Muéstrame eso.', { persona: 'bruno', duration: 1 }));
  assert.equal(scenes.claims('t5'), false, 'his next reply is a reply like any other');
});

test('a greeting keeps drawings out in a vertical only, also with the scenes switched off', () => {
  const off = setup({ config: { scenes: false } });
  off.scenes.setPersona('bruno');
  off.scenes.chunkStarted(chunk('t1', 'General: el cultivo, el clima y la trazabilidad.', { persona: 'bruno' }));
  assert.equal(off.scenes.claims('t1'), true);
  assert.deepEqual(off.holo.shows, []);
  const normal = setup({ vertical: { active: 'normal', current: null } });
  normal.scenes.setPersona('bruno');
  normal.scenes.chunkStarted(chunk('t1', 'Hola, soy Bruno.', { persona: 'bruno' }));
  assert.equal(normal.scenes.claims('t1'), false, 'normal mode draws as always');
});
