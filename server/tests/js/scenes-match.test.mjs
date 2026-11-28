import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  chooseScene, createSceneLexicon, findSceneMentions, normalizeSceneConfig, roleTitle, trackOf, DEFAULTS,
} from '../../../web/js/app/device/scenes-match.js';

const VERTICAL = JSON.parse(readFileSync(fileURLToPath(new URL('../../../vertical/agrotech/vertical.json', import.meta.url)), 'utf8'));
for (const [track, persona] of Object.entries({ A: 'mateo', B: 'marina', C: 'bruno' })) VERTICAL.tracks[track].persona = persona;
const lex = createSceneLexicon(VERTICAL.scenes);
const TRACK = { jota: null, mateo: 'A', marina: 'B', bruno: 'C' };
const scene = (text, who = 'jota') => chooseScene(text, lex, { track: TRACK[who] })?.scene.id ?? null;

const CASES = [
  ['¿Cómo está mi lote?', 'lote'],
  ['Tengo 120 hectáreas de maíz', 'lote'],
  ['¿Cómo está el lote?', 'lote'],
  ['Los lotes del norte', 'lote'],
  ['Muéstrame mis lotes', 'lotes'],
  ['¿Qué lotes tengo?', 'lotes'],
  ['Tienes tres lotes: Casilda, 86,7 hectáreas de maíz', 'lotes'],
  ['El de Rosario', 'lote'],
  ['Dime todo sobre el lote de Tandil', 'lote'],
  ['Casilda', 'lote'],
  ['Las imágenes satelitales de Sentinel', 'satelite'],
  ['¿De dónde salen los datos?', 'satelite'],
  ['Lo vemos desde el espacio con los satélites', 'satelite'],
  ['El NDVI muestra una zona baja en el lote norte', 'sanidad'],
  ['Hay plagas y malezas en el maíz', 'sanidad'],
  ['¿Cómo viene el cultivo?', 'sanidad'],
  ['Hay estrés hídrico en la zona', 'sanidad'],
  ['¿Va a llover esta semana?', 'clima'],
  ['Pronóstico de heladas para el fin de semana', 'clima'],
  ['Llovieron 30 milímetros', 'clima'],
  ['Me preocupa la sequía', 'clima'],
  ['PRONÓSTICO del CLIMA', 'clima'],
  ['Las tormentas de esta semana', 'clima'],
  ['¿Cuándo cosecho?', 'campana'],
  ['¿Cuánto falta para la floración?', 'campana'],
  ['La campaña viene bien', 'campana'],
  ['¿De dónde viene este grano?', 'trazabilidad'],
  ['Quiero la trazabilidad del lote al puerto', 'trazabilidad'],
  ['El certificado de origen', 'trazabilidad'],
  ['La cosechadora entra el lunes', 'cosecha'],
  ['Los contratistas y las máquinas', 'cosecha'],
  ['Necesito tres camiones para sacar la cosecha', 'flete'],
  ['Mandá la carta de porte', 'flete'],
  ['¿Cuánto sale la tarifa por kilómetro?', 'flete'],
  ['Prefiero almacenar en la cooperativa', 'acopio'],
  ['Lo guardo en silobolsas', 'acopio'],
  ['El barco carga en Gran Rosario', 'puerto'],
  ['El turno de descarga en la terminal', 'puerto'],
  ['El camino está intransitable por el barro', 'caminos'],
  ['Los caminos rurales están cortados', 'caminos'],
  ['¿Cuál es el rinde de indiferencia?', 'margen'],
  ['¿Cuánto gano este año?', 'margen'],
  ['Pasame los números', 'margen'],
  ['Un número más: el costo del alquiler', 'margen'],
  ['Las cotizaciones de hoy', 'precio'],
  ['Necesito un forward', 'precio'],
  ['Quiero asegurar el lote contra granizo', 'seguro'],
  ['¿Qué tasa tiene el crédito del banco?', 'credito'],
  ['Hay que pagar la cuota del préstamo', 'credito'],
  ['Podemos hacer una compra conjunta de fertilizantes', 'compras'],
  ['Ahorro en semillas e insumos', 'compras'],
];

const NOTHING = [
  'Hola, ¿cómo estás?', 'Contame un chiste', '¿Qué hora es?', 'Me gusta el fútbol', 'Buenos días, Jota',
  'Gracias por todo', '¿Cuál es la capital de Francia?', 'Mmm…', 'Ok…', 'Muéstrame una vaca', '', 'Sí, claro.',
];

test('about forty sentences name the scene they are about', () => {
  for (const [text, want] of CASES) assert.equal(scene(text), want, text);
});

test('unrelated sentences name nothing', () => {
  for (const text of NOTHING) assert.equal(scene(text), null, text);
});

test('a phrase counts 2 and a word 1, and the words of a phrase do not count again', () => {
  const m = findSceneMentions('¿Va a llover? Hay un lote', lex);
  assert.deepEqual(m.map((x) => [lex.scenes[x.scene].id, x.points]), [['clima', 2], ['lote', 1]]);
  assert.deepEqual(findSceneMentions('¿Cómo viene el cultivo?', lex).map((x) => lex.scenes[x.scene].id), ['sanidad']);
  assert.equal(scene('La cosechadora y la tolva: ¿va a llover?'), 'clima');
  assert.equal(scene('La cosechadora, la tolva y la trilla: ¿va a llover?'), 'cosecha');
  assert.equal(scene('Lote de maíz y soja en mi lote: ¿va a llover?'), 'clima');
  assert.equal(scene('El lote: ¿va a llover? ¿y helada?'), 'clima');
});

test('a tie goes to the track of whoever speaks, then to the order of the file', () => {
  assert.equal(scene('¿Qué precio tiene el flete?', 'marina'), 'precio');
  assert.equal(scene('¿Qué precio tiene el flete?', 'mateo'), 'flete');
  assert.equal(scene('¿Qué precio tiene el flete?', 'jota'), 'flete');
  assert.equal(scene('¿Me conviene vender ahora o guardar en silobolsa?', 'marina'), 'precio');
  assert.equal(scene('¿Me conviene vender ahora o guardar en silobolsa?', 'mateo'), 'acopio');
  assert.equal(scene('La póliza cubre heladas', 'marina'), 'seguro');
  assert.equal(scene('La póliza cubre heladas', 'bruno'), 'clima');
});

test('plurals, accents and capitals are folded; the scene starts at its first mention', () => {
  assert.equal(scene('LOS CAMIONES'), 'flete');
  assert.equal(scene('las enfermedades del trigo'), 'sanidad');
  assert.equal(scene('los sensores'), 'satelite');
  assert.equal(scene('Las terminales portuarias'), 'puerto');
  const text = 'Mañana puede haber una helada fuerte.';
  const hit = chooseScene(text, lex);
  assert.equal(hit.scene.id, 'clima');
  assert.equal(hit.start, text.indexOf('helada'));
  assert.equal(hit.end, text.indexOf('helada') + 'helada'.length);
  assert.equal(hit.scene, VERTICAL.scenes.find((s) => s.id === 'clima'));
});

test('no scenes, no lexicon: nothing matches', () => {
  assert.equal(chooseScene('el lote', createSceneLexicon(null)), null);
  assert.equal(chooseScene('el lote', createSceneLexicon([])), null);
  assert.equal(chooseScene('el lote', null), null);
});

test('the track of each character and its title', () => {
  const current = { ...VERTICAL };
  assert.equal(trackOf(current, 'mateo'), 'A');
  assert.equal(trackOf(current, 'marina'), 'B');
  assert.equal(trackOf(current, 'bruno'), 'C');
  assert.equal(trackOf(current, 'jota'), null);
  assert.equal(roleTitle(current, 'mateo', 'Mateo'), 'Mateo · Logística');
  assert.equal(roleTitle(current, 'marina', 'Marina'), 'Marina · Finanzas');
  assert.equal(roleTitle(current, 'bruno', 'Bruno'), 'Bruno · General');
  assert.equal(roleTitle(current, 'jota', 'Jota'), 'Jota · Agrotech');
  assert.equal(roleTitle(null, 'jota', 'Jota'), null);
});

test('the scene settings take their defaults when missing or broken', () => {
  assert.deepEqual(normalizeSceneConfig(undefined), { ...DEFAULTS });
  assert.deepEqual(normalizeSceneConfig({ scenes: false, scene_min_s: 'x', scene_linger_s: -3, scene_max_s: 1e9 }),
    { scenes: false, scene_min_s: 3, scene_linger_s: 0, scene_max_s: 900 });
  assert.equal(normalizeSceneConfig({ scene_min_s: 10, scene_max_s: 5 }).scene_max_s, 10);
});

test('the lot is the general scene: it shows only when nothing else is named', () => {
  assert.equal(scene('¿Cómo está mi lote?', 'jota'), 'lote');
  assert.equal(scene('¿Cuántas hectáreas de maíz tengo?', 'marina'), 'lote');
  assert.equal(scene('¿Cuál es el margen de mi lote?', 'jota'), 'margen');
  assert.equal(scene('¿Cuál es mi margen por hectárea?', 'bruno'), 'margen');
  assert.equal(scene('El vigor es bueno en el 64 por ciento del lote', 'bruno'), 'sanidad');
  assert.equal(scene('Necesitas 28 camiones para sacar las 824 toneladas de maíz', 'jota'), 'flete');
});

test('everyday words do not bring a scene: they only count inside a phrase about the field', () => {
  for (const text of ['¿Estás seguro?', 'Seguro que sí', 'Estamos en Rosario', 'Me voy de viaje', 'En el futuro veremos',
    '¿Qué fecha es hoy?', 'No tengo acceso a eso', 'Las plantas crecen', 'Hay espacio de sobra', '¡Salud!']) {
    assert.equal(scene(text, 'jota'), null, text);
  }
  assert.equal(scene('¿Cuánto sale el seguro?', 'jota'), 'seguro');
  assert.equal(scene('¿Tengo seguro contra granizo?', 'jota'), 'seguro');
  assert.equal(scene('¿Cuál es la zona a revisar?', 'jota'), 'sanidad');
  assert.equal(scene('¿Y el mercado de futuros?', 'jota'), 'precio');
  assert.equal(scene('¿Cuánto pago de flete?', 'jota'), 'flete');
  assert.equal(scene('¿Cuánto me cuesta el flete al puerto?', 'jota'), 'flete');
});

test('the harvest is the season for the host and the field characters, and the machines for logistics', () => {
  assert.equal(scene('La cosecha será el 10 de marzo', 'jota'), 'campana');
  assert.equal(scene('La cosecha será el 10 de marzo', 'bruno'), 'campana');
  assert.equal(scene('La cosecha arranca con dos máquinas', 'mateo'), 'cosecha');
  assert.equal(scene('¿Cuántos días de cosecha son?', 'jota'), 'cosecha');
  assert.equal(scene('¿Qué pasa con el camino si llueve?', 'jota'), 'caminos');
});

test('the sentence table: each sentence shows the scene a person expects, and everyday talk shows none', () => {
  const table = JSON.parse(readFileSync(fileURLToPath(new URL('../data/scene_sentences.json', import.meta.url)), 'utf8'));
  const misses = [];
  const rate = {};
  for (const s of table.sentences) {
    assert.ok(s.who in TRACK, `unknown character ${s.who}`);
    const want = s.want == null ? [null] : [].concat(s.want);
    for (const id of want) assert.ok(id === null || VERTICAL.scenes.some((x) => x.id === id), `unknown scene ${id}`);
    const got = scene(s.text, s.who);
    const hit = want.includes(got);
    const r = rate[s.kind] ??= { n: 0, hit: 0 };
    r.n++;
    if (hit) r.hit++;
    if (!hit && !s.known) misses.push(`${s.who}: «${s.text}» wants ${want.join(' or ')}, got ${got}`);
  }
  console.log(Object.entries(rate).map(([k, r]) => `${k} ${r.hit}/${r.n}`).join(', '));
  assert.deepEqual(misses, []);
  assert.ok(table.sentences.filter((s) => s.kind === 'everyday').every((s) => s.known || scene(s.text, s.who) === null));
});
