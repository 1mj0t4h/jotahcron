import { api, personPath } from '../shared/api.js';
import { h } from '../shared/dom.js';
import { ending, pronoun } from '../shared/personas.js';
import { toast } from '../shared/toast.js';
import { CATEGORIES, factRow, groupFacts } from './memories.js';

const PAGE = 30;
const ALL = 'all';
const RELOAD_DELAY_MS = 500;
const EXCHANGE_GAP_MS = 20 * 60 * 1000;

const GROUP_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
  + 'aria-hidden="true"><circle cx="6" cy="6" r="2.3"/><circle cx="11.2" cy="6.6" r="1.8"/><path d="M2.2 13c.5-2.2 2-3.4 '
  + '3.8-3.4s3.3 1.2 3.8 3.4M10 10c1.9-.3 3.4.8 3.8 3"/></svg>';

const $ = (id) => document.getElementById(id);
const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const pad = (n) => String(n).padStart(2, '0');
const dateKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

function dayLabel(key) {
  const now = new Date();
  if (key === dateKey(now)) return 'Hoy';
  if (key === dateKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))) return 'Ayer';
  const day = new Date(`${key}T12:00:00`);
  if (Number.isNaN(day.getTime())) return key;
  return day.toLocaleDateString('es', {
    weekday: 'long', day: 'numeric', month: 'long', ...(day.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  });
}

function names(list) {
  return list.length > 1 ? `${list.slice(0, -1).join(', ')} y ${list.at(-1)}` : list.join('');
}

export function createHistory({ characters, onClear, onCount }) {
  const factsEl = $('memory-list');
  const turnsEl = $('history-turns');
  const moreButton = $('btn-more');
  const personSelect = $('history-person');
  let people = [];
  let activeId = null;
  let personId = null;
  let pinned = false;
  let chip = null;
  let visible = false;
  let stale = true;
  let view = '';
  let facts = [];
  let turns = [];
  let nextBefore = null;
  let feelings = null;
  let asked = 0;
  let timer = 0;
  let fresh = new Set();
  let memoryOn = true;

  const chosen = () => chip || characters.active?.id || ALL;
  const viewKey = () => `${personId}|${chosen()}`;
  const person = () => people.find((p) => p.id === personId) || null;
  const personName = () => (person()?.is_guest ? 'Invitado' : person()?.name || '');
  const editing = () => factsEl.querySelector('.memory-edit') !== null;

  $('memory-category').replaceChildren(...CATEGORIES.map(([value, label]) => h('option', { value }, label)));
  $('memory-category').value = 'otros';

  function invalidate() {
    stale = true;
    if (!visible) return;
    clearTimeout(timer);
    timer = setTimeout(() => load({ keep: true }), RELOAD_DELAY_MS);
  }

  function refreshView() {
    stale = true;
    if (visible) load();
  }

  async function load({ keep = false } = {}) {
    clearTimeout(timer);
    if (!personId || !memoryOn) return;
    if (keep && editing()) return;
    const key = viewKey();
    if (key !== view) {
      view = key;
      facts = [];
      turns = [];
      nextBefore = null;
      feelings = null;
      showLoading();
    }
    stale = false;
    const ask = ++asked;
    const limit = keep ? Math.max(PAGE, turns.length) : PAGE;
    try {
      const data = await api('GET', `${personPath(personId, '/history')}?persona=${encodeURIComponent(chosen())}`
        + `&limit=${limit}`);
      if (ask !== asked) return;
      facts = data.facts || [];
      turns = data.turns || [];
      nextBefore = data.next_before || null;
      feelings = data.feelings || null;
      if (data.person?.id === personId) updatePerson(data.person);
      render();
      onCount(personId, facts.length);
    } catch (error) {
      if (ask !== asked) return;
      stale = true;
      showError(error.message);
    }
  }

  async function loadMore() {
    if (!nextBefore || !personId) return;
    const ask = ++asked;
    moreButton.disabled = true;
    moreButton.textContent = 'Cargando…';
    try {
      const data = await api('GET', `${personPath(personId, '/history')}?persona=${encodeURIComponent(chosen())}`
        + `&before=${encodeURIComponent(nextBefore)}&limit=${PAGE}`);
      if (ask !== asked) return;
      const known = new Set(turns.map((t) => t.id));
      turns = turns.concat((data.turns || []).filter((t) => !known.has(t.id)));
      nextBefore = data.next_before || null;
      renderTurns();
    } catch (error) {
      toast(error.message, 'error');
    } finally {
      moreButton.disabled = false;
      moreButton.textContent = 'Cargar más';
    }
  }

  function updatePerson(next) {
    const index = people.findIndex((p) => p.id === next.id);
    if (index >= 0) people[index] = { ...people[index], ...next };
    renderPeople();
  }

  function showLoading() {
    $('history-feelings').textContent = 'Cargando…';
    $('history-feelings').dataset.bucket = 'unknown';
    $('memory-count').textContent = '';
    factsEl.replaceChildren(h('p', { class: 'empty' }, 'Cargando…'));
    turnsEl.replaceChildren();
    moreButton.hidden = true;
  }

  function showError(message) {
    const text = `No se pudo leer el historial: ${message}`;
    $('feelings-section').hidden = true;
    factsEl.replaceChildren(h('p', { class: 'empty history-error' }, text));
    turnsEl.replaceChildren();
    moreButton.hidden = true;
  }

  function render() {
    renderFeelings();
    renderFacts();
    renderTurns();
  }

  function face(id) {
    const url = characters.portraitOf(id);
    return h('span', { class: 'pill-face', 'aria-hidden': 'true' },
      url ? h('img', { src: url, alt: '', decoding: 'async' }) : characters.nameOf(id).charAt(0).toUpperCase());
  }

  function renderPeople() {
    const many = people.length > 1;
    $('history-person-field').hidden = !many;
    personSelect.replaceChildren(...people.map((p) => h('option', { value: p.id },
      `${p.is_guest ? 'Invitado' : p.name}${p.id === activeId ? ' · habla ahora' : ''}`)));
    personSelect.value = personId ?? '';
    const p = person();
    $('history-person-name').textContent = many || !p ? ''
      : `Lo que recuerdan de ${p.is_guest ? 'la persona invitada' : p.name}`;
  }

  function renderChips() {
    const current = chosen();
    const pill = (value, label, icon) => h('label', { class: 'pill' },
      h('input', { type: 'radio', name: 'history-persona', value, checked: value === current }),
      h('span', {}, icon, label));
    const all = h('span', { class: 'pill-face pill-all', 'aria-hidden': 'true' });
    all.innerHTML = GROUP_ICON;
    $('history-chips').replaceChildren(...characters.list.map((p) => pill(p.id, p.name, face(p.id))),
      pill(ALL, 'Todos', all));
  }

  function feelingsText(rel, persona) {
    const a = ending(persona);
    const mood = { mild: `algo dolid${a}`, hurt: `dolid${a} y algo celos${a}`, very_hurt: `muy dolid${a} y celos${a}` };
    let text = `${persona.name} está ${mood[rel.bucket] || `tranquil${a}`} contigo.`;
    const n = Number(rel.switched_away) || 0;
    const other = rel.last_left_for ? characters.nameOf(rel.last_left_for) : '';
    if (n === 1) text += ` ${capital(pronoun(persona))} dejaste una vez${other ? ` por ${other}` : ''}.`;
    else if (n > 1) text += ` ${capital(pronoun(persona))} has dejado ${n} veces${other ? `, la última por ${other}` : ''}.`;
    const affinity = Number(rel.affinity ?? 0.5);
    if (affinity >= 0.75) text += ' Te tiene mucho cariño.';
    else if (affinity >= 0.58) text += ' Te tiene cariño.';
    else if (affinity >= 0.45) text += ' Todavía se están conociendo.';
    else text += ' Está algo distante contigo.';
    return text;
  }

  function renderFeelings() {
    const id = chosen();
    const section = $('feelings-section');
    section.hidden = id === ALL;
    if (id === ALL) return;
    const persona = characters.list.find((p) => p.id === id) || { id, name: characters.nameOf(id) };
    const line = $('history-feelings');
    line.dataset.bucket = feelings?.bucket || 'unknown';
    line.textContent = feelings ? feelingsText(feelings, persona)
      : `${persona.name} todavía no siente nada en especial hacia ti: está como el primer día.`;
  }

  function tagsOf(memory) {
    const ids = memory.learned_with || [];
    if (!ids.length) return null;
    return h('span', { class: 'memory-tags', title: `Lo aprendió hablando con ${names(ids.map(characters.nameOf))}` },
      'con', ids.map((id) => h('span', { class: 'who-tag' }, face(id), characters.nameOf(id))));
  }

  function renderFacts() {
    const all = chosen() === ALL;
    const cast = names(characters.list.map((p) => p.name));
    $('facts-title').firstChild.nodeValue = all ? 'Lo que saben de ti ' : 'Lo que sabe de ti ';
    $('memory-count').textContent = facts.length || '';
    $('facts-note').textContent = facts.length && cast
      ? `Son comunes: ${cast} saben lo mismo de ti. La etiqueta dice con quién se aprendió.` : '';
    if (!facts.length) {
      factsEl.replaceChildren(h('p', { class: 'empty' }, all ? 'Todavía no saben nada de ti. Aprenden al conversar.'
        : 'Todavía no sabe nada de ti. Aprende al conversar, o puedes añadir algo tú.'));
      return;
    }
    const onSaved = () => invalidate();
    const onDeleted = (id) => {
      facts = facts.filter((m) => m.id !== id);
      renderFacts();
      onCount(personId, facts.length);
    };
    factsEl.replaceChildren(...groupFacts(facts).map((group) => h('section', { class: 'memory-group' },
      h('h4', {}, `${group.label} · ${group.items.length}`),
      group.items.map((memory) => factRow(memory, {
        personId, tags: tagsOf(memory), fresh: fresh.has(memory.id), onSaved, onDeleted,
      })))));
    fresh = new Set();
  }

  function turnRow(turn) {
    const user = turn.role === 'user';
    const who = user ? personName() || 'Persona' : (turn.persona ? characters.nameOf(turn.persona) : 'jotahcron');
    const time = String(turn.ts || '').slice(11, 16);
    return h('div', { class: `turn turn-${user ? 'user' : 'assistant'}` },
      h('div', { class: 'turn-meta' }, h('span', { class: 'turn-who' }, who),
        time ? h('time', { dateTime: turn.ts }, time) : null),
      h('p', { class: 'turn-text' }, turn.text));
  }

  function exchangesByDay() {
    const exchanges = [];
    let last = null;
    for (const turn of [...turns].reverse()) {
      const ts = String(turn.ts || '');
      const apart = !last || ts.slice(0, 10) !== last.slice(0, 10) || Date.parse(ts) - Date.parse(last) > EXCHANGE_GAP_MS;
      if (turn.role === 'user' || apart || !exchanges.length) exchanges.push([turn]);
      else exchanges.at(-1).push(turn);
      last = ts;
    }
    const days = new Map();
    for (const exchange of exchanges.reverse()) {
      const key = String(exchange[0].ts || '').slice(0, 10);
      if (!days.has(key)) days.set(key, []);
      days.get(key).push(exchange);
    }
    return days;
  }

  function renderTurns() {
    if (!turns.length) {
      const id = chosen();
      turnsEl.replaceChildren(h('p', { class: 'empty' }, id === ALL ? 'Todavía no hay conversaciones.'
        : `No hay conversaciones con ${characters.nameOf(id)}.`));
      moreButton.hidden = true;
      return;
    }
    turnsEl.replaceChildren(...[...exchangesByDay()].map(([key, exchanges]) => h('section', { class: 'day' },
      h('h4', { class: 'day-title' }, dayLabel(key),
        h('small', {}, plural(exchanges.flat().length, 'mensaje', 'mensajes'))),
      h('ol', { class: 'day-turns' }, exchanges.map((exchange) => h('li', { class: 'exchange' },
        exchange.map(turnRow)))))));
    moreButton.hidden = !nextBefore;
  }

  personSelect.addEventListener('change', () => {
    personId = personSelect.value;
    pinned = personId !== activeId;
    renderPeople();
    load();
  });

  $('history-chips').addEventListener('change', (event) => {
    if (event.target.name !== 'history-persona') return;
    chip = event.target.value;
    load();
  });

  moreButton.addEventListener('click', loadMore);

  factsEl.addEventListener('focusout', () => setTimeout(() => {
    if (stale && visible && !editing()) load({ keep: true });
  }, 0));

  $('btn-add-memory').addEventListener('click', (event) => {
    const form = $('memory-add');
    form.hidden = !form.hidden;
    event.currentTarget.setAttribute('aria-expanded', String(!form.hidden));
    if (!form.hidden) $('memory-text').focus();
  });

  $('memory-add').addEventListener('submit', async (event) => {
    event.preventDefault();
    const input = $('memory-text');
    const text = input.value.trim();
    if (!text || !personId) return;
    try {
      const memory = await api('POST', personPath(personId, '/memories'), { text, category: $('memory-category').value });
      input.value = '';
      fresh = new Set([memory.id]);
      await load({ keep: true });
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  $('btn-clear').addEventListener('click', () => {
    const p = person();
    if (!p) return;
    const id = chosen();
    onClear({ person: p, persona: id, personaName: id === ALL ? '' : characters.nameOf(id) });
  });

  return {
    setPeople(list, active) {
      people = list.map((p) => ({ ...p }));
      activeId = active;
      const moved = (!pinned || !people.some((p) => p.id === personId)) && personId !== active;
      if (moved) {
        pinned = false;
        personId = active;
      }
      renderPeople();
      if (moved) refreshView();
    },
    onCharacters() {
      renderChips();
      if (view && view !== viewKey()) refreshView();
      else if (view) render();
    },
    onActiveCharacter() {
      renderChips();
      if (view !== viewKey()) refreshView();
    },
    onChange({ items = [] } = {}) {
      for (const item of items) fresh.add(item.id);
      if (personId === activeId) invalidate();
    },
    reload() {
      view = '';
      stale = true;
      if (visible) load();
    },
    setVisible(on) {
      visible = on;
      if (on && stale) load({ keep: Boolean(view) });
    },
    setMemory(on) {
      const changed = on !== memoryOn;
      memoryOn = on;
      if (changed && on) refreshView();
    },
  };
}
