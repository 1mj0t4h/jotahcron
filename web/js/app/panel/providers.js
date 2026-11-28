import { h } from '../shared/dom.js';

const $ = (id) => document.getElementById(id);

function statusOf(provider) {
  if (provider?.ok) return 'ok';
  return provider?.loading ? 'loading' : 'error';
}

function statusText(provider) {
  return { ok: 'Listo', loading: 'Cargando…', error: 'No disponible' }[statusOf(provider)];
}

function chip(id, name, value, status, title, rows, error) {
  const popover = h('div', { id: `pop-${id}`, popover: 'auto', class: 'popover' },
    h('h4', {}, title),
    h('dl', {}, rows.filter(([, v]) => v).map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)])),
    error ? h('p', { class: 'error-text' }, error) : null);
  const button = h('button', { class: 'chip', type: 'button', popovertarget: popover.id, dataset: { status } },
    h('i', { class: 'dot', 'aria-hidden': 'true' }),
    h('span', { class: 'chip-name' }, name),
    h('span', {}, value));
  popover.addEventListener('beforetoggle', (event) => {
    if (event.newState !== 'open') return;
    const box = button.getBoundingClientRect();
    popover.style.top = `${box.bottom + 8}px`;
    popover.style.left = `${Math.max(12, Math.min(box.left, window.innerWidth - 332))}px`;
  });
  return [button, popover];
}

export function createProviders() {
  let providers = null;
  let ollama = null;

  function render() {
    if (!providers) return;
    const { llm = {}, stt = {}, tts = {} } = providers;
    const llmError = llm.error || (ollama && !ollama.ok ? 'Ollama no responde' : null);
    $('providers').replaceChildren(
      ...chip('llm', 'LLM', llm.chat || 'sin modelo', statusOf(llm), 'Modelos de lenguaje', [
        ['Estado', statusText(llm)],
        ['Conversación', llm.chat],
        ['Memoria', llm.memory],
        ['Ollama', ollama?.version ? `v${ollama.version}` : null],
      ], llmError),
      ...chip('stt', 'STT', stt.name || 'ninguno', statusOf(stt), 'Reconocimiento de voz', [
        ['Estado', statusText(stt)], ['Proveedor', stt.name],
      ], stt.error),
      ...chip('tts', 'TTS', tts.name || 'ninguno', statusOf(tts), 'Síntesis de voz', [
        ['Estado', statusText(tts)], ['Proveedor', tts.name],
      ], tts.error || (tts.ok === false && !tts.loading ? 'El holograma usará la voz del navegador.' : null)),
    );
  }

  return {
    setProviders(next) {
      providers = next;
      render();
    },
    setOllama(next) {
      ollama = next;
      render();
    },
  };
}
