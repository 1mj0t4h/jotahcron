const STATE_TEXT = {
  idle: 'En reposo', listening: 'Escuchando', transcribing: 'Transcribiendo', thinking: 'Pensando', speaking: 'Hablando',
};
const CONNECTION_TEXT = { connecting: 'Conectando…', open: 'Conectado', closed: 'Sin conexión · reintentando' };
const BUSY = new Set(['transcribing', 'thinking', 'speaking']);

const $ = (id) => document.getElementById(id);

export function createHeader({ onInterrupt }) {
  const status = $('conn');
  const interrupt = $('btn-interrupt');
  const img = $('now-portrait');
  interrupt.addEventListener('click', onInterrupt);
  let connection = 'connecting';
  let state = null;
  let initial = '';
  img.addEventListener('error', () => {
    img.hidden = true;
    $('now-initial').textContent = initial;
  });

  function render() {
    status.dataset.status = connection;
    status.dataset.state = state || 'offline';
    $('conn-text').textContent = connection === 'open' ? STATE_TEXT[state] || CONNECTION_TEXT.open
      : CONNECTION_TEXT[connection];
    interrupt.classList.toggle('is-busy', connection === 'open' && BUSY.has(state));
  }

  return {
    setConnection(next) {
      connection = next;
      if (next !== 'open') state = null;
      render();
    },
    setState(next) {
      state = next || null;
      render();
    },
    setPersona(name, portrait) {
      if (!name) return;
      $('persona-title').textContent = name;
      document.title = `${name} · panel`;
      initial = name.charAt(0).toUpperCase();
      img.hidden = !portrait;
      if (portrait && img.getAttribute('src') !== portrait) img.src = portrait;
      $('now-initial').textContent = portrait ? '' : initial;
    },
  };
}
