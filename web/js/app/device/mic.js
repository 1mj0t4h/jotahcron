const AUTO_GAIN_KEY = 'jotahcron.autoGain';

function rememberedAutoGain() {
  try {
    return localStorage.getItem(AUTO_GAIN_KEY) !== 'off';
  } catch {
    return true;
  }
}

const constraints = (autoGainControl) => ({
  audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl },
});

export async function openMicrophone(ctx) {
  let stream = await navigator.mediaDevices.getUserMedia(constraints(rememberedAutoGain()));
  let node;
  let source;
  try {
    await ctx.audioWorklet.addModule(new URL('./vad-worklet.js', import.meta.url));
    node = new AudioWorkletNode(ctx, 'jotahcron-vad', {
      numberOfInputs: 1,
      numberOfOutputs: 0,
      channelCount: 1,
      channelCountMode: 'explicit',
    });
    source = ctx.createMediaStreamSource(stream);
    source.connect(node);
  } catch (error) {
    stream.getTracks().forEach((track) => track.stop());
    throw error;
  }
  const post = (msg) => node.port.postMessage(msg);
  let gainChain = Promise.resolve();
  let mutedNow = false;

  async function reopen(autoGainControl) {
    source.disconnect();
    stream.getTracks().forEach((t) => t.stop());
    const next = await navigator.mediaDevices.getUserMedia(constraints(autoGainControl));
    next.getAudioTracks().forEach((t) => { t.enabled = !mutedNow; });
    stream = next;
    source = ctx.createMediaStreamSource(next);
    source.connect(node);
  }

  async function applyAutoGain(on) {
    let track = stream.getAudioTracks()[0];
    const before = track?.getSettings().autoGainControl;
    if (!track || before === undefined) return undefined;
    if (before !== on) await track.applyConstraints(constraints(on).audio).catch(() => {});
    if (track.getSettings().autoGainControl !== on) {
      try {
        await reopen(on);
      } catch {
        await reopen(before).catch(() => {});
      }
      track = stream.getAudioTracks()[0];
      if (!track) return undefined;
    }
    const now = track.getSettings().autoGainControl;
    try {
      localStorage.setItem(AUTO_GAIN_KEY, now === false ? 'off' : 'on');
    } catch {
    }
    return now;
  }

  return {
    listen({ onLevel, onSpeechStart, onSpeechEnd, onSpeechAbort, onSpeechPause, onSpeechResume }) {
      node.port.onmessage = ({ data }) => {
        if (data.type === 'level') onLevel(data);
        else if (data.type === 'speech-start') onSpeechStart(data.reason);
        else if (data.type === 'speech-end') onSpeechEnd(data.pcm, data.reason, data.draft || 0);
        else if (data.type === 'speech-abort') onSpeechAbort(data.reason, data.draft || 0);
        else if (data.type === 'speech-pause') onSpeechPause?.(data.pcm, data.draft);
        else if (data.type === 'speech-resume') onSpeechResume?.(data.draft);
      };
    },
    configure(audio) {
      post({
        type: 'config',
        threshold: audio.vad_threshold,
        silenceMs: audio.vad_silence_ms,
        minSpeechMs: audio.vad_min_speech_ms,
        maxUtteranceS: audio.max_utterance_s,
        nearFactor: audio.reply_threshold_factor,
        nearMaxMs: audio.reply_max_ms,
        earlyPauseMs: audio.early_pause_ms ?? 0,
        adviceWaitMs: audio.incomplete_silence_ms,
      });
    },
    endpoint(draft, silenceMs) { post({ type: 'endpoint', draft, silenceMs }); },
    setMode(mode) { post({ type: 'mode', mode }); },
    ptt(down) { post({ type: 'ptt', down }); },
    setMuted(muted) {
      mutedNow = muted;
      post({ type: 'mute', muted });
      stream.getAudioTracks().forEach((track) => { track.enabled = !muted; });
    },
    setAutoGain(on) {
      gainChain = gainChain.then(() => applyAutoGain(Boolean(on))).catch(() => undefined);
      return gainChain;
    },
    get autoGain() { return stream.getAudioTracks()[0]?.getSettings().autoGainControl; },
  };
}
