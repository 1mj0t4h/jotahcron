const RENDERER_KEYS = new Set(['1', '2', '3', '4', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright',
  'r', 'm', 'v', 't', '+', '-', '=', '_', 'add', 'subtract', 'enter', 'escape']);
const MODIFIERS = new Set(['shift', 'control', 'alt', 'altgraph', 'meta', 'capslock', 'numlock', 'fn']);

export function bindKeys({ isCalibrating, intercept, actions, onPushToTalk, onCalibrationEnd }) {
  const ignored = (event) =>
    event.ctrlKey || event.metaKey || event.altKey || event.target.closest?.('input, textarea, [contenteditable]');

  window.addEventListener('keydown', (event) => {
    if (ignored(event)) return;
    const key = event.key.toLowerCase();
    if (!MODIFIERS.has(key) && intercept(key)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (event.code === 'Space') {
      event.preventDefault();
      if (!event.repeat) onPushToTalk(true);
      return;
    }
    if (isCalibrating() && RENDERER_KEYS.has(key)) {
      if (key === 'enter' || key === 'escape') onCalibrationEnd();
      return;
    }
    const action = actions[key];
    if (!action || event.repeat) return;
    event.preventDefault();
    action();
  });

  window.addEventListener('keyup', (event) => {
    if (event.code === 'Space' && !ignored(event)) onPushToTalk(false);
  });
  window.addEventListener('blur', () => onPushToTalk(false));

  return {
    press(name) {
      const key = name.toLowerCase();
      if (MODIFIERS.has(key) || intercept(key)) return;
      if (isCalibrating() && RENDERER_KEYS.has(key)) return;
      actions[key]?.();
    },
  };
}
