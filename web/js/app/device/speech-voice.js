const FEMALE = /female|mujer|helena|laura|sabina|elvira|dalia|paulina|m[oó]nica|luc[ií]a|conchita|pen[eé]lope|lupe|paloma|elena|marisol|carmen|isabel|ximena|google espa/i;
const MALE = /\bmale\b|hombre|pablo|ra[uú]l|jorge|[aá]lvaro|diego|enrique|carlos|juan\b|miguel|antonio|gerardo|lorenzo|tom[aá]s|andr[eé]s|federico|gonzalo|emilio|manuel\b|jos[eé]\b/i;
const MALE_FALLBACK_PITCH = 0.75;

export function createVoice({ onStart, onMouth, onEnd }) {
  const synth = window.speechSynthesis;
  const best = { f: null, m: null };
  let finishCurrent = null;

  function pickVoices() {
    const spanish = synth.getVoices().filter((v) => /^es([-_]|$)/i.test(v.lang));
    for (const [gender, own, other] of [['f', FEMALE, MALE], ['m', MALE, FEMALE]]) {
      const score = (v) => (own.test(v.name) ? 4 : 0) - (other.test(v.name) ? 4 : 0) + (v.localService ? 1 : 0);
      best[gender] = [...spanish].sort((a, b) => score(b) - score(a))[0] || null;
    }
  }

  if (synth) {
    pickVoices();
    synth.addEventListener('voiceschanged', pickVoices);
  }

  function speak(text, gender = 'f') {
    if (!synth || !text) return Promise.resolve();
    const male = gender === 'm';
    const voice = male ? best.m : best.f;
    return new Promise((resolve) => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = voice?.lang || 'es-ES';
      if (voice) utterance.voice = voice;
      if (male && !MALE.test(voice?.name || '')) utterance.pitch = MALE_FALLBACK_PITCH;
      let frame = 0;
      let accent = 0;
      const startedAt = performance.now();
      const animate = () => {
        const t = (performance.now() - startedAt) / 1000;
        const syllable = Math.abs(Math.sin(t * Math.PI * 4.2 + Math.sin(t * 1.7) * 1.3));
        accent *= 0.9;
        onMouth(Math.min(1, 0.08 + 0.62 * syllable + 0.3 * accent));
        frame = requestAnimationFrame(animate);
      };
      const finish = () => {
        if (finishCurrent !== finish) return;
        finishCurrent = null;
        cancelAnimationFrame(frame);
        clearTimeout(watchdog);
        onEnd();
        resolve();
      };
      const watchdog = setTimeout(finish, 3000 + text.length * 120);
      utterance.onstart = () => { onStart(); animate(); };
      utterance.onboundary = () => { accent = 1; };
      utterance.onend = finish;
      utterance.onerror = finish;
      finishCurrent = finish;
      synth.speak(utterance);
    });
  }

  function cancel() {
    if (!synth) return;
    const finish = finishCurrent;
    synth.cancel();
    finish?.();
  }

  return { speak, cancel };
}
