const TEXT_TYPES = new Set(['text', 'search', 'email', 'url', 'tel', 'password', 'number']);

const typing = (el) => Boolean(el?.closest?.('textarea, select, [contenteditable]:not([contenteditable="false"])'))
  || (el?.tagName === 'INPUT' && TEXT_TYPES.has(el.type));

function layerOpen() {
  try {
    return document.querySelector('dialog[open], :popover-open') !== null;
  } catch {
    return document.querySelector('dialog[open]') !== null;
  }
}

export function bindEmbed() {
  if (!document.documentElement.classList.contains('embed')) return;
  const tell = (message) => window.parent.postMessage({ source: 'jotahcron-panel', ...message }, location.origin);
  document.getElementById('btn-close-drawer').addEventListener('click', () => tell({ action: 'close' }));
  window.addEventListener('keydown', (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing || event.repeat) return;
    if (event.key === 'Escape') {
      if (!event.defaultPrevented && !layerOpen()) tell({ action: 'key', key: 'Escape' });
    } else if (event.key.length === 1 && event.key !== ' ' && !typing(event.target)
      && !document.querySelector('dialog[open]')) {
      tell({ action: 'key', key: event.key });
    }
  });
}
