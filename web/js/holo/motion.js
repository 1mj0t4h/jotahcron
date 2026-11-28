export const EMOTIONS = ['happy', 'sad', 'angry', 'surprised', 'relaxed'];

const STATE_TARGETS = {
  idle: { lean: 0, energy: 0.3, tilt: 0, blinkMin: 2.2, blinkMax: 5.5, breathRate: 0.22 },
  listening: { lean: 0.07, energy: 0.45, tilt: 0.06, blinkMin: 2.5, blinkMax: 6.0, breathRate: 0.24 },
  thinking: { lean: -0.01, energy: 0.3, tilt: 0, blinkMin: 4.0, blinkMax: 8.0, breathRate: 0.2 },
  speaking: { lean: 0.02, energy: 0.85, tilt: 0.02, blinkMin: 1.8, blinkMax: 4.5, breathRate: 0.3 },
};

const BASE_MOOD = { idle: 0.12, listening: 0.08, thinking: 0, speaking: 0.15 };

const smooth = (current, target, rate, dt) => current + (target - current) * (1 - Math.exp(-rate * dt));
const rand = (lo, hi) => lo + Math.random() * (hi - lo);
const wave = (t, seed) => (Math.sin(t * 0.73 + seed) + Math.sin(t * 1.37 + seed * 2.1) * 0.6 + Math.sin(t * 2.91 + seed * 3.7) * 0.25) / 1.85;

export class Motion {
  constructor() {
    this.state = 'idle';
    this.time = 0;
    this.breathPhase = 0;
    this.lean = 0;
    this.energy = 0.3;
    this.tilt = 0;
    this.gaze = { yaw: 0, pitch: 0 };
    this.gazeTarget = { yaw: 0, pitch: 0 };
    this.gazeBias = 0;
    this.nextSaccade = 1;
    this.head = { pitch: 0, yaw: 0, roll: 0 };
    this.nod = 0;
    this.blinkTimer = rand(1, 3);
    this.blinkClock = -1;
    this.blinkSlow = 1;
    this.emotion = Object.fromEntries(EMOTIONS.map((e) => [e, 0]));
    this.emotionTarget = { name: 'neutral', intensity: 0, until: 0 };
    this.pose = {
      state: this.state, breath: 0, lean: 0, sway: 0, energy: 0,
      head: this.head, gaze: this.gaze, blink: 0, emotion: { ...this.emotion },
    };
  }

  setState(state) {
    if (!(state in STATE_TARGETS) || state === this.state) return;
    this.state = state;
    this.nextSaccade = 0;
  }

  setExpression(name, intensity = 1, holdMs = 2500) {
    const valid = name === 'neutral' || EMOTIONS.includes(name);
    if (!valid) return false;
    this.emotionTarget = {
      name,
      intensity: Math.max(0, Math.min(1, intensity)),
      until: holdMs > 0 ? this.time + holdMs / 1000 : Infinity,
    };
    return true;
  }

  #updateGaze(dt) {
    this.nextSaccade -= dt;
    if (this.nextSaccade <= 0) {
      const speaking = this.state === 'speaking';
      this.gazeTarget = speaking ? { yaw: rand(-4, 4), pitch: rand(-2.5, 2.5) } : { yaw: 0, pitch: 0 };
      this.nextSaccade = speaking ? rand(0.5, 1.6) : 1;
    }
    this.gaze.yaw = smooth(this.gaze.yaw, this.gazeTarget.yaw + this.gazeBias, 22, dt);
    this.gaze.pitch = smooth(this.gaze.pitch, this.gazeTarget.pitch, 22, dt);
  }

  #updateBlink(dt, targets) {
    if (this.blinkClock < 0) {
      this.blinkTimer -= dt;
      if (this.blinkTimer <= 0) {
        this.blinkClock = 0;
        this.blinkSlow = this.state === 'thinking' ? 1.6 : 1;
        this.blinkTimer = Math.random() < 0.15 ? 0.25 : rand(targets.blinkMin, targets.blinkMax);
      }
      return 0;
    }
    this.blinkClock += dt / this.blinkSlow;
    const t = this.blinkClock;
    if (t < 0.07) return t / 0.07;
    if (t < 0.11) return 1;
    if (t < 0.26) return 1 - (t - 0.11) / 0.15;
    this.blinkClock = -1;
    return 0;
  }

  #updateEmotion(dt) {
    const target = this.emotionTarget;
    if (target.name !== 'neutral' && this.time > target.until) this.emotionTarget = { name: 'neutral', intensity: 0, until: 0 };
    const mood = BASE_MOOD[this.state];
    for (const e of EMOTIONS) {
      let goal = this.emotionTarget.name === e ? this.emotionTarget.intensity : 0;
      if (e === 'relaxed' && this.emotionTarget.name === 'neutral') goal = mood;
      this.emotion[e] = smooth(this.emotion[e], goal, goal > this.emotion[e] ? 6 : 2.5, dt);
    }
  }

  update(dt, mouth) {
    this.time += dt;
    const t = this.time;
    const targets = STATE_TARGETS[this.state];
    this.lean = smooth(this.lean, targets.lean, 2.5, dt);
    this.energy = smooth(this.energy, targets.energy, 2, dt);
    this.tilt = smooth(this.tilt, targets.tilt, 2, dt);
    this.breathPhase += dt * targets.breathRate * Math.PI * 2;

    this.#updateGaze(dt);
    const blink = this.#updateBlink(dt, targets);
    this.#updateEmotion(dt);

    this.nod = smooth(this.nod, this.state === 'speaking' ? mouth * 0.07 : 0, 7, dt);
    const e = this.energy;
    this.head.yaw = smooth(this.head.yaw, (this.gaze.yaw * 0.3 * Math.PI) / 180 + wave(t * 0.6, 1.3) * 0.05 * e, 3, dt);
    this.head.pitch = smooth(this.head.pitch,
      (-this.gaze.pitch * 0.35 * Math.PI) / 180 + this.nod + wave(t * 0.5, 4.1) * 0.03 * e, 3, dt);
    this.head.roll = smooth(this.head.roll, this.tilt + wave(t * 0.4, 7.7) * 0.025 * e, 2.5, dt);

    const p = this.pose;
    p.state = this.state;
    p.breath = Math.sin(this.breathPhase);
    p.lean = this.lean;
    p.sway = wave(t * 0.35, 2.2);
    p.energy = e;
    p.blink = blink;
    Object.assign(p.emotion, this.emotion);
    return p;
  }
}
