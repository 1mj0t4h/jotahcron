const HIDE_AFTER_MS = 2000;

export function autoHideCursor(root = document.body) {
  let timer = 0;
  const show = () => {
    root.classList.remove('idle');
    clearTimeout(timer);
    timer = setTimeout(() => root.classList.add('idle'), HIDE_AFTER_MS);
  };
  window.addEventListener('pointermove', show);
  window.addEventListener('pointerdown', show);
  show();
}
