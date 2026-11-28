const FIRST_FRAME_WAIT_MS = 1500;

export function createCamera({ onChange }) {
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.hidden = true;
  video.setAttribute('aria-hidden', 'true');
  document.body.append(video);

  let stream = null;
  let wanted = false;
  let state = 'off';
  let opening = null;

  function set(next, error = null) {
    if (next === state && !error) return;
    state = next;
    onChange(state, error);
  }

  function stopStream() {
    const s = stream;
    stream = null;
    video.pause();
    video.srcObject = null;
    s?.getTracks().forEach((track) => track.stop());
  }

  async function open() {
    if (!navigator.mediaDevices?.getUserMedia) {
      set('unavailable');
      return;
    }
    set('opening');
    try {
      const s = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' },
      });
      if (!wanted) {
        s.getTracks().forEach((track) => track.stop());
        set('off');
        return;
      }
      stream = s;
      for (const track of s.getVideoTracks()) {
        track.addEventListener('ended', () => {
          if (stream !== s) return;
          stopStream();
          set('unavailable');
        });
      }
      video.srcObject = s;
      await video.play().catch(() => {});
      set('on');
    } catch (error) {
      console.warn('Camera unavailable', error);
      stopStream();
      set(error?.name === 'NotAllowedError' || error?.name === 'SecurityError' ? 'denied' : 'unavailable', error);
    }
  }

  async function want(on) {
    wanted = on;
    if (opening) await opening;
    if (wanted && !stream && state !== 'denied') {
      opening = open().finally(() => { opening = null; });
      await opening;
    } else if (!wanted && (stream || state === 'on')) {
      stopStream();
      set('off');
    } else if (!wanted && state === 'denied') {
      set('off');
    }
  }

  function waitForFrame() {
    if (video.readyState >= 2 && video.videoWidth > 0) return Promise.resolve(true);
    return new Promise((resolve) => {
      const done = (ok) => {
        clearTimeout(timer);
        video.removeEventListener('loadeddata', onData);
        resolve(ok);
      };
      const onData = () => done(video.videoWidth > 0);
      const timer = setTimeout(() => done(video.videoWidth > 0), FIRST_FRAME_WAIT_MS);
      video.addEventListener('loadeddata', onData);
    });
  }

  async function capture({ maxSide = 512, quality = 0.8 } = {}) {
    if (state !== 'on' || !stream || !(await waitForFrame())) return null;
    const scale = Math.min(1, maxSide / Math.max(video.videoWidth, video.videoHeight));
    const width = Math.max(1, Math.round(video.videoWidth * scale));
    const height = Math.max(1, Math.round(video.videoHeight * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const g = canvas.getContext('2d');
    g.imageSmoothingQuality = 'high';
    g.drawImage(video, 0, 0, width, height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
    canvas.width = 0;
    canvas.height = 0;
    if (!blob) return null;
    return { data: await blob.arrayBuffer(), mime: 'image/jpeg', width, height };
  }

  return {
    want,
    capture,
    get state() { return state; },
    get on() { return state === 'on'; },
  };
}
