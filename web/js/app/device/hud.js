const REFRESH_MS = 500;
const seconds = (ms) => (Number.isFinite(ms) ? `${(ms / 1000).toFixed(2)} s` : '—');

export function createHud(root, { readInfo }) {
  const fields = {};
  for (const el of root.querySelectorAll('[data-hud]')) fields[el.dataset.hud] = el;
  const fill = root.querySelector('.meter-fill');
  const floorMark = root.querySelector('.meter-floor');
  const thresholdMark = root.querySelector('.meter-threshold');
  let timer = 0;

  function set(name, value) {
    if (fields[name]) fields[name].textContent = value ?? '—';
  }

  function refresh() {
    const info = readInfo();
    set('renderer', info.renderer);
    set('fps', info.fps ? `${info.fps} · ${info.quality || ''}` : '—');
    if (info.vertical !== undefined) set('vertical', info.vertical);
  }

  return {
    set,
    toggle() {
      root.hidden = !root.hidden;
      clearInterval(timer);
      if (!root.hidden) {
        refresh();
        timer = setInterval(refresh, REFRESH_MS);
      }
    },
    level({ level, floorLevel, thresholdLevel }) {
      if (root.hidden) return;
      fill.style.transform = `scaleX(${level})`;
      floorMark.style.left = `${floorLevel * 100}%`;
      thresholdMark.style.left = `${thresholdLevel * 100}%`;
    },
    metrics(m) {
      set('stt', seconds(m.stt_ms));
      set('llm', `${seconds(m.llm_first_token_ms)}${m.model ? ` · ${m.model}` : ''}`);
      set('tts', seconds(m.tts_first_audio_ms));
      set('first-audio', seconds(m.to_first_audio_ms));
    },
    roundTrip(ms) { set('round-trip', seconds(ms)); },
  };
}
