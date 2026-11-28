from __future__ import annotations

import time
from typing import Iterable

from ..interfaces import TTSAudio
from . import catalog

DEFAULT_VOICE = "es-MX-DaliaNeural"
DEFAULT_BY_GENDER = {"f": "es-MX-DaliaNeural", "m": "es-MX-JorgeNeural"}
MP3_BITRATE = 48000
MP3_RATE = 24000
VOICES = [
    ("es-MX-DaliaNeural", "Dalia (México, en línea)", "es-MX", "f"),
    ("es-VE-PaolaNeural", "Paola (Venezuela, en línea)", "es-VE", "f"),
    ("es-AR-ElenaNeural", "Elena (Argentina, en línea)", "es-AR", "f"),
    ("es-CO-SalomeNeural", "Salomé (Colombia, en línea)", "es-CO", "f"),
    ("es-US-PalomaNeural", "Paloma (EE. UU., en línea)", "es-US", "f"),
    ("es-ES-ElviraNeural", "Elvira (España, en línea)", "es-ES", "f"),
    ("es-MX-JorgeNeural", "Jorge (México, en línea)", "es-MX", "m"),
    ("es-AR-TomasNeural", "Tomás (Argentina, en línea)", "es-AR", "m"),
    ("es-CO-GonzaloNeural", "Gonzalo (Colombia, en línea)", "es-CO", "m"),
    ("es-US-AlonsoNeural", "Alonso (EE. UU., en línea)", "es-US", "m"),
    ("es-ES-AlvaroNeural", "Álvaro (España, en línea)", "es-ES", "m"),
]
_GENDER = {vid: gender for vid, _, _, gender in VOICES}


class EdgeTTS:
    def __init__(self, voice: str, speed: float):
        import edge_tts

        self._communicate = edge_tts.Communicate
        self._voice = voice
        self._speed = speed
        self.name = f"edge:{voice}"

    def resolve(self, wanted: str | None) -> str:
        text = str(wanted or "").strip()
        if text.endswith("Neural"):
            return text
        gender = catalog.gender_of(text)
        if gender is None:
            local = catalog.find_voice(text)
            gender = local.gender if local is not None else None
        if gender is None or _GENDER.get(self._voice, "f") == gender:
            return self._voice
        return DEFAULT_BY_GENDER[gender]

    def synthesize(self, text: str, voice: str | None = None, speed: float | None = None) -> TTSAudio:
        started = time.monotonic()
        rate = f"{round((self._speed * (speed or 1.0) - 1.0) * 100):+d}%"
        audio = bytearray()
        for chunk in self._communicate(text, self.resolve(voice), rate=rate).stream_sync():
            if chunk["type"] == "audio":
                audio += chunk["data"]
        if not audio:
            raise RuntimeError("edge-tts no devolvió audio")
        return TTSAudio(data=bytes(audio), mime="audio/mpeg", sample_rate=MP3_RATE,
                        duration_s=len(audio) * 8 / MP3_BITRATE, elapsed_s=time.monotonic() - started)

    def preload(self, voices: Iterable[str | None]) -> list[str]:
        return [self.resolve(v) for v in voices]

    def voices(self) -> list[dict]:
        return [{"id": vid, "label": label, "language": lang, "gender": gender, "engine": "edge",
                 "installed": True, "online": True, "active": vid == self._voice}
                for vid, label, lang, gender in VOICES]


def load_edge_tts(voice: str, speed: float) -> EdgeTTS:
    tts = EdgeTTS(voice if voice.endswith("Neural") else DEFAULT_VOICE, speed)
    tts.synthesize("Hola.")
    return tts
