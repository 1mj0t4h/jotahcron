import { api } from '../shared/api.js';
import { h } from '../shared/dom.js';
import { toast } from '../shared/toast.js';

const STICK_PX = 80;

const $ = (id) => document.getElementById(id);
const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;

export function createConversation({ sendText, speakerName = () => '' }) {
  const list = $('transcript');
  const turns = new Map();

  function append(el) {
    const follow = list.scrollHeight - list.scrollTop - list.clientHeight < STICK_PX;
    list.querySelector('.transcript-empty')?.remove();
    list.append(el);
    if (follow) list.scrollTop = list.scrollHeight;
  }

  function message(role, text, { past = false, speaker = '' } = {}) {
    const label = role === 'assistant' ? h('div', { class: 'msg-speaker' }, speaker || '') : null;
    if (label) label.hidden = !speaker;
    const bubble = h('div', { class: 'bubble' }, text);
    const meta = h('div', { class: 'msg-meta' });
    const el = h('li', { class: `msg msg-${role}${past ? ' past' : ''}` }, label, bubble, meta);
    return { el, bubble, meta, label };
  }

  function setSpeaker(a, personaId) {
    const name = personaId && speakerName(personaId);
    if (!name || !a.label) return;
    a.label.textContent = name;
    a.label.hidden = false;
  }

  function entry(turn) {
    if (!turns.has(turn)) turns.set(turn, {});
    return turns.get(turn);
  }

  function assistant(turn) {
    const e = entry(turn);
    if (!e.assistant) {
      e.assistant = message('assistant', '', { speaker: speakerName(null) });
      e.assistant.el.classList.add('streaming');
      append(e.assistant.el);
    }
    return e.assistant;
  }

  function showEmpty() {
    list.replaceChildren(h('li', { class: 'transcript-empty' },
      'Todavía no hay conversación. Háblale al holograma o escríbele aquí abajo.'));
  }

  function handle(msg) {
    switch (msg.type) {
      case 'transcript': {
        const e = entry(msg.turn);
        if (msg.role === 'assistant') {
          assistant(msg.turn).bubble.textContent = msg.text;
          break;
        }
        e.user = message('user', msg.text);
        if (msg.elapsed_ms) e.user.meta.textContent = `Oído en ${seconds(msg.elapsed_ms)}`;
        append(e.user.el);
        break;
      }
      case 'assistant_delta': {
        const e = entry(msg.turn);
        if (msg.persona && e.assistant && e.persona && e.persona !== msg.persona) {
          e.assistant.el.classList.remove('streaming');
          e.assistant = null;
          e.split = true;
        }
        const a = assistant(msg.turn);
        if (msg.persona && e.persona !== msg.persona) {
          e.persona = msg.persona;
          setSpeaker(a, msg.persona);
        }
        a.bubble.append(msg.text);
        break;
      }
      case 'audio':
      case 'speak_text':
        if (msg.persona && !turns.get(msg.turn)?.split) setSpeaker(assistant(msg.turn), msg.persona);
        break;
      case 'assistant_done': {
        if (!msg.text && !turns.get(msg.turn)?.assistant) break;
        const a = assistant(msg.turn);
        a.el.classList.remove('streaming');
        if (msg.text && !turns.get(msg.turn)?.split) a.bubble.textContent = msg.text;
        if (msg.interrupted) a.meta.append(h('span', { class: 'tag' }, 'interrumpida'));
        break;
      }
      case 'metrics': {
        const a = turns.get(msg.turn)?.assistant;
        if (!a) break;
        const parts = [];
        if (msg.to_first_audio_ms) parts.push(`Primera voz en ${seconds(msg.to_first_audio_ms)}`);
        if (msg.llm_first_token_ms) parts.push(`LLM ${seconds(msg.llm_first_token_ms)}`);
        if (msg.model) parts.push(msg.model);
        a.meta.prepend(parts.join(' · '));
        break;
      }
    }
  }

  let personName = '';
  let characterName = '';
  function showNames() {
    $('conversation-person').textContent = personName && characterName ? `${personName} habla con ${characterName}`
      : '';
    $('chat-input').placeholder = characterName ? `Escríbele a ${characterName}…` : 'Escríbele algo…';
  }

  function showHistory(history, name) {
    turns.clear();
    personName = name || '';
    showNames();
    if (!history.length) {
      showEmpty();
      return;
    }
    list.replaceChildren(...history.map((turn) => message(turn.role === 'user' ? 'user' : 'assistant', turn.text,
      { past: true, speaker: turn.persona ? speakerName(turn.persona) : '' }).el),
      h('li', { class: 'transcript-divider' }, 'Ahora'));
    list.scrollTop = list.scrollHeight;
  }

  $('chat-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const input = $('chat-input');
    const text = input.value.trim();
    if (!text) return;
    if (sendText(text)) input.value = '';
    else toast('Sin conexión con el servidor.', 'error');
  });

  $('say-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const input = $('say-input');
    const text = input.value.trim();
    if (!text) return;
    try {
      await api('POST', '/api/say', { text });
      input.value = '';
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  showEmpty();
  return {
    handle,
    showHistory,
    setCharacter(name) {
      characterName = name || '';
      showNames();
    },
    onShow() {
      list.scrollTop = list.scrollHeight;
    },
  };
}
