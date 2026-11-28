import { api, personPath } from '../shared/api.js';
import { h } from '../shared/dom.js';
import { toast } from '../shared/toast.js';

const RANGES = [
  ['1h', 'Última hora', 'en la última hora'],
  ['24h', 'Último día', 'en el último día'],
  ['7d', 'Última semana', 'en la última semana'],
  ['30d', 'Último mes', 'en el último mes'],
  ['all', 'Todo', ''],
];
const ALL = 'all';
const GUEST_WORD = 'OLVIDAR';

const $ = (id) => document.getElementById(id);
const fold = (text) => text.normalize('NFD').replace(/\p{M}/gu, '').trim().replace(/\s+/g, ' ').toLowerCase();
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

function names(list) {
  return list.length > 1 ? `${list.slice(0, -1).join(', ')} y ${list.at(-1)}` : list.join('');
}

function counts({ turns = 0, memories = 0 }) {
  const parts = [];
  if (turns) parts.push(plural(turns, 'mensaje', 'mensajes'));
  if (memories) parts.push(plural(memories, 'recuerdo', 'recuerdos'));
  return parts.join(' y ');
}

export function createClearDialog({ characters, onCleared }) {
  const dialog = $('clear-dialog');
  const confirm = $('clear-confirm');
  const word = $('clear-word');
  let target = null;
  let scope = 'one';
  let range = '1h';
  let preview = null;
  let asked = 0;
  let busy = false;

  const forgetAll = () => scope === 'all' && range === 'all';
  const expected = () => (target.person.is_guest ? GUEST_WORD : target.person.name);
  const who = () => (target.person.is_guest ? 'la persona invitada' : target.person.name);
  const cast = () => names(characters.list.map((p) => p.name));
  const persona = () => (scope === 'all' ? ALL : target.persona);

  function renderScope() {
    const name = target.personaName;
    const others = names(characters.list.filter((p) => p.id !== target.persona).map((p) => p.name));
    const options = target.persona === ALL ? [] : [['one', `Solo ${name}`,
      `${name} olvida esas conversaciones, lo que aprendió solo en ellas y lo que sintió.`
      + `${others ? ` ${others} siguen como están.` : ''}`]];
    options.push(['all', 'Todos los personajes',
      `${cast() || 'Todos'} olvidan ese periodo: lo que se habló, lo aprendido en ello y lo que sintieron.`]);
    $('clear-scope').replaceChildren(...options.map(([value, title, note]) => h('label', { class: 'choice' },
      h('input', { type: 'radio', name: 'clear-scope', value, checked: value === scope }),
      h('strong', {}, title), h('small', {}, note))));
    const hint = $('clear-scope-hint');
    hint.hidden = target.persona !== ALL;
    hint.textContent = 'Para que olvide un solo personaje, elígelo antes en Historial.';
  }

  function renderRange() {
    $('clear-range').replaceChildren(...RANGES.map(([value, label]) => h('label', {
      class: `pill${value === 'all' ? ' pill-danger' : ''}`,
    }, h('input', { type: 'radio', name: 'clear-range', value, checked: value === range }), h('span', {}, label))));
  }

  function previewText(result) {
    const period = RANGES.find(([value]) => value === range)[2];
    const what = counts(result);
    const feelings = (result.feelings_reset || []).length > 0;
    const name = scope === 'one' ? target.personaName : '';
    if (!what && !feelings) {
      return `No hay nada${name ? ` de ${name}` : ''} que borrar${period ? ` ${period}` : ''}.`;
    }
    let text = what ? `Se borrarán ${what} ${name ? `de ${name}` : 'de todos los personajes'}.`
      : 'No hay mensajes ni recuerdos que borrar.';
    if (feelings && name) {
      text += range === 'all' ? ` ${name} vuelve a empezar contigo, sin sentimientos guardados.`
        : ` ${name} también olvida lo que sintió en ese tiempo.`;
    } else if (feelings) {
      text += ' También se olvida lo que sintieron en ese tiempo.';
    }
    return text;
  }

  function hasSomething(result) {
    return Boolean(result.turns || result.memories || (result.feelings_reset || []).length || forgetAll());
  }

  function update() {
    const danger = forgetAll();
    $('clear-danger').hidden = !danger;
    if (danger) {
      const what = preview ? counts(preview) || 'ningún mensaje ni recuerdo' : '';
      const tail = target.person.is_guest ? 'El perfil de invitado queda vacío.'
        : `Para volver a recordar, ${target.person.name} tendrá que presentarse otra vez.`;
      $('clear-danger-text').textContent = `Esto no se puede deshacer. Se borra todo lo que se sabe de ${who()}`
        + `${what ? `: ${what}` : ''}${cast() ? `, y lo que sienten ${cast()}` : ''}. ${tail}`;
      $('clear-word-label').replaceChildren('Para confirmar, escribe ', h('b', {}, expected()));
    }
    const line = $('clear-preview');
    line.hidden = danger && Boolean(preview);
    if (!preview) {
      line.dataset.state = line.dataset.state === 'error' ? 'error' : 'loading';
      if (line.dataset.state === 'loading') line.textContent = 'Calculando lo que se borraría…';
    } else {
      line.dataset.state = hasSomething(preview) ? 'ready' : 'empty';
      line.textContent = previewText(preview);
    }
    confirm.textContent = busy ? 'Borrando…' : danger ? 'Olvidar todo' : 'Borrar';
    confirm.disabled = busy || !preview || !hasSomething(preview)
      || (danger && fold(word.value) !== fold(expected()));
  }

  async function dryRun({ quiet = false } = {}) {
    const ask = ++asked;
    if (!quiet) {
      preview = null;
      $('clear-preview').dataset.state = 'loading';
      update();
    }
    try {
      const result = await api('POST', personPath(target.person.id, '/clear'),
        { range, persona: persona(), dry_run: true });
      if (ask !== asked) return;
      preview = result;
    } catch (error) {
      if (ask !== asked || quiet) return;
      $('clear-preview').dataset.state = 'error';
      $('clear-preview').textContent = `No se pudo calcular: ${error.message}`;
    }
    update();
  }

  function doneText(result) {
    if (result.person_deleted) {
      return target.person.is_guest ? 'El perfil de invitado está vacío: empezamos de cero.'
        : `${target.person.name} ya no está en la memoria: empezamos de cero.`;
    }
    const what = counts(result);
    if (scope === 'one') {
      return what ? `${target.personaName} olvidó ${what}.` : `${target.personaName} olvidó lo que sintió en ese tiempo.`;
    }
    return what ? `Borrados ${what} de todos los personajes.` : 'Olvidado lo que sintieron en ese tiempo.';
  }

  $('clear-scope').addEventListener('change', (event) => {
    scope = event.target.value;
    dryRun();
  });

  $('clear-range').addEventListener('change', (event) => {
    range = event.target.value;
    dryRun();
  });

  word.addEventListener('input', update);
  $('clear-cancel').addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', (event) => {
    if (busy) event.preventDefault();
  });

  $('clear-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (confirm.disabled) return;
    busy = true;
    update();
    try {
      const result = await api('POST', personPath(target.person.id, '/clear'),
        { range, persona: persona(), dry_run: false });
      busy = false;
      dialog.close();
      toast(doneText(result));
      onCleared(result, target);
    } catch (error) {
      busy = false;
      toast(error.message, 'error');
      dryRun();
    }
  });

  return {
    open({ person, persona: id, personaName }) {
      target = { person, persona: id, personaName };
      scope = id === ALL ? 'all' : 'one';
      range = '1h';
      busy = false;
      word.value = '';
      renderScope();
      renderRange();
      dialog.showModal();
      dialog.querySelector('input[name="clear-scope"]:checked')?.focus();
      dryRun();
    },
    refresh() {
      if (dialog.open && !busy && preview) dryRun({ quiet: true });
    },
  };
}
