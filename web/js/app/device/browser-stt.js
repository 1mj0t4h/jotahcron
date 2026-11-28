const RESTART_MS = 800;
const RESTART_AFTER_FAILURE_MS = 5000;

export function createBrowserStt({ lang, onText }) {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) return null;
  let recognition = null;
  let wanted = false;
  let failed = false;
  let restartTimer = 0;

  function start() {
    wanted = true;
    clearTimeout(restartTimer);
    if (recognition) return;
    recognition = new Recognition();
    recognition.lang = lang;
    recognition.continuous = true;
    recognition.interimResults = false;
    recognition.onresult = (event) => {
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const text = event.results[i].isFinal ? event.results[i][0].transcript.trim() : '';
        if (text) onText(text);
      }
    };
    recognition.onerror = (event) => {
      failed = event.error !== 'no-speech' && event.error !== 'aborted';
      if (failed) console.warn('Browser speech recognition error:', event.error);
    };
    recognition.onend = () => {
      recognition = null;
      if (wanted) restartTimer = setTimeout(start, failed ? RESTART_AFTER_FAILURE_MS : RESTART_MS);
      failed = false;
    };
    recognition.start();
  }

  function stop() {
    wanted = false;
    clearTimeout(restartTimer);
    recognition?.abort();
  }

  return { start, stop };
}
