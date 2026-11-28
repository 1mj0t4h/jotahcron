import { connectSocket } from '../shared/socket.js';
import { api, personPath } from '../shared/api.js';
import { activeOf, tintOf } from '../shared/personas.js';
import { applyAccent } from '../shared/tint.js';
import { toast } from '../shared/toast.js';
import { createHeader } from './header.js';
import { createProviders } from './providers.js';
import { createTabs } from './tabs.js';
import { createConversation } from './conversation.js';
import { createPeople } from './people.js';
import { createMemoryTools } from './memories.js';
import { createHistory } from './history.js';
import { createClearDialog } from './clear.js';
import { createCharacters } from './characters.js';
import { createSettings } from './settings.js';
import { createVoicePanel } from './voice.js';
import { bindEmbed } from './embed.js';

const HISTORY_TURNS = 30;

bindEmbed();

let displayTint = null;
let memoryOn = false;

function applyMemory(on) {
  memoryOn = on;
  document.body.classList.toggle('memory-off', !on);
  history.setMemory(on);
}

const header = createHeader({
  async onInterrupt() {
    try {
      await api('POST', '/api/interrupt');
    } catch (error) {
      toast(error.message, 'error');
    }
  },
});

const providers = createProviders();

let layoutMode = 'solo';
let shownPersona = null;

function showActive(persona) {
  shownPersona = persona;
  if (layoutMode === 'trio') header.setPersona('Los tres', null);
  else header.setPersona(persona?.name, persona ? characters.portraitOf(persona.id) : null);
  conversation.setCharacter(persona?.name);
  history.onActiveCharacter();
  applyAccent(tintOf(persona, { tint: displayTint }));
}

const characters = createCharacters({
  onActiveChange: showActive,
  onListChange() {
    history.onCharacters();
    showActive(characters.active);
  },
});

const conversation = createConversation({
  sendText: (text) => socket.send({ type: 'text', text, source: 'panel' }),
  speakerName: (id) => (id ? characters.nameOf(id) : characters.active?.name),
});

const history = createHistory({
  characters,
  onClear: (target) => clearDialog.open(target),
  onCount: (id, count) => people.setCount(id, count),
});

const clearDialog = createClearDialog({
  characters,
  async onCleared() {
    try {
      await people.refresh();
    } catch (error) {
      toast(error.message, 'error');
    }
    history.reload();
  },
});

async function showHistory(person) {
  try {
    const data = await api('GET', `${personPath(person.id, '/turns')}?limit=${HISTORY_TURNS}`);
    const name = person.is_guest ? 'La persona invitada' : person.name;
    conversation.showHistory(data.turns || [], memoryOn ? name : '');
  } catch (error) {
    toast(error.message, 'error');
  }
}

let relationsAsked = 0;
async function refreshRelations() {
  const asked = ++relationsAsked;
  try {
    const data = await api('GET', '/api/personas');
    if (asked === relationsAsked) characters.setPersonas(data);
  } catch {
  }
}

async function refreshCount(person) {
  if (!memoryOn) return;
  try {
    const data = await api('GET', personPath(person.id, '/memories'));
    people.setCount(person.id, (data.memories || []).length);
  } catch {
  }
}

const memoryTools = createMemoryTools({
  onChange() {
    history.onChange();
    if (people.active) refreshCount(people.active);
  },
});

const people = createPeople({
  onActiveChange(person) {
    memoryTools.setPerson(person);
    characters.setPerson(person.is_guest ? 'la persona invitada' : person.name);
    refreshRelations();
    return showHistory(person);
  },
  onList: (list, activeId) => history.setPeople(list, activeId),
});

const settings = createSettings({
  onSaved(config) {
    displayTint = config.display?.tint;
    showActive(characters.active || activeOf(config));
  },
});
const voicePanel = createVoicePanel();
voicePanel.load();

createTabs({
  onShow(id) {
    history.setVisible(id === 'historial');
    if (id === 'conversacion') conversation.onShow();
  },
});

async function loadAll() {
  const [config, status, voices, avatars, vertical] = await Promise.allSettled([
    api('GET', '/api/config'), api('GET', '/api/status'), api('GET', '/api/voices'), api('GET', '/api/avatars'),
    api('GET', '/api/vertical'),
  ]);
  if (config.status === 'fulfilled') {
    applyMemory(config.value.memory?.enabled === true);
    settings.load(config.value);
    characters.load(config.value);
    displayTint = config.value.display?.tint;
    showActive(characters.active);
  }
  if (status.status === 'fulfilled') {
    providers.setOllama(status.value.ollama);
    settings.setModels(status.value.ollama?.models || []);
    settings.setVision(status.value.vision);
  }
  if (voices.status === 'fulfilled') characters.setVoices(voices.value.voices || []);
  if (avatars.status === 'fulfilled') {
    settings.setAvatars(avatars.value.avatars || []);
    characters.setAvatars(avatars.value.avatars || []);
  }
  if (vertical.status === 'fulfilled') settings.setVertical(vertical.value);
  try {
    await people.refresh();
  } catch (error) {
    toast(error.message, 'error');
  }
}

let voicesOf = '';
function setProviders(next) {
  providers.setProviders(next);
  const tts = next?.tts || {};
  const key = `${tts.ok}:${tts.name}`;
  if (key === voicesOf) return;
  voicesOf = key;
  api('GET', '/api/voices').then((data) => characters.setVoices(data.voices || [])).catch(() => { voicesOf = ''; });
}

function handleMessage(msg) {
  switch (msg.type) {
    case 'hello':
      layoutMode = msg.layout?.mode === 'trio' ? 'trio' : 'solo';
      if (msg.persona?.id) characters.setActive(msg.persona);
      header.setState(msg.state);
      setProviders(msg.providers);
      settings.setVision(msg.vision);
      voicePanel.set(msg.voice);
      if (msg.vertical) settings.setVertical(msg.vertical);
      break;
    case 'vertical': settings.setVertical(msg); break;
    case 'vision': settings.setVision(msg.vision); break;
    case 'voice': voicePanel.set(msg.voice); break;
    case 'voice_calibration': voicePanel.load(); break;
    case 'providers': setProviders(msg.providers); break;
    case 'state': header.setState(msg.state); break;
    case 'persona':
      characters.setActive(msg.persona);
      refreshRelations();
      break;
    case 'layout':
      layoutMode = msg.mode === 'trio' ? 'trio' : 'solo';
      if (shownPersona) showActive(shownPersona);
      break;
    case 'assistant_done':
      conversation.handle(msg);
      if (memoryOn) {
        refreshRelations();
        history.onChange();
        clearDialog.refresh();
      }
      break;
    case 'transcript':
    case 'assistant_delta':
    case 'audio':
    case 'speak_text':
    case 'metrics':
      conversation.handle(msg);
      break;
    case 'person': people.setActive(msg.person); break;
    case 'memory':
      history.onChange(msg);
      clearDialog.refresh();
      if (people.active) refreshCount(people.active);
      if (msg.event === 'forgotten' && people.active) showHistory(people.active);
      break;
    case 'display':
      displayTint = msg.config?.tint;
      showActive(characters.active);
      settings.onDisplay(msg);
      break;
    case 'error': toast(msg.message || 'Algo salió mal en el servidor.', 'error'); break;
  }
}

const socket = connectSocket({
  role: 'panel',
  client: 'jotahcron-panel/0.1',
  onMessage: handleMessage,
  onStatus(status) {
    header.setConnection(status);
    document.body.classList.toggle('offline', status !== 'open');
    if (status === 'open') loadAll();
  },
});
