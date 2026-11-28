import { api, personPath } from '../shared/api.js';
import { h } from '../shared/dom.js';
import { toast } from '../shared/toast.js';
import { ask } from './dialog.js';

const $ = (id) => document.getElementById(id);

export const personLabel = (p) => `${p.is_guest ? 'Invitado' : p.name}${p.memory_count
  ? ` · ${p.memory_count} ${p.memory_count === 1 ? 'recuerdo' : 'recuerdos'}` : ''}`;

export function createPeople({ onActiveChange, onList = () => {} }) {
  const select = $('person-select');
  let people = [];
  let activeId = null;

  const active = () => people.find((p) => p.id === activeId) || null;

  function render() {
    select.replaceChildren(...people.map((p) => h('option', { value: p.id }, personLabel(p))));
    select.value = activeId ?? '';
    $('btn-delete-person').disabled = !active() || active().is_guest;
    onList(people, activeId);
  }

  function setActive(person) {
    const index = people.findIndex((p) => p.id === person.id);
    if (index >= 0) people[index] = person;
    else people.push(person);
    const changed = person.id !== activeId;
    activeId = person.id;
    render();
    if (changed) onActiveChange(person);
  }

  async function refresh() {
    const data = await api('GET', '/api/people');
    people = data.people || [];
    activeId = data.active;
    render();
    if (active()) onActiveChange(active());
  }

  async function activate(id) {
    try {
      setActive(await api('POST', personPath(id, '/activate')));
    } catch (error) {
      toast(error.message, 'error');
      render();
    }
  }

  select.addEventListener('change', () => activate(select.value));

  $('btn-new-person').addEventListener('click', async () => {
    const name = await ask({
      title: 'Nueva persona',
      message: 'El holograma también aprende nombres solo, cuando alguien se presenta.',
      confirm: 'Crear',
      input: { label: 'Nombre' },
    });
    if (!name) return;
    try {
      const person = await api('POST', '/api/people', { name });
      await activate(person.id);
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  $('btn-delete-person').addEventListener('click', async () => {
    const person = active();
    if (!person) return;
    const ok = await ask({
      title: `¿Borrar a ${person.name}?`,
      message: 'Se eliminan todos sus recuerdos y conversaciones de este equipo. No se puede deshacer.',
      confirm: 'Borrar',
      danger: true,
    });
    if (!ok) return;
    try {
      await api('DELETE', personPath(person.id));
      toast(`${person.name} ya no está en la memoria.`);
      await refresh();
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  return {
    refresh,
    setActive,
    get active() { return active(); },
    setCount(id, count) {
      const person = people.find((p) => p.id === id);
      if (!person || person.memory_count === count) return;
      person.memory_count = count;
      render();
    },
  };
}
