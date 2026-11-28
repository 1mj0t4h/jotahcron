import { api, personPath } from '../shared/api.js';
import { h } from '../shared/dom.js';
import { toast } from '../shared/toast.js';
import { ask } from './dialog.js';

export const CATEGORIES = [
  ['identidad', 'Identidad'], ['gustos', 'Gustos'], ['familia', 'Familia'], ['trabajo', 'Trabajo'],
  ['salud', 'Salud'], ['planes', 'Planes'], ['ideas', 'Ideas'], ['rutina', 'Rutina'], ['otros', 'Otros'],
];
const CONFIRM_DELETE_MS = 3000;

const $ = (id) => document.getElementById(id);

export function groupFacts(facts) {
  const known = new Set(CATEGORIES.map(([value]) => value));
  return CATEGORIES.map(([category, label]) => ({
    label,
    items: facts.filter((m) => (known.has(m.category) ? m.category : 'otros') === category),
  })).filter((group) => group.items.length);
}

export function factRow(memory, { personId, tags = null, fresh = false, onSaved = () => {}, onDeleted = () => {} }) {
  const el = h('div', { class: `memory${fresh ? ' fresh' : ''}`, dataset: { id: memory.id } });
  const path = () => personPath(personId, `/memories/${encodeURIComponent(memory.id)}`);
  const view = () => {
    const remove = h('button', { class: 'btn btn-small btn-quiet-danger', type: 'button' }, 'Borrar');
    let armed = 0;
    remove.addEventListener('click', async () => {
      if (!armed) {
        remove.textContent = '¿Seguro?';
        armed = setTimeout(() => { armed = 0; remove.textContent = 'Borrar'; }, CONFIRM_DELETE_MS);
        return;
      }
      clearTimeout(armed);
      try {
        await api('DELETE', path());
        onDeleted(memory.id);
      } catch (error) {
        toast(error.message, 'error');
      }
    });
    el.replaceChildren(
      h('div', { class: 'memory-main' }, h('span', { class: 'memory-text' }, memory.text), tags),
      h('span', { class: 'memory-actions' },
        h('button', { class: 'btn btn-small btn-quiet', type: 'button', onclick: edit,
          'aria-label': `Editar: ${memory.text}` }, 'Editar'),
        remove));
  };
  const edit = () => {
    const area = h('textarea', { rows: 2, value: memory.text, 'aria-label': 'Texto del recuerdo', maxlength: 300 });
    const save = async () => {
      const text = area.value.trim();
      if (!text || text === memory.text) {
        view();
        return;
      }
      try {
        const saved = await api('PATCH', path(), { text });
        memory.text = saved?.text || text;
        view();
        onSaved(memory);
      } catch (error) {
        toast(error.message, 'error');
      }
    };
    area.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        save();
      } else if (event.key === 'Escape') {
        event.preventDefault();
        view();
      }
    });
    el.replaceChildren(h('div', { class: 'memory-edit' }, area, h('div', { class: 'row' },
      h('button', { class: 'btn btn-small btn-quiet', type: 'button', onclick: view }, 'Cancelar'),
      h('button', { class: 'btn btn-small btn-primary', type: 'button', onclick: save }, 'Guardar'))));
    area.focus();
  };
  view();
  return el;
}

export function createMemoryTools({ onChange }) {
  let personId = null;

  $('forget-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const input = $('forget-text');
    const text = input.value.trim();
    if (!text || !personId) return;
    try {
      let result = await api('POST', personPath(personId, '/forget'), { text });
      if (result.needs_confirmation) {
        const ok = await ask({
          title: 'Confirmar olvido',
          message: result.spoken_reply || '¿Seguro? No se puede deshacer.',
          confirm: 'Sí, olvidar',
          danger: true,
        });
        if (!ok) {
          toast('No he olvidado nada.');
          return;
        }
        result = await api('POST', personPath(personId, '/forget'), { text, confirm_token: result.confirm_token });
      }
      if (!result.handled) {
        toast('Eso no parece una petición de olvido. Prueba con «olvida lo de…».');
        return;
      }
      input.value = '';
      toast(result.spoken_reply || `Olvidados ${result.forgotten_memories} recuerdos.`);
      onChange();
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  $('btn-consolidate').addEventListener('click', async (event) => {
    const button = event.currentTarget;
    if (!personId) return;
    button.disabled = true;
    button.textContent = 'Consolidando…';
    try {
      const data = await api('POST', personPath(personId, '/consolidate'));
      const count = data.memories?.length || 0;
      toast(count ? `${count} ${count === 1 ? 'recuerdo nuevo' : 'recuerdos nuevos'}.` : 'Nada nuevo que recordar.');
      onChange();
    } catch (error) {
      toast(error.message, 'error');
    } finally {
      button.disabled = false;
      button.textContent = 'Consolidar ahora';
    }
  });

  return {
    setPerson(person) {
      personId = person?.id || null;
      $('memory-person').textContent = person ? `· ${person.is_guest ? 'invitado' : person.name}` : '';
    },
  };
}
