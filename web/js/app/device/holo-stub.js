import { avatarUrl, isPortrait } from '../shared/personas.js';

const TINTS = {
  natural: [170, 190, 255],
  cyan: [64, 224, 255],
  magenta: [255, 95, 210],
  green: [76, 245, 155],
  amber: [255, 181, 71],
};
const PULSE_COLORS = {
  'memory-saved': [120, 255, 190],
  'memory-forgotten': [255, 170, 90],
  glitch: [255, 255, 255],
  error: [255, 80, 80],
};
const EXPRESSION_GLOW = { happy: 1.2, surprised: 1.25, angry: 1.1, sad: 0.75, relaxed: 0.9 };
const PIXEL_RATIO_CAP = { low: 1, medium: 1.5, high: 2 };
const SWAP_OUT_MS = 260;
const SWAP_BLACK_MS = 120;
const SWAP_IN_MS = 420;

const PORTRAIT_HEIGHT = 0.92;
const isVrm = (which) => (which instanceof File ? /\.vrm$/i.test(which.name) : /\.vrm$/i.test(String(which)));
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const nameOf = (which) => (which instanceof File ? which.name : String(which).split('/').pop());

function loadImage(which) {
  const file = which instanceof File;
  const url = file ? URL.createObjectURL(which) : avatarUrl(which);
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.decoding = 'async';
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error(`No pude cargar el retrato ${nameOf(which)}`));
    image.src = url;
  }).finally(() => {
    if (file) URL.revokeObjectURL(url);
  });
}

const proceduralIn = (fallback) => [fallback].flat().find((f) => typeof f === 'string' && f.startsWith('procedural'));

function mergeDeep(base, patch) {
  const out = { ...base };
  for (const [key, value] of Object.entries(patch || {})) {
    const isObject = value && typeof value === 'object' && !Array.isArray(value);
    out[key] = isObject ? mergeDeep(base?.[key], value) : value;
  }
  return out;
}

const rgba = ([r, g, b], a) => `rgba(${r},${g},${b},${a})`;

export function createStubHologram(container, { display = {} } = {}) {
  const canvas = document.createElement('canvas');
  canvas.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;display:block;background:#000';
  container.append(canvas);
  const g = canvas.getContext('2d');

  let config = mergeDeep({}, display);
  let state = 'idle';
  let analyser = null;
  let samples = null;
  let mouth = 0;
  let voice = 0;
  let mic = 0;
  let caption = null;
  let calibrating = false;
  let pulse = null;
  let expression = { name: 'neutral', intensity: 0, until: 0 };
  let avatar = config.avatar && !isVrm(config.avatar) && config.avatar !== 'auto' ? config.avatar : 'procedural';
  let portrait = null;
  let portraitToken = 0;
  if (isPortrait(avatar)) {
    const token = ++portraitToken;
    loadImage(avatar).then((image) => { if (token === portraitToken) portrait = image; })
      .catch(() => { if (token === portraitToken) avatar = 'procedural'; });
  }
  let fade = null;
  let fps = 0;
  let frames = 0;
  let fpsSince = performance.now();
  let raf = 0;

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, PIXEL_RATIO_CAP[config.quality] || 1.5);
    canvas.width = Math.max(1, Math.round(container.clientWidth * dpr));
    canvas.height = Math.max(1, Math.round(container.clientHeight * dpr));
  }
  const observer = new ResizeObserver(resize);
  observer.observe(container);
  resize();

  function loudness() {
    if (!analyser) return mouth;
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const s of samples) sum += s * s;
    return Math.min(1, Math.sqrt(sum / samples.length) * 5);
  }

  function presence(now) {
    if (!fade) return 1;
    const k = Math.min(1, (now - fade.at) / fade.ms);
    return fade.from + (fade.to - fade.from) * k;
  }

  function fadeTo(to, ms) {
    const now = performance.now();
    fade = { from: presence(now), to, at: now, ms };
    return sleep(ms);
  }

  function glow(radius, color, alpha) {
    const gradient = g.createRadialGradient(0, 0, 0, 0, 0, radius);
    gradient.addColorStop(0, rgba(color, alpha));
    gradient.addColorStop(0.45, rgba(color, alpha * 0.35));
    gradient.addColorStop(1, rgba(color, 0));
    g.fillStyle = gradient;
    g.beginPath();
    g.arc(0, 0, radius, 0, Math.PI * 2);
    g.fill();
  }

  function drawPortrait(t, tint, expressive) {
    const { width: w, height: h } = canvas;
    const fit = Math.min((w * 0.96) / portrait.naturalWidth, (h * PORTRAIT_HEIGHT) / portrait.naturalHeight);
    const dw = portrait.naturalWidth * fit;
    const dh = portrait.naturalHeight * fit;
    const lift = Math.sin(t * 0.9) * dh * 0.004;
    glow(dh * 0.55, tint, 0.1 * expressive);
    const alpha = g.globalAlpha;
    g.globalAlpha = alpha * Math.min(1, 0.88 + voice * 0.25);
    g.drawImage(portrait, -dw / 2, -dh / 2 + lift, dw, dh);
    g.globalAlpha = alpha;
  }

  function draw(now) {
    raf = requestAnimationFrame(draw);
    frames++;
    if (now - fpsSince >= 1000) {
      fps = Math.round((frames * 1000) / (now - fpsSince));
      frames = 0;
      fpsSince = now;
    }
    const t = now / 1000;
    const { width: w, height: h } = canvas;
    const effects = config.effects || {};
    const cal = config.calibration || {};
    const tint = TINTS[config.tint] || TINTS.natural;
    voice += (loudness() - voice) * 0.35;

    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalCompositeOperation = 'source-over';
    g.globalAlpha = 1;
    g.fillStyle = '#000';
    g.fillRect(0, 0, w, h);

    const scale = cal.scale || 1;
    g.translate(w / 2 + (cal.offset?.[0] || 0) * w, h / 2 + (cal.offset?.[1] || 0) * h);
    g.rotate(((cal.rotate || 0) * Math.PI) / 180);
    g.scale(cal.mirror_x ? -scale : scale, cal.mirror_y ? -scale : scale);

    const expressive = now < expression.until ? (EXPRESSION_GLOW[expression.name] || 1) : 1;
    const flicker = 1 - (effects.flicker || 0) * 0.12 * Math.max(0, Math.sin(t * 37) * Math.sin(t * 11));
    g.globalAlpha = Math.min(1, (config.brightness ?? 1) * flicker * (0.85 + 0.15 * expressive)) * presence(now);
    g.globalCompositeOperation = 'lighter';

    const base = Math.min(w, h) * 0.13;
    const radius = base * (1 + Math.sin(t * 1.3) * 0.04 + voice * 0.4 + (state === 'listening' ? mic * 0.25 : 0));
    if (portrait) {
      drawPortrait(t, tint, expressive);
    } else {
      glow(radius * 3.4, tint, 0.2 * expressive);
      glow(radius * 1.25, tint, 0.75);
      glow(radius * 0.55, [255, 255, 255], 0.55 + voice * 0.4);
    }

    if (state === 'thinking') {
      for (let i = 0; i < 3; i++) {
        const angle = t * 2.4 + (i * Math.PI * 2) / 3;
        g.fillStyle = rgba(tint, 0.9);
        g.beginPath();
        g.arc(Math.cos(angle) * radius * 1.7, Math.sin(angle) * radius * 1.7, base * 0.07, 0, Math.PI * 2);
        g.fill();
      }
    }
    if (state === 'listening') {
      g.strokeStyle = rgba(tint, 0.25 + mic * 0.6);
      g.lineWidth = base * 0.03;
      g.beginPath();
      g.arc(0, 0, radius * (1.55 + mic * 0.3), 0, Math.PI * 2);
      g.stroke();
    }
    if (pulse) {
      const age = (now - pulse.at) / 900;
      if (age >= 1) {
        pulse = null;
      } else {
        g.strokeStyle = rgba(pulse.color || tint, 0.8 * (1 - age));
        g.lineWidth = base * 0.05 * (1 - age);
        g.beginPath();
        g.arc(0, 0, radius * (1.2 + age * 2.2), 0, Math.PI * 2);
        g.stroke();
      }
    }

    g.globalCompositeOperation = 'source-over';
    if (caption && effects.captions !== false) {
      g.font = `500 ${Math.round(base * 0.24)}px system-ui, sans-serif`;
      g.textAlign = 'center';
      g.fillStyle = rgba(tint, 0.95);
      g.shadowColor = rgba(tint, 0.8);
      g.shadowBlur = base * 0.12;
      g.fillText(caption, 0, base * 2.9, w * 0.9 / scale);
      g.shadowBlur = 0;
    }
    if (calibrating) {
      g.strokeStyle = rgba(tint, 0.35);
      g.lineWidth = 1;
      for (let i = -5; i <= 5; i++) {
        g.beginPath();
        g.moveTo((i * w) / 10, -h / 2);
        g.lineTo((i * w) / 10, h / 2);
        g.moveTo(-w / 2, (i * h) / 10);
        g.lineTo(w / 2, (i * h) / 10);
        g.stroke();
      }
    }

    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalAlpha = 1;
    if (effects.scanlines) {
      g.fillStyle = `rgba(0,0,0,${0.35 * effects.scanlines})`;
      for (let y = Math.floor((t * 40) % 4); y < h; y += 4) g.fillRect(0, y, w, 1);
    }
  }
  raf = requestAnimationFrame(draw);

  return {
    setState(next) { state = next; },
    setAnalyser(node) {
      analyser = node || null;
      samples = node ? new Float32Array(node.fftSize) : null;
    },
    setMouth(value) { mouth = value; },
    setMicLevel(value) { mic = value; },
    setExpression(name, intensity = 1, ms = 2500) {
      expression = { name, intensity, until: performance.now() + ms };
    },
    pulse(kind) { pulse = { color: PULSE_COLORS[kind] || null, at: performance.now() }; },
    setCaption(text) { caption = text || null; },
    setDisplayConfig(partial) {
      config = mergeDeep(config, partial);
      resize();
    },
    getDisplayConfig() { return structuredClone(config); },
    setCalibrating(on) { calibrating = Boolean(on); },
    async loadAvatar(which) {
      if (isVrm(which)) {
        throw new Error('El renderizador básico no puede mostrar avatares .vrm');
      }
      const token = ++portraitToken;
      if (isPortrait(which)) {
        const image = await loadImage(which);
        if (token !== portraitToken) return;
        portrait = image;
      } else if (which instanceof File) {
        throw new Error('Suelta una imagen o un archivo .vrm para cambiar el avatar');
      } else {
        portrait = null;
      }
      avatar = nameOf(which);
    },
    async swapAvatar(which, { tint, fallback } = {}) {
      const token = ++portraitToken;
      pulse = { color: PULSE_COLORS.glitch, at: performance.now() };
      const [image] = await Promise.all([
        isPortrait(which) ? loadImage(which).catch(() => null) : null,
        fadeTo(0, SWAP_OUT_MS),
      ]);
      if (token !== portraitToken) return false;
      if (tint in TINTS) config = mergeDeep(config, { tint });
      portrait = image;
      if (image) avatar = nameOf(which);
      else if (isVrm(which) || isPortrait(which)) avatar = proceduralIn(fallback) || 'procedural';
      else avatar = String(which);
      await sleep(SWAP_BLACK_MS);
      pulse = { color: null, at: performance.now() };
      await fadeTo(1, SWAP_IN_MS);
      fade = null;
      return token === portraitToken;
    },
    get info() {
      return { avatar: portrait ? `retrato plano (${avatar})` : `orbe (${avatar})`, fps, quality: config.quality || 'medium' };
    },
    dispose() {
      cancelAnimationFrame(raf);
      observer.disconnect();
      canvas.remove();
    },
  };
}
