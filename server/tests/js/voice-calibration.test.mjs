import test from 'node:test';
import assert from 'node:assert/strict';
import { createVoiceCalibration } from '../../../web/js/app/device/voice-calibration.js';

function element() {
  const listeners = {};
  return {
    hidden: true, textContent: '', dataset: {}, style: {},
    addEventListener(type, fn) { listeners[type] = fn; },
    querySelector() { return element(); },
    fire(type) { listeners[type]?.({ stopPropagation() {} }); },
  };
}

function page({ kind = 'pc', muted = false } = {}) {
  const els = {};
  const $ = (id) => (els[id] ??= element());
  const sent = [];
  const toasts = [];
  const endpoints = [];
  let configured = 0;
  const socket = {
    send(msg) { sent.push(msg); return true; },
    sendWithBinary(header, buffer) { sent.push({ ...header, bytes: buffer.byteLength }); return true; },
  };
  const cal = createVoiceCalibration({
    $, kind, socket, toast: (text) => toasts.push(text),
    getMic: () => ({ endpoint: (n, ms) => endpoints.push([n, ms]) }),
    micProblem: () => (muted ? 'El micrófono está apagado: préndelo con M.' : ''),
    onStart() {}, onConfigChange() { configured += 1; },
  });
  return { cal, els, sent, toasts, endpoints, get configured() { return configured; } };
}

const AUDIO = { vad_threshold: 0.08, reply_threshold_factor: 2.5, vad_silence_ms: 650, early_pause_ms: 280,
  auto_gain: 'auto' };
const VIEW = {
  only_my_voice: true,
  devices: {
    pc: { in_use: true, threshold: 0.012, near_threshold: 0.03, near_factor: 2.5, voiceprint: true },
    phone: { in_use: true, threshold: 0.004, near_threshold: 0.009, near_factor: 2.25, voiceprint: false },
  },
};

test('each kind of device listens with its own calibrated thresholds', () => {
  const pc = page({ kind: 'pc' });
  const phone = page({ kind: 'phone' });
  pc.cal.setVoice(VIEW);
  phone.cal.setVoice(VIEW);
  assert.equal(pc.cal.effectiveAudio(AUDIO).vad_threshold, 0.012);
  assert.equal(pc.cal.effectiveAudio(AUDIO).reply_threshold_factor, 2.5);
  assert.equal(phone.cal.effectiveAudio(AUDIO).vad_threshold, 0.004);
  assert.equal(phone.cal.effectiveAudio(AUDIO).reply_threshold_factor, 2.25);
  assert.equal(pc.cal.autoGain(AUDIO), false);
});

test('the manual slider wins once the server puts the calibration out of use', () => {
  const pc = page();
  pc.cal.setVoice(VIEW);
  const before = pc.configured;
  pc.cal.setVoice({ ...VIEW, devices: { ...VIEW.devices, pc: { ...VIEW.devices.pc, in_use: false } } });
  assert.ok(pc.configured > before, 'the microphone is configured again at once');
  assert.equal(pc.cal.effectiveAudio(AUDIO).vad_threshold, 0.08);
  assert.equal(pc.cal.autoGain(AUDIO), true);
  assert.equal(pc.cal.autoGain({ ...AUDIO, auto_gain: false }), false);
});

test('without a calibration the settings are used as they are', () => {
  const pc = page();
  pc.cal.setVoice({ only_my_voice: false, devices: { pc: null, phone: null } });
  assert.deepEqual(pc.cal.effectiveAudio(AUDIO), AUDIO);
});

test('a calibration on this device reads the phrases and sends each one', async () => {
  const pc = page();
  pc.cal.handleMessage({ type: 'voice_calibration', state: 'started', id: 'c1', device: 'pc',
    phrases: ['Uno dos tres.', 'Cuatro cinco seis.', 'Siete ocho nueve.'] });
  assert.ok(pc.cal.active);
  assert.equal(pc.els['voice-cal'].hidden, false);
  const capture = pc.cal.effectiveAudio(AUDIO);
  assert.equal(capture.vad_threshold, 0.003);
  assert.equal(capture.early_pause_ms, 0);
  assert.equal(pc.cal.autoGain(AUDIO), false);
  for (let i = 0; i < 40; i++) pc.cal.onLevel({ level: 0.1, thresholdLevel: 0.2 });
  await new Promise((resolve) => setTimeout(resolve, 2700));
  const noise = pc.sent.find((m) => m.action === 'noise');
  assert.ok(noise && noise.noise_rms > 0 && noise.id === 'c1');
  assert.match(pc.els['voice-cal-phrase'].textContent, /Uno dos tres/);
  assert.equal(pc.cal.mic.speechStart('vad'), true);
  assert.equal(pc.cal.mic.speechPause(3, 650), true);
  assert.deepEqual(pc.endpoints, [[3, 650]]);
  assert.equal(pc.cal.mic.speechEnd(new Int16Array(16000), 'vad'), true);
  const sample = pc.sent.find((m) => m.type === 'voice_sample');
  assert.deepEqual(sample, { type: 'voice_sample', id: 'c1', index: 0, sample_rate: 16000, samples: 16000,
    bytes: 32000 });
  pc.cal.handleMessage({ type: 'voice_sample_result', id: 'c1', index: 0, ok: false, reason: 'short',
    message: 'Muy corta: lee la frase completa.' });
  assert.match(pc.els['voice-cal-note'].textContent, /Muy corta/);
  assert.match(pc.els['voice-cal-phrase'].textContent, /Uno dos tres/);
  pc.cal.handleMessage({ type: 'voice_sample_result', id: 'c1', index: 0, ok: true, next: 1 });
  await new Promise((resolve) => setTimeout(resolve, 800));
  assert.match(pc.els['voice-cal-phrase'].textContent, /Cuatro cinco seis/);
  pc.cal.handleMessage({ type: 'voice_calibration', state: 'repeat', id: 'c1', device: 'pc', indices: [2],
    message: 'Esta frase no sonó como las demás' });
  assert.match(pc.els['voice-cal-phrase'].textContent, /Siete ocho nueve/);
  pc.cal.handleMessage({ type: 'voice_calibration', state: 'done', id: 'c1', device: 'pc', text: 'Listo. Ya te oigo.' });
  assert.match(pc.els['voice-cal-note'].textContent, /Listo/);
  assert.equal(pc.cal.intercept('x'), true);
  assert.equal(pc.cal.active, false);
  assert.equal(pc.els['voice-cal'].hidden, true);
});

test('Esc cancels on the server too, and the other device only hears about it', () => {
  const pc = page();
  pc.cal.handleMessage({ type: 'voice_calibration', state: 'started', id: 'c2', device: 'pc', phrases: ['Hola.'] });
  assert.equal(pc.cal.intercept('escape'), true);
  assert.deepEqual(pc.sent.at(-1), { type: 'voice_calibration', action: 'cancel', id: 'c2' });
  assert.equal(pc.cal.active, false);
  pc.cal.handleMessage({ type: 'voice_calibration', state: 'started', id: 'c3', device: 'phone', phrases: ['Hola.'] });
  assert.equal(pc.cal.active, false);
  assert.match(pc.toasts.at(-1), /teléfono/);
  assert.equal(pc.cal.mic.speechEnd(new Int16Array(10), 'vad'), false);
});

test('on the phone the sheet has a button to cancel, and a muted microphone is named', () => {
  const phone = page({ kind: 'phone', muted: true });
  phone.cal.handleMessage({ type: 'voice_calibration', state: 'started', id: 'c4', device: 'phone', phrases: ['Hola.'] });
  assert.match(phone.els['voice-cal-note'].textContent, /apagado/);
  phone.els['voice-cal-cancel'].fire('click');
  assert.deepEqual(phone.sent.at(-1), { type: 'voice_calibration', action: 'cancel', id: 'c4' });
  assert.equal(phone.cal.active, false);
});
