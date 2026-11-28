export function chooserStep({ index, count }, key) {
  const n = Math.max(0, count | 0);
  if (!n) return { close: true };
  const at = Number.isInteger(index) && index >= 0 && index < n ? index : 0;
  if (key === 'm' || key === 'arrowdown') return { index: (at + 1) % n };
  if (key === 'arrowup') return { index: (at - 1 + n) % n };
  if (key === 'enter') return { choose: at };
  if (/^[1-9]$/.test(key)) {
    const pick = Number(key) - 1;
    return pick < n ? { choose: pick } : { index: at };
  }
  return { close: true };
}

export function modesOf(message) {
  const list = (Array.isArray(message?.modes) ? message.modes : [])
    .filter((m) => m && typeof m.id === 'string' && m.id)
    .map((m) => ({ id: m.id, name: m.name || m.id, summary: m.summary || '' }));
  if (!list.some((m) => m.id === 'normal')) list.unshift({ id: 'normal', name: 'Normal', summary: '' });
  return list;
}

export function createModeChooser({ $, save, toast, onOpen = () => {}, fetchVertical = async () => null }) {
  const sheet = $('mode-sheet');
  const list = $('mode-list');
  const problem = $('mode-problem');
  let message = null;
  let index = 0;

  const isOpen = () => sheet && !sheet.hidden;

  function render() {
    const modes = modesOf(message);
    const active = message?.active ?? 'normal';
    list.replaceChildren(...modes.map((mode, i) => {
      const item = document.createElement('li');
      item.className = 'mode-item';
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', String(i === index));
      if (mode.id === active) item.dataset.current = 'true';
      const number = document.createElement('kbd');
      number.textContent = String(i + 1);
      const name = document.createElement('strong');
      name.textContent = mode.name;
      const line = document.createElement('span');
      line.className = 'mode-line';
      line.append(name);
      if (mode.id === active) {
        const mark = document.createElement('em');
        mark.textContent = 'actual';
        line.append(mark);
      }
      const text = document.createElement('span');
      text.className = 'mode-text';
      text.append(line);
      if (mode.summary) {
        const summary = document.createElement('small');
        summary.textContent = mode.summary;
        text.append(summary);
      }
      item.append(number, text);
      item.addEventListener('pointerdown', (event) => {
        event.stopPropagation();
        choose(i);
      });
      return item;
    }));
    const why = message ? message.problem : 'Este servidor todavía no tiene modos.';
    problem.textContent = why || '';
    problem.hidden = !why;
  }

  async function choose(i) {
    const mode = modesOf(message)[i];
    close();
    if (!mode) return;
    if (mode.id === (message?.active ?? 'normal')) {
      toast(`Modo ${mode.name}`, 'info', { ms: 1600, key: 'vertical' });
      return;
    }
    try {
      await save(mode.id);
      toast(`Modo ${mode.name}`, 'info', { ms: 2400, key: 'vertical' });
    } catch (error) {
      toast(`No pude cambiar al modo ${mode.name}: ${error?.message || error}`, 'error');
    }
  }

  function close() {
    if (sheet) sheet.hidden = true;
  }

  async function open() {
    if (!sheet) return;
    onOpen();
    if (!message) message = await fetchVertical().catch(() => null) ?? message;
    const modes = modesOf(message);
    index = Math.max(0, modes.findIndex((m) => m.id === (message?.active ?? 'normal')));
    render();
    sheet.hidden = false;
  }

  return {
    open,
    close,
    get isOpen() {
      return isOpen();
    },
    set(next) {
      if (!next || typeof next !== 'object') return;
      message = next;
      const count = modesOf(message).length;
      if (index >= count) index = 0;
      if (isOpen()) render();
    },
    intercept(key) {
      if (!isOpen()) return false;
      const step = chooserStep({ index, count: modesOf(message).length }, key);
      if (step.close) close();
      else if (step.choose !== undefined) choose(step.choose);
      else {
        index = step.index;
        render();
      }
      return true;
    },
  };
}
