export function keepScreenAwake() {
  if (!('wakeLock' in navigator)) return () => {};
  let lock = null;
  const acquire = async () => {
    if (lock || document.visibilityState !== 'visible') return;
    try {
      lock = await navigator.wakeLock.request('screen');
      lock.addEventListener('release', () => { lock = null; });
    } catch {
    }
  };
  document.addEventListener('visibilitychange', acquire);
  acquire();
  return acquire;
}
