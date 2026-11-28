const VISIBLE_MS = 4200;

export function toast(message, kind = 'info', { ms = VISIBLE_MS, key = '' } = {}) {
  const host = document.getElementById('toasts');
  if (!host || !message) return;
  if (key) [...host.children].find((el) => el.dataset.key === key)?.remove();
  const item = document.createElement('div');
  item.className = `toast toast-${kind}`;
  item.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  if (key) item.dataset.key = key;
  item.textContent = message;
  host.append(item);
  while (host.children.length > 4) host.firstElementChild.remove();
  setTimeout(() => {
    item.classList.add('leaving');
    item.addEventListener('transitionend', () => item.remove(), { once: true });
    setTimeout(() => item.remove(), 600);
  }, ms);
}
