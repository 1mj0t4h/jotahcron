const STORE_KEY = 'jotahcron.panel.tab';
const ALIASES = { persona: 'historial', ajustes: 'avanzado' };

function stored() {
  try {
    return localStorage.getItem(STORE_KEY);
  } catch {
    return null;
  }
}

function store(id) {
  try {
    localStorage.setItem(STORE_KEY, id);
  } catch {
  }
}

export function createTabs({ onShow = () => {} } = {}) {
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const panelOf = (tab) => document.getElementById(tab.getAttribute('aria-controls'));
  const byPanel = (id) => tabs.find((tab) => tab.getAttribute('aria-controls') === (ALIASES[id] || id));
  let current = null;

  function select(tab, { focus = false } = {}) {
    if (!tab) return;
    for (const other of tabs) {
      const on = other === tab;
      other.setAttribute('aria-selected', String(on));
      other.tabIndex = on ? 0 : -1;
      panelOf(other).hidden = !on;
    }
    if (focus) tab.focus();
    if (tab === current) return;
    current = tab;
    store(panelOf(tab).id);
    onShow(panelOf(tab).id);
  }

  for (const tab of tabs) {
    tab.addEventListener('click', () => select(tab));
    tab.addEventListener('keydown', (event) => {
      const at = tabs.indexOf(tab);
      const next = {
        ArrowRight: tabs[(at + 1) % tabs.length],
        ArrowLeft: tabs[(at - 1 + tabs.length) % tabs.length],
        Home: tabs[0],
        End: tabs[tabs.length - 1],
      }[event.key];
      if (!next || event.altKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      select(next, { focus: true });
    });
  }

  const hash = decodeURIComponent(location.hash.slice(1));
  const first = byPanel(hash) || byPanel(stored() || '') || tabs[0];
  if (hash) history.replaceState(null, '', location.pathname + location.search);
  select(first);

  return {
    show: (id) => select(byPanel(id)),
    get current() { return current ? panelOf(current).id : null; },
  };
}
