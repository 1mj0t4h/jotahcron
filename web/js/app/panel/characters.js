import { api } from '../shared/api.js';
import { h } from '../shared/dom.js';
import { avatarUrl, ending, isPortrait, portraitOf, pronoun } from '../shared/personas.js';
import { toast } from '../shared/toast.js';

const SAVE_DELAY_MS = 600;
const PITCH_MIN = -6;
const PITCH_MAX = 6;
const SPEED_MIN = 0.7;
const SPEED_MAX = 1.3;
const TINTS = [
  { value: '', label: 'Igual que la pantalla' },
  { value: 'natural', label: 'Natural' },
  { value: 'cyan', label: 'Cian' },
  { value: 'magenta', label: 'Magenta' },
  { value: 'green', label: 'Verde' },
  { value: 'amber', label: 'Ámbar' },
];
const GENDER_TEXT = { f: 'femenina', m: 'masculina' };
const WIDE_PX = 900;

const agree = (persona) => (persona?.gender === 'n' ? 'o' : ending(persona));
const objectPronoun = (persona) => (persona?.gender === 'n' ? 'lo' : pronoun(persona));

const aliasText = (aliases) => (Array.isArray(aliases) ? aliases.join(', ') : '');
const aliasList = (text) => [...new Set(String(text).split(',').map((a) => a.trim()).filter(Boolean))];

const CHEVRON = '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" '
  + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>';

const $ = (id) => document.getElementById(id);

function moodWords(bucket, persona) {
  const a = agree(persona);
  return {
    mild: `algo dolid${a}`,
    hurt: `dolid${a} y algo celos${a}`,
    very_hurt: `muy dolid${a} y celos${a}`,
  }[bucket] || `tranquil${a}`;
}

function withCurrent(options, value) {
  if (value && !options.some((o) => o.value === value)) options.push({ value, label: value });
  return options;
}

function select(key, options, value) {
  const el = h('select', { dataset: { field: key } }, options.map((o) => h('option', { value: o.value }, o.label)));
  el.value = value ?? '';
  return el;
}

function field(label, control, hint) {
  return h('label', { class: 'field' }, h('span', { class: 'label' }, label), control,
    hint ? h('small', { class: 'hint' }, hint) : null);
}

function pitchText(value) {
  if (!value) return 'Natural';
  const number = Math.abs(value).toLocaleString('es', { maximumFractionDigits: 1 });
  return `${value > 0 ? '+' : '−'}${number} ${Math.abs(value) === 1 ? 'semitono' : 'semitonos'}`;
}

const clampPitch = (value) => Math.min(PITCH_MAX, Math.max(PITCH_MIN, Number(value) || 0));

const speedText = (value) => (Math.abs(value - 1) < 0.001 ? 'Normal' : `${Math.round(value * 100)} %`);

const clampSpeed = (value) => Math.min(SPEED_MAX, Math.max(SPEED_MIN, Number(value) || 1));

function showOpen(card, open) {
  card.fields.hidden = !open;
  card.toggle.setAttribute('aria-expanded', String(open));
}

let sample = null;

function stopSample() {
  if (!sample) return;
  sample.audio.pause();
  URL.revokeObjectURL(sample.url);
  sample = null;
}

async function playSample(persona) {
  const path = `/api/personas/${encodeURIComponent(persona.id)}/voice-test`;
  let response;
  try {
    response = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        voice: persona.voice, pitch: clampPitch(persona.pitch), speed: clampSpeed(persona.speed ?? 1),
      }),
    });
  } catch {
    throw new Error('Sin conexión con el servidor');
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(data?.error || `El servidor respondió ${response.status}`);
  }
  stopSample();
  const url = URL.createObjectURL(await response.blob());
  const audio = new Audio(url);
  sample = { audio, url };
  audio.addEventListener('ended', () => {
    if (sample?.audio === audio) stopSample();
  });
  await audio.play();
}

export function createCharacters({ onActiveChange, onListChange = () => {} }) {
  const root = $('character-list');
  const status = $('characters-status');
  let list = [];
  let activeId = null;
  let relations = {};
  let voices = [];
  let avatars = [];
  let personName = '';
  let personality = false;
  let timer = 0;
  let dirty = false;
  const cards = new Map();
  let expanded = null;

  const nameOf = (id) => list.find((p) => p.id === id)?.name || (id ? String(id) : '');
  const active = () => list.find((p) => p.id === activeId) || list[0] || null;

  function setStatus(state, text) {
    status.dataset.state = state;
    status.textContent = text;
  }

  function moodText(persona) {
    const rel = relations[persona.id];
    if (!rel || !personality) return '';
    let text = `${persona.name} está ${moodWords(rel.bucket, persona)}`;
    const n = Number(rel.switched_away) || 0;
    if (n > 0) {
      const other = rel.last_left_for ? ` por ${nameOf(rel.last_left_for)}` : '';
      text += ` · ${objectPronoun(persona)} dejaste ${n} ${n === 1 ? 'vez' : 'veces'}${other}`;
    }
    return text;
  }

  function voiceOptions(persona) {
    const genders = persona.gender === 'n' ? ['f', 'm'] : [persona.gender === 'm' ? 'm' : 'f'];
    const own = voices.filter((v) => !v.gender || genders.includes(v.gender));
    const options = [...genders.map((g) => ({ value: `auto:${g}`, label: `Automática (${GENDER_TEXT[g]})` })),
      ...own.map((v) => ({
        value: v.id,
        label: `${v.label || v.id}${v.installed === false ? ' (sin instalar)' : ''}`,
      }))];
    return withCurrent(options, persona.voice);
  }

  function avatarOptions(persona) {
    const files = avatars.filter((a) => a.url && a.id !== 'procedural');
    const options = [
      { value: 'auto', label: 'Automático' },
      ...files.map((a) => ({ value: a.kind === 'photo' ? a.url : a.id, label: a.label || a.id })),
      { value: 'orb', label: 'Esfera de luz' },
      { value: 'procedural-f', label: 'Procedural femenino' },
      { value: 'procedural-m', label: 'Procedural masculino' },
    ];
    return withCurrent(options, persona.avatar);
  }

  function thumbnailOf(persona) {
    if (persona.avatar && persona.avatar !== 'auto' && isPortrait(persona.avatar)) return avatarUrl(persona.avatar);
    return portraitOf(persona, avatars)?.url || null;
  }

  function showThumbnail(card, persona) {
    const url = thumbnailOf(persona);
    card.portrait.hidden = !url;
    card.initial.hidden = Boolean(url);
    card.initial.textContent = (persona.name || persona.id || '?').charAt(0).toUpperCase();
    if (url && card.portrait.getAttribute('src') !== url) card.portrait.src = url;
    card.portrait.alt = url ? `Retrato de ${persona.name || persona.id}` : '';
  }

  function buildCard(persona) {
    const sensitivity = Number(persona.sensitivity ?? 0.5);
    const pitch = clampPitch(persona.pitch);
    const speed = clampSpeed(persona.speed ?? 1);
    const output = h('output', {}, `${Math.round(sensitivity * 100)} %`);
    const pitchOutput = h('output', {}, pitchText(pitch));
    const speedOutput = h('output', {}, speedText(speed));
    const voice = select('voice', voiceOptions(persona), persona.voice);
    voice.classList.add('grow');
    voice.setAttribute('aria-label', 'Voz');
    const test = h('button', { class: 'btn', type: 'button', title: 'Escucha una frase con esta voz, tono y velocidad',
      onclick: () => testVoice(persona.id, test) }, 'Probar voz');
    const title = h('h3', {}, persona.name || persona.id);
    const role = h('p', { class: 'character-role' }, personality ? persona.role || '' : '');
    role.hidden = !personality;
    const badge = h('span', { class: 'active-badge' }, `Activ${agree(persona)}`);
    const button = h('button', { class: 'btn btn-small', type: 'button', onclick: () => activate(persona.id) }, 'Activar');
    const toggle = h('button', { class: 'btn btn-icon character-toggle', type: 'button',
      'aria-controls': `character-fields-${persona.id}`, 'aria-label': `Ajustes de ${persona.name || persona.id}`,
      title: 'Mostrar u ocultar sus ajustes', onclick: () => setOpen(persona.id, !expanded.has(persona.id)) });
    toggle.innerHTML = CHEVRON;
    const mood = h('p', { class: 'character-mood' });
    const portrait = h('img', { class: 'character-portrait', decoding: 'async', width: 60, height: 80 });
    const initial = h('span', { class: 'character-portrait character-initial', 'aria-hidden': 'true' });
    portrait.addEventListener('error', () => {
      portrait.hidden = true;
      initial.hidden = false;
    });
    const name = field('Nombre', h('input', { value: persona.name || '', maxlength: 40, autocomplete: 'off',
      required: true, dataset: { field: 'name' } }));
    const aliases = field('Otras formas de su nombre', h('input', {
      value: aliasText(persona.aliases), maxlength: 200, autocomplete: 'off', placeholder: 'yota, hota',
      dataset: { field: 'aliases' } }),
    'Lo que el reconocimiento de voz puede escribir al oír su nombre, separado por comas.');
    const character = personality ? [
      h('div', { class: 'character-pair' }, name,
        field('Rol', h('input', { value: persona.role || '', maxlength: 60, autocomplete: 'off',
          placeholder: 'mejora continua', dataset: { field: 'role' } }))),
      field('Quién es y cómo habla', h('textarea', { rows: 5, maxlength: 800, dataset: { field: 'description' } },
        persona.description || ''), 'Incluye su rol: qué aporta a tus ideas, personales o de negocio.'),
      field('Temperamento', h('textarea', { rows: 3, maxlength: 600, dataset: { field: 'temperament' } },
        persona.temperament || ''), 'Cómo reacciona cuando la dejas por otro personaje.'),
      h('label', { class: 'field' },
        h('span', { class: 'label' }, 'Sensibilidad ', output),
        h('input', { type: 'range', min: 0, max: 1, step: 0.05, value: sensitivity,
          dataset: { field: 'sensitivity' } }),
        h('small', { class: 'hint' }, 'Cuánto le duele que la dejes.')),
      aliases,
    ] : [name, aliases];
    const fields = h('div', { class: 'character-fields', id: `character-fields-${persona.id}` },
      ...character,
      h('div', { class: 'character-row' },
        h('div', { class: 'field' }, h('span', { class: 'label' }, 'Voz'), h('div', { class: 'row' }, voice, test)),
        h('label', { class: 'field' },
          h('span', { class: 'label' }, 'Tono ', pitchOutput),
          h('input', { type: 'range', min: PITCH_MIN, max: PITCH_MAX, step: 0.5, value: pitch,
            dataset: { field: 'pitch' } }),
          h('small', { class: 'hint' }, 'Su voz, más grave (−) o más aguda (+).')),
        h('label', { class: 'field' },
          h('span', { class: 'label' }, 'Velocidad ', speedOutput),
          h('input', { type: 'range', min: SPEED_MIN, max: SPEED_MAX, step: 0.01, value: speed,
            dataset: { field: 'speed' } }),
          h('small', { class: 'hint' }, 'Más despacio (−) o más deprisa (+) al hablar.')),
        field('Avatar', select('avatar', avatarOptions(persona), persona.avatar || 'auto')),
        field('Color', select('tint', TINTS, persona.tint || ''))));
    const el = h('article', { class: 'card character', dataset: { id: persona.id } },
      h('header', { class: 'character-head' },
        h('div', { class: 'character-id' }, portrait, initial,
          h('div', { class: 'character-heading' }, h('div', { class: 'character-title' }, title, badge), role, mood)),
        h('div', { class: 'character-tools' }, button, toggle)),
      fields);
    for (const hint of el.querySelectorAll('.hint')) {
      hint.textContent = hint.textContent.replace(' la ', ` ${objectPronoun(persona)} `);
    }
    el.addEventListener('input', (event) => onInput(persona.id, event.target));
    const card = { el, title, role, badge, button, mood, output, pitchOutput, speedOutput, portrait, initial, toggle,
      fields };
    cards.set(persona.id, card);
    showThumbnail(card, persona);
    showOpen(card, Boolean(expanded?.has(persona.id)));
    return el;
  }

  function setOpen(id, open) {
    if (open) expanded.add(id);
    else expanded.delete(id);
    const card = cards.get(id);
    if (card) showOpen(card, open);
  }

  function render() {
    if (!expanded && list.length) {
      expanded = new Set(window.innerWidth >= WIDE_PX ? list.map((p) => p.id) : [active().id]);
    }
    cards.clear();
    root.replaceChildren(...list.map(buildCard));
    refresh();
    onListChange();
  }

  function refresh() {
    const current = active();
    for (const [id, card] of cards) {
      const persona = list.find((p) => p.id === id);
      const on = id === current?.id;
      card.el.classList.toggle('is-active', on);
      card.badge.hidden = !on;
      card.button.hidden = on;
      card.mood.textContent = moodText(persona);
      card.mood.hidden = !card.mood.textContent;
      card.mood.dataset.bucket = relations[id]?.bucket || 'none';
    }
    const feelings = personality && personName ? `Cómo se sienten con ${personName}. ` : '';
    $('characters-person').textContent = `${feelings}Los cambios se guardan solos.`;
  }

  function onInput(id, el) {
    const key = el.dataset.field;
    const persona = list.find((p) => p.id === id);
    if (!key || !persona) return;
    let value = el.value;
    const card = cards.get(id);
    if (key === 'sensitivity') {
      value = Number(value);
      card.output.textContent = `${Math.round(value * 100)} %`;
    } else if (key === 'pitch') {
      value = clampPitch(value);
      card.pitchOutput.textContent = pitchText(value);
    } else if (key === 'speed') {
      value = clampSpeed(value);
      card.speedOutput.textContent = speedText(value);
    } else if (key === 'tint') {
      value = value || null;
    } else if (key === 'name') {
      value = value.trim();
      if (!value) return;
      card.title.textContent = value;
      card.toggle.setAttribute('aria-label', `Ajustes de ${value}`);
    } else if (key === 'role') {
      value = value.replace(/\s+/g, ' ').trimStart();
      card.role.textContent = value.trim();
    } else if (key === 'aliases') {
      value = aliasList(value);
    }
    persona[key] = value;
    if (key === 'avatar' || key === 'name') showThumbnail(card, persona);
    dirty = true;
    setStatus('saving', 'Guardando…');
    clearTimeout(timer);
    timer = setTimeout(save, SAVE_DELAY_MS);
    if (key === 'name') {
      refresh();
      onListChange();
      if (id === activeId) onActiveChange(persona);
    }
  }

  async function save() {
    const sent = JSON.stringify(list);
    dirty = false;
    try {
      const config = await api('PATCH', '/api/config', { personas: { list: JSON.parse(sent) } });
      setStatus('saved', 'Guardado');
      if (!dirty && Array.isArray(config.personas?.list) && JSON.stringify(config.personas.list) !== sent) {
        load(config);
      }
    } catch (error) {
      dirty = true;
      setStatus('error', 'No se pudo guardar');
      toast(error.message, 'error');
    }
  }

  async function activate(id) {
    const card = cards.get(id);
    if (card) card.button.disabled = true;
    try {
      setActive(await api('POST', `/api/personas/${encodeURIComponent(id)}/activate`, {}));
    } catch (error) {
      toast(error.message, 'error');
    } finally {
      if (card) card.button.disabled = false;
    }
  }

  async function testVoice(id, button) {
    const persona = list.find((p) => p.id === id);
    if (!persona) return;
    button.disabled = true;
    try {
      await playSample(persona);
    } catch (error) {
      toast(error.message, 'error');
    } finally {
      button.disabled = false;
    }
  }

  function load(config) {
    const personas = config?.personas || {};
    activeId = personas.active ?? activeId;
    if (dirty) return;
    list = structuredClone(Array.isArray(personas.list) ? personas.list : []);
    const shown = personality;
    personality = personas.personality === true;
    if (root.contains(document.activeElement) && sameIds() && shown === personality) refresh();
    else render();
  }

  const sameIds = () => list.length === cards.size && list.every((p) => cards.has(p.id));

  function setActive(persona) {
    if (!persona?.id) return;
    const changed = persona.id !== activeId;
    activeId = persona.id;
    refresh();
    if (changed) onActiveChange(active() || persona);
  }

  return {
    load,
    setActive,
    nameOf,
    get active() {
      return active();
    },
    get list() {
      return list.map((p) => ({ id: p.id, name: p.name || p.id, gender: p.gender }));
    },
    portraitOf(id) {
      const persona = list.find((p) => p.id === id);
      return persona ? thumbnailOf(persona) : null;
    },
    setPersonas(data) {
      relations = Object.fromEntries((data?.personas || []).filter((p) => p.relation).map((p) => [p.id, p.relation]));
      if (data?.active && data.active !== activeId) setActive(list.find((p) => p.id === data.active) || { id: data.active });
      else refresh();
    },
    setPerson(name) {
      personName = name || '';
      refresh();
    },
    setVoices(next) {
      voices = next;
      if (!dirty && !root.contains(document.activeElement)) render();
    },
    setAvatars(next) {
      avatars = next;
      if (!dirty && !root.contains(document.activeElement)) render();
    },
  };
}
