export const VISEMES = ['aa', 'ih', 'ou', 'ee', 'oh'];

const MANUAL_HOLD_S = 0.5;
const ATTACK_S = 0.035;
const RELEASE_S = 0.09;
const SHAPE_S = 0.06;

const BANDS = [[250, 900], [900, 1800], [1800, 3200], [3200, 6000]];

const follow = (current, target, seconds, dt) => current + (target - current) * (1 - Math.exp(-dt / seconds));

function shapeFromBands([low, mid, high, sib]) {
  const total = low + mid + high + sib + 1e-6;
  const l = low / total, m = mid / total, h = high / total, s = sib / total;
  const raw = {
    aa: m * 1.3 + l * 0.3,
    oh: l * (1 - h) * 0.9,
    ou: l * l * 1.4,
    ee: h * 1.2 + s * 0.3,
    ih: s * 1.1 + h * 0.4,
  };
  let sum = 0;
  for (const v of VISEMES) sum += (raw[v] = raw[v] ** 2);
  for (const v of VISEMES) raw[v] = sum > 0 ? raw[v] / sum : v === 'aa' ? 1 : 0;
  return raw;
}

const SYLLABLES = [
  { aa: 1 }, { ee: 0.7, ih: 0.3 }, { oh: 1 }, { aa: 0.6, oh: 0.4 }, { ih: 1 }, { ou: 1 }, { aa: 0.8, ee: 0.2 }, { ee: 1 },
];

function syllableShape(time) {
  const shape = SYLLABLES[Math.floor(time * 7.3) % SYLLABLES.length];
  return Object.fromEntries(VISEMES.map((v) => [v, shape[v] || 0]));
}

export class LipSync {
  constructor() {
    this.analyser = null;
    this.timeData = null;
    this.freqData = null;
    this.manual = 0;
    this.manualAt = -Infinity;
    this.clock = 0;
    this.open = 0;
    this.shape = Object.fromEntries(VISEMES.map((v) => [v, v === 'aa' ? 1 : 0]));
    this.out = { open: 0, visemes: Object.fromEntries(VISEMES.map((v) => [v, 0])) };
  }

  setAnalyser(node) {
    this.analyser = node || null;
    if (!node) return;
    this.timeData = new Float32Array(node.fftSize);
    this.freqData = new Uint8Array(node.frequencyBinCount);
  }

  setManual(level) {
    this.manual = Math.max(0, Math.min(1, Number(level) || 0));
    this.manualAt = this.clock;
  }

  #fromAnalyser() {
    const a = this.analyser;
    a.getFloatTimeDomainData(this.timeData);
    let sum = 0;
    for (let i = 0; i < this.timeData.length; i++) sum += this.timeData[i] * this.timeData[i];
    const rms = Math.sqrt(sum / this.timeData.length);
    const level = Math.max(0, Math.min(1, (20 * Math.log10(rms + 1e-9) + 50) / 36));
    a.getByteFrequencyData(this.freqData);
    const binHz = a.context.sampleRate / a.fftSize;
    const bands = BANDS.map(([lo, hi]) => {
      const from = Math.max(1, Math.floor(lo / binHz));
      const to = Math.min(this.freqData.length - 1, Math.ceil(hi / binHz));
      let energy = 0;
      for (let i = from; i <= to; i++) energy += (this.freqData[i] / 255) ** 2;
      return energy / Math.max(1, to - from + 1);
    });
    return { level, shape: shapeFromBands(bands) };
  }

  #synthetic() {
    const t = this.clock;
    const syllable = Math.max(0, Math.sin(t * Math.PI * 4.5)) ** 0.7;
    const phrase = Math.sin(t * 0.9) > -0.6 ? 1 : 0;
    return { level: syllable * phrase * (0.55 + 0.35 * Math.sin(t * 2.3)), shape: syllableShape(t) };
  }

  update(dt, speaking) {
    this.clock += dt;
    let input;
    if (this.clock - this.manualAt < MANUAL_HOLD_S) input = { level: this.manual, shape: syllableShape(this.clock) };
    else if (this.analyser) input = this.#fromAnalyser();
    else if (speaking) input = this.#synthetic();
    else input = { level: 0, shape: this.shape };

    this.open = follow(this.open, input.level, input.level > this.open ? ATTACK_S : RELEASE_S, dt);
    const out = this.out;
    out.open = this.open;
    for (const v of VISEMES) {
      this.shape[v] = follow(this.shape[v], input.shape[v], SHAPE_S, dt);
      out.visemes[v] = this.open * (v === 'aa' ? 0.3 + 0.7 * this.shape[v] : 0.85 * this.shape[v]);
    }
    return out;
  }
}
