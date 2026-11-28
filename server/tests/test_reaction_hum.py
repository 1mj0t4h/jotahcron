import threading

import numpy as np
import pytest

from fakes import FakeLLM, FakeMemory, FakeSTT, FakeTTS, default_config
from jotahcron.hub import Hub
from jotahcron.interfaces import TTSAudio
from jotahcron.session import Session
from jotahcron.speech import catalog, hum
from jotahcron.speech.audio import decode_wav, encode_wav, pcm16_to_float
from jotahcron.speech.sherpa_tts import Model, SherpaTTS

RATE = 22050


def _harmonics(seconds: float, f0: float, weight) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    x = sum(weight(k * f0) / k * np.sin(2 * np.pi * k * f0 * t) for k in range(1, int(5000 / f0)))
    ramp = min(len(t) // 2, int(0.03 * RATE))
    envelope = np.ones(len(t))
    envelope[:ramp], envelope[-ramp:] = np.linspace(0, 1, ramp), np.linspace(1, 0, ramp)
    x = x * envelope
    return (0.5 * x / np.abs(x).max()).astype(np.float32)


def hum_signal(seconds=0.6, f0=120.0):
    return _harmonics(seconds, f0, lambda f: 1.0 / (1 + (f / 300) ** 4))


def vowel_signal(seconds=0.3, f0=120.0):
    return _harmonics(seconds, f0, lambda f: 0.3 + 3 * np.exp(-((f - 500) / 150) ** 2)
                      + 2 * np.exp(-((f - 1800) / 250) ** 2))


def spelled_signal():
    return np.concatenate([part for _ in range(3) for part in (vowel_signal(0.12), hum_signal(0.12))])


def wav(samples) -> TTSAudio:
    return TTSAudio(data=encode_wav(samples, RATE), mime="audio/wav", sample_rate=RATE,
                    duration_s=len(samples) / RATE, elapsed_s=0.0)


def samples_of(audio: TTSAudio) -> np.ndarray:
    pcm, _ = decode_wav(audio.data)
    return pcm16_to_float(pcm)


class HummingTTS:
    name = "humming-tts"

    def __init__(self, spelling=hum.PIPER_HUM, takes=None):
        self.spelling = spelling
        self.takes = list(takes or [hum_signal])
        self.calls: list[tuple[str, str | None, float | None]] = []
        self._guard = threading.Lock()

    def hum_text(self, voice):
        return self.spelling

    def synthesize(self, text, voice=None, speed=None):
        with self._guard:
            self.calls.append((text, voice, speed))
            if text == self.spelling:
                make = self.takes[min(len(self.takes) - 1, sum(c[0] == text for c in self.calls) - 1)]
                return wav(make())
            return wav(vowel_signal())

    @property
    def texts(self):
        return [c[0] for c in self.calls]


def session_with(tts, audio=None, personas=None) -> Session:
    overrides = {"audio": {"reaction_chance": 1.0, **(audio or {})}}
    if personas is not None:
        overrides["personas"] = {"list": personas}
    return Session(default_config(overrides), Hub(), FakeLLM(), FakeMemory(), stt=FakeSTT(), tts=tts)


@pytest.fixture
async def sessions():
    made = []

    def build(*args, **kw):
        made.append(session_with(*args, **kw))
        return made[-1]

    yield build
    for session in made:
        await session.stop()


@pytest.mark.parametrize("text", ["Mm", "Mmm…", "Hm", "Hmm", "Mhm", "mmmm...", "MMM!", "Hmmm…", "mmh"])
def test_every_spelling_of_a_hum_is_the_hum(text):
    assert hum.is_hum_word(text) and not hum.has_vowel(text)


@pytest.mark.parametrize("text", ["Bueno…", "Okey…", "Hum…", "Eh…", "A ver…", "Pff…", "Shh", "", "…"])
def test_words_that_are_not_a_hum(text):
    assert not hum.is_hum_word(text)


def test_the_measurements_tell_a_hum_from_letters_and_vowels():
    m = hum.measure(hum_signal(), RATE)
    assert hum.is_clean_hum(m) and m["peaks"] == 1 and m["vowels"] == 0 and m["band_db"] < -40
    assert 0.55 <= m["sound_s"] <= 0.62 and m["voiced"] > 0.8 and abs(m["f0_hz"] - 120) <= 3
    assert m["f0_jump_st"] < 1
    spelled = hum.measure(spelled_signal(), RATE)
    assert spelled["vowels"] == 3 and not hum.is_clean_hum(spelled)
    vowel = hum.measure(vowel_signal(), RATE)
    assert vowel["band_db"] > hum.CLEAN_BAND_DB and not hum.is_clean_hum(vowel)
    assert not hum.is_clean_hum(hum.measure(hum_signal(0.12), RATE))
    assert hum.best_hum([wav(spelled_signal()), wav(vowel_signal())]) is None
    takes = [wav(spelled_signal()), wav(hum_signal()), wav(hum_signal(0.5))]
    assert hum.best_hum(takes) in takes[1:]


def test_soften_is_quieter_faded_and_never_clicks():
    loud = (0.5 * np.sin(2 * np.pi * 200 * np.arange(int(0.4 * RATE)) / RATE + 1.0)).astype(np.float32)
    soft = samples_of(hum.soften(wav(loud), 0.7))
    assert abs(np.abs(soft).max() - 0.35) < 0.01
    edge = int(0.01 * RATE)
    assert np.abs(soft[:edge]).max() < 1e-3 and np.abs(soft[-edge:]).max() < 1e-3
    voice = soft[edge:-int(hum.TAIL_S * RATE)]
    assert np.abs(voice[:int(0.002 * RATE)]).max() < 0.02 and np.abs(voice[-int(0.005 * RATE):]).max() < 0.02
    assert np.abs(voice[-int(hum.FADE_OUT_S * RATE):-int(hum.FADE_OUT_S * RATE / 2)]).max() > 0.15
    capped = samples_of(hum.soften(wav(np.concatenate([np.zeros(RATE // 5, np.float32), hum_signal(1.2)])), 1.0,
                                   max_s=hum.HUM_MAX_S, trim=True))
    assert len(capped) / RATE <= hum.HUM_MAX_S + hum.HEAD_S + hum.TAIL_S + 0.001
    mp3 = TTSAudio(data=b"ID3", mime="audio/mpeg", sample_rate=24000, duration_s=0.1, elapsed_s=0.0)
    assert hum.soften(mp3, 0.5) is mp3


def test_a_hum_typed_any_way_is_the_hum_and_no_other_word_is_spelled():
    session = session_with(FakeTTS(), {"reaction_fillers": ["Hmm", "Mhm…", "Mm", "Pff…", "Shh", "Bueno…", "Mmm…"]})
    assert session._fillers() == ["Mmm…", "Bueno…"]


async def test_the_hum_is_made_from_the_voice_s_own_spelling_slower_and_softer(sessions):
    tts = HummingTTS()
    session = sessions(tts, {"reaction_fillers": ["Mmm…", "Bueno…"]})
    await session.schedule_reactions()
    assert "Mmm…" not in tts.texts and not any(not hum.has_vowel(t) for t in tts.texts)
    personas = list(session.personas)
    hums = [c for c in tts.calls if c[0] == hum.PIPER_HUM]
    assert len(hums) == len(personas)
    words = [c for c in tts.calls if c[0] == "Bueno…"]
    for p in personas:
        assert (hum.PIPER_HUM, p.voice, pytest.approx(p.speed * 0.85 * hum.HUM_SPEED)) in hums
        assert ("Bueno…", p.voice, pytest.approx(p.speed * 0.85)) in words
        filler = samples_of(session._reactions[session._reaction_key(p, "Mmm…")])
        assert hum.is_clean_hum(hum.measure(filler, RATE))
        assert 0.25 < np.abs(filler).max() < 0.42
        assert session._persona_fillers(p) == ["Mmm…", "Bueno…"]


async def test_the_cleanest_take_is_kept_and_a_voice_without_a_clean_hum_says_okey(sessions):
    tts = HummingTTS(takes=[spelled_signal, lambda: hum_signal() + 0.8 * vowel_signal(0.6),
                            lambda: hum_signal() + 0.7 * vowel_signal(0.6)])
    session = sessions(tts, {"reaction_fillers": ["Mmm…", "A ver…"]}, personas=[{"id": "jota", "name": "Jota"}])
    await session.schedule_reactions()
    p = session._persona(None)
    kept = hum.measure(samples_of(session._reactions[session._reaction_key(p, "Mmm…")]), RATE)
    assert sum(c[0] == hum.PIPER_HUM for c in tts.calls) == hum.HUM_TAKES
    assert hum.is_clean_hum(kept) and kept["band_db"] < -21.8

    letters = HummingTTS(takes=[spelled_signal])
    session = sessions(letters, {"reaction_fillers": ["Mmm…", "A ver…"]})
    await session.schedule_reactions()
    for p in session.personas:
        assert session._persona_fillers(p) == ["Okey…", "A ver…"]
        assert session._reaction_key(p, "Mmm…") not in session._reactions
        assert session._reaction_key(p, "Okey…") in session._reactions
    assert letters.texts.count("Okey…") == len(list(session.personas))


async def test_a_voice_with_no_clean_take_in_three_gets_a_few_more_until_the_first_clean_one(sessions):
    tts = HummingTTS(takes=[spelled_signal, spelled_signal, spelled_signal, spelled_signal, hum_signal,
                            lambda: hum_signal(0.5)])
    session = sessions(tts, {"reaction_fillers": ["Mmm…"]}, personas=[{"id": "marina", "name": "Marina"}])
    await session.schedule_reactions()
    p = session._persona(None)
    assert session._persona_fillers(p) == ["Mmm…"]
    assert hum.is_clean_hum(hum.measure(samples_of(session._reactions[session._reaction_key(p, "Mmm…")]), RATE))
    assert sum(c[0] == hum.PIPER_HUM for c in tts.calls) == 5

    never = HummingTTS(takes=[spelled_signal])
    session = sessions(never, {"reaction_fillers": ["Mmm…"]}, personas=[{"id": "marina", "name": "Marina"}])
    await session.schedule_reactions()
    assert session._persona_fillers(session._persona(None)) == ["Okey…"]
    assert sum(c[0] == hum.PIPER_HUM for c in never.calls) == hum.HUM_TAKES + hum.HUM_RETRIES


async def test_a_take_the_app_s_stt_hears_words_in_is_never_the_hum(sessions):
    tts = HummingTTS(takes=[hum_signal, lambda: hum_signal(0.5)])
    session = sessions(tts, {"reaction_fillers": ["Mmm…"]}, personas=[{"id": "marina", "name": "Marina"}])
    session.stt = FakeSTT("Oh no.", "")
    await session.schedule_reactions()
    kept = samples_of(session._reactions[session._reaction_key(session._persona(None), "Mmm…")])
    assert len(session.stt.calls) == 2 and sum(c[0] == hum.PIPER_HUM for c in tts.calls) == 2
    assert abs(len(kept) / RATE - (0.5 + hum.HEAD_S + hum.TAIL_S)) < 0.03


@pytest.mark.parametrize("tts", [HummingTTS(spelling=""), FakeTTS()], ids=["cannot-hum", "does-not-tell"])
async def test_a_voice_that_cannot_hum_reacts_with_a_slow_soft_okey(sessions, tts):
    session = sessions(tts, {"reaction_fillers": ["Mmm…"]})
    await session.schedule_reactions()
    assert set(tts.texts) == {"Okey…"} and "Mmm…" not in tts.texts
    for p in session.personas:
        assert session._persona_fillers(p) == ["Okey…"]
    assert len(session._reactions) == len(list(session.personas))


async def test_speed_and_gain_are_part_of_the_cache_and_remake_the_fillers(sessions):
    tts = HummingTTS()
    session = sessions(tts, {"reaction_fillers": ["Okey…"]})
    await session.schedule_reactions()
    first = dict(session._reactions)
    assert all(key[-2:] == (0.85, 0.7) for key in first)
    peak = np.abs(samples_of(next(iter(first.values())))).max()
    tts.calls.clear()
    session.cfg.patch({"audio": {"reaction_speed": 0.7, "reaction_gain": 0.35}})
    await session.schedule_reactions()
    assert len(tts.calls) == len(first) and all(c[2] == pytest.approx(0.7 * session._persona(None).speed)
                                                for c in tts.calls if c[1] == session._persona(None).voice)
    assert set(session._reactions).isdisjoint(first) and all(key[-2:] == (0.7, 0.35) for key in session._reactions)
    assert np.abs(samples_of(next(iter(session._reactions.values())))).max() == pytest.approx(peak / 2, rel=0.05)
    session.cfg.patch({"audio": {"reaction_speed": "rápido", "reaction_gain": 9}})
    assert session._reaction_style() == (0.85, 1.5)


def test_the_sherpa_voices_say_how_they_hum():
    tts = SherpaTTS(lambda v: Model(lambda text, voice, speed: np.zeros(100, np.float32), RATE),
                    catalog.find_voice("es_ES-sharvard-medium-m"))
    assert tts.hum_text(None) == hum.PIPER_HUM
    supertonic_3 = [v for v in catalog.VOICES if v.id.startswith("supertonic-3")]
    supertonic_2 = [v for v in catalog.VOICES if v.id.startswith("supertonic-2")]
    assert supertonic_3 and all(v.options.get("hum") == "" for v in supertonic_3)
    assert supertonic_2 and all("hum" not in v.options for v in supertonic_2)


CAST = [("jota", "es_ES-sharvard-medium-m", 5.5), ("bruno", "auto:m", 0.0), ("mateo", "auto:m", -6.0),
        ("marina", "auto:f", 0.0)]


@pytest.fixture(scope="module")
def real_speech():
    from jotahcron.speech.sherpa_stt import load_sherpa_stt
    from jotahcron.speech.sherpa_tts import load_sherpa_tts
    voice = catalog.find_voice("es_ES-sharvard-medium-m")
    if not (voice.installed() and catalog.PARAKEET_V3.installed() and catalog.auto_voice("f") is not None):
        pytest.skip("speech models not installed (scripts/setup_speech.py)")
    lead_in = catalog.lead_in_path()
    return load_sherpa_tts(voice, 4, 1.0), load_sherpa_stt(catalog.PARAKEET_V3, 4,
                                                           lead_in if lead_in.exists() else None)


@pytest.mark.slow
@pytest.mark.parametrize("who,voice,pitch", CAST, ids=[c[0] for c in CAST])
async def test_each_cast_voice_hums_one_low_plateau_the_stt_does_not_take_for_words(real_speech, who, voice, pitch):
    from jotahcron.speech.audio import float_to_pcm16, resample
    from jotahcron.text import STOP_WORDS, words
    tts, stt = real_speech
    persona = {"id": who, "name": who.capitalize(), "voice": voice, "pitch": pitch, "speed": 1.0}
    session = session_with(tts, personas=[persona])
    try:
        for _ in range(3):
            audio = await session._filler_audio(tts, session._persona(None), "Mmm…")
            assert audio is not None, f"{who} did not hum"
            x = samples_of(audio)
            m = hum.measure(x, audio.sample_rate)
            assert hum.is_clean_hum(m) and m["peaks"] == 1 and m["vowels"] <= 1, m
            assert 0.4 <= m["duration_s"] <= hum.HUM_MAX_S + hum.HEAD_S + hum.TAIL_S + 0.01, m
            assert m["voiced"] >= 0.8 and m["edge_in"] < 0.05 and m["edge_out"] < 0.05, m
            for gain in (0.5, 1.0, 2.0):
                heard = stt.transcribe(float_to_pcm16(resample(x * gain, audio.sample_rate, 16000)), 16000, "es").text
                assert not any(w in STOP_WORDS for w in words(heard)), heard
                assert not any(name in heard.lower() for name in ("eme", "ele", "hache")), heard
    finally:
        await session.stop()


@pytest.mark.slow
async def test_okey_is_read_as_the_word_slow_soft_and_whole(real_speech):
    from jotahcron.speech.audio import float_to_pcm16, resample
    tts, stt = real_speech
    session = session_with(tts, personas=[{"id": i, "name": i, "voice": v, "pitch": p} for i, v, p in CAST])
    try:
        for p in session.personas:
            audio = await session._filler_audio(tts, p, "Okey…")
            x = samples_of(audio)
            heard = stt.transcribe(float_to_pcm16(resample(x, audio.sample_rate, 16000)), 16000, "es").text
            assert heard.lower().startswith("ok"), (p.id, heard)
            assert np.abs(x[-int(0.01 * audio.sample_rate):]).max() < 1e-3
    finally:
        await session.stop()


async def test_a_hum_warmed_up_before_the_stt_loaded_is_checked_once_it_has(sessions):
    tts = HummingTTS(takes=[hum_signal, lambda: hum_signal(0.5)])
    session = sessions(tts, {"reaction_fillers": ["Mmm…"]}, personas=[{"id": "marina", "name": "Marina"}])
    session.stt = None
    await session.schedule_reactions()
    key = session._reaction_key(session._persona(None), "Mmm…")
    first = session._reactions[key]
    session.stt = FakeSTT("Oh no.", "")
    session.stt_ready()
    await session._reaction_warm
    assert len(session.stt.calls) >= 1 and session._reactions[key] is not first
    session.stt_ready()
    assert session._hum_unheard == set()
