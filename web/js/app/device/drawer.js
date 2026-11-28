const PANEL_URL = '/panel?embed';

export function createDrawer(root, { onKey }) {
  let frame = null;
  let open = false;

  function load() {
    frame = document.createElement('iframe');
    frame.title = 'Panel';
    frame.src = PANEL_URL;
    frame.addEventListener('load', () => {
      if (open) frame.contentWindow?.focus();
    });
    root.append(frame);
  }

  function releaseFocus() {
    if (frame && document.activeElement === frame) frame.blur();
  }

  function set(next) {
    if (next === open) return;
    open = next;
    if (open && !frame) load();
    root.classList.toggle('open', open);
    root.inert = !open;
    if (open) frame.contentWindow?.focus();
    else releaseFocus();
  }

  window.addEventListener('message', (event) => {
    if (!frame || event.source !== frame.contentWindow || event.origin !== location.origin) return;
    const { source, action, key } = event.data || {};
    if (source !== 'jotahcron-panel') return;
    if (action === 'close') set(false);
    else if (action === 'key' && typeof key === 'string') onKey(key);
  });

  return {
    get open() { return open; },
    contains: (node) => root.contains(node),
    toggle: () => set(!open),
    close: () => set(false),
    releaseFocus,
  };
}
