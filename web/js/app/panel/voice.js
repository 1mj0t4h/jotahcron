import { api } from '../shared/api.js';
import { ask } from './dialog.js';
import { toast } from '../shared/toast.js';

const $ = (id) => document.getElementById(id);
const DEVICE_NAME = { pc: 'Esta PC', phone: 'El teléfono' };

function when(iso) {
  const date = iso ? new Date(iso) : null;
  if (!date || Number.isNaN(date.getTime())) return '';
  return date.toLocaleString('es', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function deviceLine(kind, entry) {
  const name = DEVICE_NAME[kind];
  if (!entry) return `${name}: sin calibrar.`;
  const parts = [`${name}: calibrada el ${when(entry.at)}`];
  if (Number.isFinite(entry.threshold)) {
    parts.push(entry.in_use
      ? `umbral ${entry.threshold.toFixed(3)} en uso (el «no» desde ${entry.near_threshold.toFixed(3)})`
      : `umbral ${entry.threshold.toFixed(3)} sin usar: moviste el umbral a mano después`);
  }
  if (entry.voiceprint) parts.push('tu voz aprendida');
  else if (entry.stale_voiceprint) parts.push('tu voz se aprendió con otro modelo: vuelve a calibrar');
  else parts.push('sin tu voz');
  return `${parts.join(' · ')}.`;
}

export function createVoicePanel() {
  const status = $('voice-status');
  const calibrate = $('btn-voice-calibrate');
  const clear = $('btn-voice-clear');
  const toggle = document.querySelector('[data-path="audio.only_my_voice"]');
  let view = null;

  function render() {
    if (!view) return;
    const lines = ['pc', 'phone'].map((kind) => deviceLine(kind, view.devices?.[kind]));
    let state = 'off';
    const learned = Object.values(view.devices || {}).some((d) => d?.voiceprint);
    if (view.calibrating) {
      state = 'warn';
      lines.unshift(`Calibrando en ${view.calibrating.device === 'phone' ? 'el teléfono' : 'el holograma de esta PC'}…`);
    } else if (view.only_my_voice && !learned) {
      state = 'warn';
      lines.push('«Solo mi voz» está encendido, pero todavía no aprendí tu voz: calibra primero.');
    } else if (view.only_my_voice && view.model === 'error') {
      state = 'warn';
      lines.push(`«Solo mi voz» no puede funcionar: ${view.model_error || 'falta el modelo de voz'}. Mientras, oye a todos.`);
    } else if (view.only_my_voice && view.model === 'none') {
      state = 'warn';
      lines.push('Este servidor no tiene el modelo de voz: «Solo mi voz» oye a todos.');
    } else if (view.active) {
      state = 'ready';
      lines.push(view.devices?.[view.listening]?.voiceprint
        ? 'Solo tu voz la activa.'
        : `Solo mi voz: encendido, pero ${view.listening === 'phone' ? 'el teléfono' : 'esta PC'} no tiene tu voz y oye a todos.`);
    } else if (view.only_my_voice && view.model === 'loading') {
      lines.push('Cargando el modelo de voz…');
    }
    status.dataset.state = state;
    status.textContent = lines.join(' ');
    calibrate.textContent = view.calibrating ? 'Cancelar calibración' : 'Calibrar mi voz';
    calibrate.setAttribute('aria-pressed', String(Boolean(view.calibrating)));
    clear.disabled = !view.devices?.pc && !view.devices?.phone;
    if (toggle && document.activeElement !== toggle) toggle.checked = view.only_my_voice === true;
  }

  calibrate.addEventListener('click', async () => {
    const on = !view?.calibrating;
    try {
      view = await api('POST', '/api/voice/calibrate', { on });
      render();
      if (on) toast(view.calibrating?.device === 'phone'
        ? 'Lee las frases que aparecen en el teléfono.' : 'Lee las frases que aparecen en el holograma.');
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  clear.addEventListener('click', async () => {
    const ok = await ask({ title: 'Borrar mi voz', danger: true, confirm: 'Borrar',
      message: 'Se borran tu huella de voz y el volumen calibrado de esta PC y del teléfono. Después oye a todos, '
        + 'con el umbral manual.' });
    if (!ok) return;
    try {
      view = await api('DELETE', '/api/voice');
      render();
      toast('Borré tu voz. Ahora oigo a todos con el umbral manual.');
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  return {
    async load() {
      try {
        view = await api('GET', '/api/voice');
        render();
      } catch {
      }
    },
    set(next) {
      if (!next) return;
      view = next;
      render();
    },
  };
}
