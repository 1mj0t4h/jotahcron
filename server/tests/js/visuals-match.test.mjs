import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  createLexicon, findMentions, findRequest, VisualPolicy, wordOffset, singulars, normalizeConfig, DEFAULTS, fold,
} from '../../../web/js/app/device/visuals-match.js';

const INDEX = JSON.parse(readFileSync(fileURLToPath(new URL('../../../web/vendor/visuals-es.json', import.meta.url)), 'utf8'));
const OWN = [{ name: 'soja', url: '/visuals/soja.png' }, { name: 'lote norte', url: '/visuals/lote%20norte.jpg' }];
const lex = createLexicon(INDEX, OWN);
const plain = createLexicon(INDEX);

const keys = (text, l = lex) => findMentions(text, l).map((m) => m.key);
const drawable = (text, l = lex) => findMentions(text, l).filter((m) => m.cued && !m.stop && !m.colour).map((m) => m.key);

function policy(config = {}) {
  const clock = { t: 100 };
  const p = new VisualPolicy({ ...config }, () => clock.t);
  return { p, clock };
}

test('the example sentence draws the apple, at its moment', () => {
  const text = 'A Isaac Newton le cayó una manzana en la cabeza.';
  const { p } = policy();
  const hit = p.spoken('t1', text, {}, lex);
  assert.equal(hit.mention.key, 'manzana');
  assert.equal(hit.mention.entry.kind, 'emoji');
  assert.equal(hit.mention.entry.emoji[0], '🍎');
  assert.equal(hit.hold, DEFAULTS.hold_s);
  assert.equal(hit.mention.start, text.indexOf('manzana'));
  assert.equal(text.length, 48);
  assert.ok(Math.abs(wordOffset(text, hit.mention, 3) - (3 * 27) / 48) < 1e-9);
  assert.ok(!drawable(text).includes('cabeza'));
});

test('common words that are usually not the thing never draw from a reply', () => {
  for (const text of [
    'Te cuento sobre la historia del pan.', 'Lo hice para la escuela.', 'Me llama la atención.',
    'No pasa nada con la vela.', 'Pon una pizca de sal.', 'Hace mucho tiempo, en la tierra.', 'Otra vez la cara.',
    'Lo puse bajo la mesa.',
  ]) {
    for (const word of ['sobre', 'para', 'llama', 'nada', 'vela', 'sal', 'tiempo', 'tierra', 'vez', 'cara', 'bajo']) {
      assert.ok(!drawable(text).includes(word), `${word} in «${text}»`);
    }
  }
  assert.equal(findRequest('muéstrame una vela', lex).key, 'vela');
});

test('a drawing needs a noun cue: an article, a determiner or a preposition', () => {
  assert.deepEqual(drawable('Una vaca come pasto.'), ['vaca']);
  assert.deepEqual(drawable('El tractor ara el campo.'), ['tractor']);
  assert.ok(drawable('El campo de soja es grande.').includes('soja'));
  assert.deepEqual(drawable('Vi una gran vaca.'), ['vaca']);
  assert.deepEqual(drawable('Vaca, dijo.'), []);
  assert.ok(!drawable('Tengo una camisa de color naranja.').includes('naranja'));
  assert.deepEqual(drawable('Me gusta el color rosa.'), []);
  assert.ok(keys('Vaca, dijo.').includes('vaca'));
});

test('plurals and multi-word names, longest first', () => {
  assert.deepEqual(singulars('tractores'), ['tractores', 'tractor', 'tractore']);
  assert.ok(singulars('lapices').includes('lapiz'));
  assert.deepEqual(drawable('Las vacas y los tractores.'), ['vaca', 'tractor']);
  assert.deepEqual(drawable('Pateó la pelota de fútbol.'), ['pelota de futbol']);
  assert.deepEqual(drawable('Vimos un oso polar.'), ['oso polar']);
  assert.deepEqual(drawable('Llegamos al lote norte ayer.'), ['lote norte']);
  assert.equal(fold('Ñandú Árbol'), 'nandu arbol');
});

test('the River Plate and Latin American words', () => {
  for (const [word, emoji] of [['palta', '🥑'], ['frutilla', '🍓'], ['choclo', '🌽'], ['durazno', '🍑'], ['ananá', '🍍'],
    ['auto', '🚗'], ['celular', '📱'], ['computadora', '💻'], ['colectivo', '🚌']]) {
    const [m] = findMentions(`una ${word}`, plain);
    assert.equal(m?.entry.emoji?.[0], emoji, word);
  }
  const [fridge] = findMentions('la heladera', plain);
  assert.equal(fridge.entry.kind, 'svg');
  assert.equal(fridge.entry.url, '/vendor/drawings/heladera.svg');
});

test('the person asking to see something draws at once and the reply does not draw it again', () => {
  for (const [text, key] of [
    ['Muéstrame un tractor', 'tractor'], ['dibuja una casa', 'casa'], ['Quiero ver una vaca', 'vaca'],
    ['mostrame una manzana', 'manzana'], ['¿Me dibujás un perro?', 'perro'], ['dibujame el sol', 'sol'],
    ['¿Puedes mostrarme un caballo?', 'caballo'], ['hazme un dibujo de una casa', 'casa'],
  ]) {
    assert.equal(findRequest(text, lex)?.key, key, text);
  }
  assert.equal(findRequest('A ver, ¿qué comen las vacas?', lex), null);
  assert.equal(findRequest('¿qué comen las vacas?', lex), null);
  const { p } = policy();
  const asked = p.heard('t1', 'Muéstrame un tractor', lex);
  assert.equal(asked.mention.key, 'tractor');
  assert.equal(asked.request, true);
  assert.equal(asked.hold, DEFAULTS.request_hold_s);
  assert.equal(p.spoken('t1', 'Aquí tienes un tractor rojo, como los que se usan en el campo.', {}, lex), null);
});

test('limits: one per reply, the gap, no repeat, no short replies, no fillers', () => {
  const { p, clock } = policy({ gap_s: 10, min_words: 5 });
  assert.equal(p.spoken('t1', 'Sí, una vaca.', {}, lex), null);
  assert.equal(p.spoken('t2', 'Mmm… una manzana.', { reaction: true }, lex), null);
  assert.equal(p.spoken('t3', 'La vaca come pasto todo el día.', {}, lex).mention.key, 'vaca');
  assert.equal(p.spoken('t3', 'Y el tractor ara la tierra con fuerza.', {}, lex), null);
  clock.t += 4;
  assert.equal(p.spoken('t4', 'El tractor ara la tierra con fuerza.', {}, lex), null);
  clock.t += 7;
  assert.equal(p.spoken('t5', 'La vaca da leche todos los días.', {}, lex), null);
  assert.equal(p.spoken('t5', 'Y el tractor ara la tierra con fuerza.', {}, lex).mention.key, 'tractor');
  clock.t += 11;
  assert.equal(p.spoken('t6', 'La vaca da leche todos los días.', {}, lex).mention.key, 'vaca');
});

test('a reply spoken in pieces still draws a word of its first piece', () => {
  const { p } = policy({ min_words: 5 });
  assert.equal(p.spoken('t1', 'Las vacas comen pasto', { more: true }, lex).mention.key, 'vaca');
  assert.equal(p.spoken('t1', 'y heno.', {}, lex), null);
  const sun = policy({ min_words: 5 });
  assert.equal(sun.p.spoken('t2', 'El sol', { more: true }, lex).mention.key, 'sol');
  const look = policy({ min_words: 5 });
  assert.equal(look.p.spoken('t3', 'Mira, una vaca.', { more: true }, lex).mention.key, 'vaca');
  const whole = policy({ min_words: 5 });
  assert.equal(whole.p.spoken('t4', 'Sí, una vaca.', {}, lex), null);
  assert.equal(whole.p.spoken('t4', 'Mmm… una vaca', { reaction: true, more: true }, lex), null);
});

test('a word the person used wins over the others in the reply', () => {
  const { p } = policy({ min_words: 0 });
  p.heard('t1', '¿Qué comen las vacas?', lex);
  assert.equal(p.spoken('t1', 'Con un tractor se siembra el pasto que come la vaca.', {}, lex).mention.key, 'vaca');
  const other = policy({ min_words: 0 });
  assert.equal(other.p.spoken('t2', 'Con un tractor se siembra el pasto que come la vaca.', {}, lex).mention.key, 'tractor');
});

test('an own image wins over an emoji for the same word', () => {
  assert.equal(plain.lookup('soja').kind, 'emoji');
  const own = lex.lookup('soja');
  assert.equal(own.kind, 'image');
  assert.equal(own.url, '/visuals/soja.png');
  const mine = createLexicon(INDEX, [{ name: 'Manzana', url: '/visuals/Manzana.webp' }]);
  assert.equal(findMentions('una manzana', mine)[0].entry.url, '/visuals/Manzana.webp');
});

test('a missed drawing frees the turn; drawings can be turned off', () => {
  const { p } = policy({ min_words: 0 });
  const first = p.spoken('t1', 'Mira la vaca.', {}, lex);
  p.missed('t1', first.mention.key);
  assert.equal(p.spoken('t1', 'Y el tractor.', {}, lex).mention.key, 'tractor');
  const off = policy({ enabled: false });
  assert.equal(off.p.heard('t1', 'muéstrame una vaca', lex), null);
  assert.equal(off.p.spoken('t1', 'La vaca come pasto todo el día.', {}, lex), null);
  assert.deepEqual(normalizeConfig({ hold_s: 99, gap_s: 'x' }).hold_s, 15);
  assert.equal(normalizeConfig({ gap_s: 'x' }).gap_s, DEFAULTS.gap_s);
});

test('the dictionary keeps things, hands and flags and leaves out faces, people and symbols', () => {
  const all = new Set(INDEX.emoji);
  assert.ok(INDEX.emoji.length > 700);
  for (const e of ['🍎', '🐄', '🚜', '☀️', '🌳', '🎸', '🔨', '🚀']) assert.ok(all.has(e), e);
  for (const e of ['✋', '👍', '🇦🇷', '🇲🇽']) assert.ok(all.has(e), e);
  for (const e of ['😀', '👩', '🖕', '➡️', '🕐', '#️⃣', '👍🏽', '♻️']) assert.ok(!all.has(e), e);
  const lex = createLexicon(INDEX);
  assert.equal(lex.lookup('bandera de argentina').emoji[0], '🇦🇷');
  assert.equal(lex.lookup('mano').emoji[0], '✋');
  assert.match(lex.lookup('mano').files[0], /^\/vendor\/twemoji\/270b\.svg$/);
});
