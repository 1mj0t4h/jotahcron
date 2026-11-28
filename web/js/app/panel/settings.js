import { api } from '../shared/api.js';
import { h } from '../shared/dom.js';
import { toast } from '../shared/toast.js';

const SAVE_DELAY_MS = 450;
const IDENTITY_CALIBRATION = {
  corners: [[0, 0], [1, 0], [1, 1], [0, 1]], mirror_x: false, mirror_y: false, rotate: 0, scale: 1, offset: [0, 0],
};
const FORMATS = {
  ms: (v) => `${Math.round(v)} ms`,
  s: (v) => `${Math.round(v)} s`,
  x: (v) => `${v.toFixed(2)}×`,
  pct: (v) => `${Math.round(v * 100)} %`,
  px: (v) => `${Math.round(v)} px`,
};

const $ = (id) => document.getElementById(id);

const read = (obj, path) => path.split('.').reduce((node, key) => node?.[key], obj);

function nest(path, value) {
  return path.split('.').reduceRight((inner, key) => ({ [key]: inner }), value);
}

function merge(target, patch) {
  for (const [key, value] of Object.entries(patch)) {
    const isObject = value && typeof value === 'object' && !Array.isArray(value);
    target[key] = isObject ? merge(target[key] || {}, value) : value;
  }
  return target;
}

function format(output, value) {
  const style = output.dataset.format;
  if (FORMATS[style]) return FORMATS[style](value);
  return style ? Number(value).toFixed(Number(style)) : String(value);
}

const twoValued = (el) => 'on' in el.dataset && 'off' in el.dataset;

function controlValue(el) {
  if (el.type === 'checkbox') return twoValued(el) ? el.dataset[el.checked ? 'on' : 'off'] : el.checked;
  if (el.type === 'radio') return el.checked ? el.value : undefined;
  if (el.type === 'range' || el.type === 'number') return Number(el.value);
  return el.value;
}

function setControl(el, value) {
  if (value === undefined) return;
  if (el.type === 'checkbox') el.checked = twoValued(el) ? value === el.dataset.on : Boolean(value);
  else if (el.type === 'radio') el.checked = el.value === String(value);
  else el.value = value;
}

function fillSelect(select, options) {
  select.replaceChildren(...options.map(({ value, label }) => h('option', { value }, label)));
}

export function createSettings({ onSaved }) {
  const root = $('ajustes');
  let controls = [...root.querySelectorAll('[data-path]')];
  const status = $('save-status');
  let config = {};
  let pending = {};
  let timer = 0;
  let calibrating = false;
  let broadcastDisplayJson = '';

  function setStatus(state, text) {
    status.dataset.state = state;
    status.textContent = text;
  }

  function showOutput(path, value) {
    const output = root.querySelector(`output[data-for="${path}"]`);
    if (output && value !== undefined) output.textContent = format(output, value);
  }

  function showLook(look = read(config, 'display.look') ?? 'real') {
    for (const el of root.querySelectorAll('[data-look]')) el.style.display = el.dataset.look === look ? '' : 'none';
  }

  function render({ only = '', skipFocused = false } = {}) {
    if ('display.look'.startsWith(only)) showLook();
    for (const el of controls) {
      if (!el.dataset.path.startsWith(only)) continue;
      if (skipFocused && el === document.activeElement && el.type !== 'radio') continue;
      const value = read(config, el.dataset.path);
      if (el.tagName === 'SELECT' && value !== undefined && ![...el.options].some((o) => o.value === String(value))) {
        el.append(h('option', { value: String(value) }, String(value)));
      }
      setControl(el, value);
      showOutput(el.dataset.path, value);
    }
  }

  async function flush() {
    const patch = pending;
    pending = {};
    try {
      config = await api('PATCH', '/api/config', patch);
      setStatus('saved', 'Guardado');
      onSaved(config);
    } catch (error) {
      setStatus('error', 'No se pudo guardar');
      toast(error.message, 'error');
    }
  }

  root.addEventListener('input', (event) => {
    const el = event.target.closest('[data-path]');
    if (!el) return;
    const value = controlValue(el);
    if (value === undefined || (el.required && value === '')) return;
    showOutput(el.dataset.path, value);
    if (el.dataset.path === 'display.look') showLook(value);
    merge(pending, nest(el.dataset.path, value));
    setStatus('saving', 'Guardando…');
    clearTimeout(timer);
    timer = setTimeout(flush, SAVE_DELAY_MS);
  });

  const calibrateButton = $('btn-calibrate');
  function showCalibrating(on) {
    calibrating = on;
    calibrateButton.setAttribute('aria-pressed', String(on));
    calibrateButton.textContent = on ? 'Terminar calibración' : 'Calibrar proyección';
  }

  calibrateButton.addEventListener('click', async () => {
    const on = !calibrating;
    try {
      await api('POST', '/api/display/calibrate', { on });
      showCalibrating(on);
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  $('btn-reset-calibration').addEventListener('click', async () => {
    try {
      config = await api('PATCH', '/api/config', { display: { calibration: IDENTITY_CALIBRATION } });
      toast('Calibración restablecida.');
    } catch (error) {
      toast(error.message, 'error');
    }
  });

  return {
    load(next) {
      config = next;
      broadcastDisplayJson = JSON.stringify(next.display);
      render();
    },
    onDisplay(msg) {
      const json = JSON.stringify(msg.config);
      const changed = json !== broadcastDisplayJson;
      broadcastDisplayJson = json;
      config = { ...config, display: msg.config };
      render({ only: 'display.', skipFocused: true });
      if (msg.calibrate === true || (msg.calibrate === false && !changed)) showCalibrating(msg.calibrate);
    },
    setModels(models) {
      const chat = models.filter((m) => m.capabilities?.includes('completion'));
      const options = [{ value: 'auto', label: 'Automático' }, ...chat.map((m) => ({
        value: m.name,
        label: m.is_cloud ? `${m.name} · nube` : `${m.name}${m.size_gb ? ` · ${m.size_gb} GB` : ''}`,
      }))];
      for (const select of root.querySelectorAll('select[data-models]')) fillSelect(select, options);
      render();
    },
    setVision(vision) {
      if (!vision) return;
      if (typeof vision.enabled === 'boolean' && pending.vision?.enabled === undefined) {
        config = { ...config, vision: { ...config.vision, enabled: vision.enabled } };
        render({ only: 'vision.enabled' });
      }
      const line = $('vision-status');
      const enabled = vision.enabled ?? read(config, 'vision.enabled');
      let state = 'off';
      let text;
      if (!vision.available) {
        state = 'warn';
        text = `No puede mirar: ${vision.reason || 'no hay un modelo con visión.'}`;
      } else if (!enabled) {
        text = `Desactivada. Miraría con ${vision.model}.`;
      } else if (vision.camera) {
        state = 'ready';
        text = `Mira con ${vision.model}. El holograma tiene la cámara abierta.`;
      } else {
        state = 'warn';
        text = `Mira con ${vision.model}, pero el holograma no tiene la cámara abierta (sin permiso, sin cámara `
          + 'o la ventana no está a la vista).';
      }
      line.dataset.state = state;
      line.textContent = text;
    },
    setVertical(info) {
      if (!info || typeof info !== 'object') return;
      const modes = (Array.isArray(info.modes) ? info.modes : []).filter((m) => m && typeof m.id === 'string');
      if (!modes.some((m) => m.id === 'normal')) modes.unshift({ id: 'normal', name: 'Normal' });
      const box = $('vertical-modes');
      const ids = [...box.querySelectorAll('input')].map((el) => el.value).join(' ');
      if (ids !== modes.map((m) => m.id).join(' ')) {
        box.replaceChildren(...modes.map((m) => h('label', { title: m.summary || '' },
          h('input', { type: 'radio', name: 'vertical', value: m.id, 'data-path': 'vertical.active' }),
          h('span', {}, m.name || m.id))));
        controls = [...root.querySelectorAll('[data-path]')];
      }
      if (typeof info.active === 'string' && pending.vertical?.active === undefined) {
        config = { ...config, vertical: { ...config.vertical, active: info.active } };
      }
      render({ only: 'vertical.' });
      const line = $('vertical-status');
      const current = info.active !== 'normal' ? info.current : null;
      let text;
      if (current?.example) {
        text = `Datos de ejemplo. Para usar los tuyos, copia vertical/${current.id}/lote.ejemplo.json a kb/${current.id}/lote.json y edítalo.`;
      } else if (current && current.own === false) {
        const summary = typeof current.data?.fuente?.resumen === 'string' ? current.data.fuente.resumen : 'Datos del modo.';
        text = `${summary} Para usar otro lote, copia vertical/${current.id}/lote.ejemplo.json a kb/${current.id}/lote.json y edítalo.`;
      } else if (current) {
        text = `Tus datos (kb/${current.id}/lote.json).`;
      } else {
        text = 'Modo normal: los personajes como siempre, sin escenas ni datos del campo.';
      }
      if (info.problem) text = `${text} ${info.problem}`;
      line.dataset.state = info.problem ? 'warn' : current ? 'ready' : 'off';
      line.textContent = text;
    },
    setAvatars(avatars) {
      fillSelect($('avatar-select'), [{ value: 'auto', label: 'Automático' }, ...avatars.map((a) => ({
        value: a.kind === 'photo' && a.url ? a.url : a.id,
        label: a.id === 'procedural' ? 'Procedural (sin archivo)' : (a.label || a.id),
      }))]);
      render();
    },
  };
}
