from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from ..config import ROOT

_RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


def models_dir() -> Path:
    return Path(os.environ.get("JOTAHCRON_MODELS_DIR") or ROOT / "models")


@dataclass(frozen=True)
class Archive:

    url: str
    size: int
    sha256: str
    folder: str
    kind: str

    @property
    def path(self) -> Path:
        return models_dir() / self.kind / self.folder


@dataclass(frozen=True)
class SttModel:
    id: str
    label: str
    archive: Archive
    files: dict[str, str]

    def installed(self) -> bool:
        return all((self.archive.path / f).exists() for f in self.files.values())


@dataclass(frozen=True)
class Voice:
    id: str
    label: str
    language: str
    gender: str
    engine: str
    archive: Archive
    files: dict[str, str]
    speaker: int = 0
    options: dict = field(default_factory=dict)

    def installed(self) -> bool:
        return all((self.archive.path / f).exists() for f in self.files.values())

    def to_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "language": self.language, "gender": self.gender,
                "engine": self.engine, "installed": self.installed(),
                "download_mb": round(self.archive.size / 1e6)}


PARAKEET_V3 = SttModel(
    id="parakeet-v3",
    label="NVIDIA Parakeet TDT 0.6B v3 (int8, 25 idiomas europeos)",
    archive=Archive(f"{_RELEASES}/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2", 487211443,
                    "1495e91b59d7fc53ddca91f3431758ec99f8fa253fdb0e1e851be0f72b14b0f9",
                    "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8", "stt"),
    files={"encoder": "encoder.int8.onnx", "decoder": "decoder.int8.onnx", "joiner": "joiner.int8.onnx",
           "tokens": "tokens.txt"},
)

STT_MODELS: list[SttModel] = [PARAKEET_V3]


def lead_in_path() -> Path:
    return models_dir() / "stt" / "lead_in_es.wav"


def _piper(name: str, size: int, sha256: str) -> Archive:
    return Archive(f"{_RELEASES}/tts-models/vits-piper-{name}.tar.bz2", size, sha256, f"vits-piper-{name}", "tts")


def _piper_files(name: str) -> dict[str, str]:
    return {"model": f"{name}.onnx", "tokens": "tokens.txt", "data_dir": "espeak-ng-data"}


_CLAUDE = _piper("es_MX-claude-high", 67207890, "ec33fb689c248fe64810aab564cba97babf0f506672cfd404928d46e751a4721")
_ALD = _piper("es_MX-ald-medium", 67196497, "c60cf7bc853eb01a875fba0756523fecf9d9f46c763b19785d223fc981fb4fb6")
_DANIELA = _piper("es_AR-daniela-high", 115562134, "71cbf6b7f646ab74f3c51336151abef41e6c54467ac929ffdb19ed706a07dd7b")
_SHARVARD = _piper("es_ES-sharvard-medium", 80318184,
                   "b30a7a83df0518f0ee1c7039506648cade99f1f9b498fc49ed2ced2e2536bb5a")
_AMY = _piper("en_US-amy-medium", 67223746, "9a5d1fc497f85e8022b785bff5f8105203b1e33099ee6265203efc70b0cb0264")
_RYAN = _piper("en_US-ryan-medium", 67213100, "c546af78b6395b4e7c4ce1ed899438b64426a362f5d4ec5fecd090ded9ad7505")
_DII = _piper("pt_BR-dii-high", 67238016, "76bdf009bb29e69b12336de833d0d219ffa558f4281330eb141e4a0569c108a2")
_FABER = _piper("pt_BR-faber-medium", 67183065, "7add3f923ad6bc25ca8a192805fd1a64d1b3893e4611c4a9719545a825039a83")
_SUPERTONIC = Archive(f"{_RELEASES}/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2", 128774318,
                      "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427",
                      "sherpa-onnx-supertonic-3-tts-int8-2026-05-11", "tts")
_SUPERTONIC_FILES = {
    "duration_predictor": "duration_predictor.int8.onnx", "text_encoder": "text_encoder.int8.onnx",
    "vector_estimator": "vector_estimator.int8.onnx", "vocoder": "vocoder.int8.onnx", "tts_json": "tts.json",
    "unicode_indexer": "unicode_indexer.bin", "voice_style": "voice.bin",
}


def _supertonic(gender: str, n: int) -> Voice:
    label = f"Supertonic 3 {gender.upper()}{n} (español, 44 kHz, más lenta)"
    return Voice(f"supertonic-3-es-{gender}{n}", label, "es", gender, "supertonic", _SUPERTONIC, _SUPERTONIC_FILES,
                 speaker=n - 1 + (5 if gender == "m" else 0), options={"lang": "es", "num_steps": 4, "hum": ""})


_SUPERTONIC_2 = Archive(f"{_RELEASES}/tts-models/sherpa-onnx-supertonic-tts-int8-2026-03-06.tar.bz2", 84692981,
                        "8c74359f63edd5045d47747f65331f0f6dbcbc91d7e898dd756d631295fe3259",
                        "sherpa-onnx-supertonic-tts-int8-2026-03-06", "tts")
_SUPERTONIC_2_STYLES = {
    "f1": "cálida", "f2": "aguda y viva", "f3": "suave y grave", "f4": "clara", "f5": "muy grave, a veces confusa",
    "m1": "viva", "m2": "muy grave", "m3": "grave y brillante", "m4": "serena", "m5": "grave y pausada",
}


def _supertonic_2(gender: str, n: int) -> Voice:
    accent = "latina" if gender == "f" else "latino"
    label = f"Supertonic 2 {gender.upper()}{n} ({accent}, {_SUPERTONIC_2_STYLES[f'{gender}{n}']})"
    return Voice(f"supertonic-2-es-{gender}{n}", label, "es-419", gender, "supertonic", _SUPERTONIC_2,
                 _SUPERTONIC_FILES, speaker=n - 1 + (5 if gender == "m" else 0),
                 options={"lang": "es", "num_steps": 4, "short_speedup": True})


VOICES: list[Voice] = [
    Voice("es_MX-claude-high", "Claude (México)", "es-MX", "f", "vits", _CLAUDE, _piper_files("es_MX-claude-high"),
          options={"open_mark": ""}),
    Voice("es_ES-sharvard-medium-f", "Sharvard, voz de mujer (España)", "es-ES", "f", "vits", _SHARVARD,
          _piper_files("es_ES-sharvard-medium"), speaker=1),
    *[_supertonic_2("f", n) for n in (3, 1, 2, 4, 5)],
    *[_supertonic("f", n) for n in range(1, 6)],
    Voice("es_AR-daniela-high", "Daniela (Argentina, más lenta)", "es-AR", "f", "vits", _DANIELA,
          _piper_files("es_AR-daniela-high")),
    Voice("es_ES-sharvard-medium-m", "Sharvard, voz de hombre (España)", "es-ES", "m", "vits", _SHARVARD,
          _piper_files("es_ES-sharvard-medium"), speaker=0),
    Voice("es_MX-ald-medium", "Ald (México)", "es-MX", "m", "vits", _ALD, _piper_files("es_MX-ald-medium")),
    *[_supertonic_2("m", n) for n in (4, 2, 1, 3, 5)],
    *[_supertonic("m", n) for n in range(1, 6)],
    Voice("en_US-amy-medium", "Amy (inglés, Estados Unidos)", "en-US", "f", "vits", _AMY,
          _piper_files("en_US-amy-medium")),
    Voice("en_US-ryan-medium", "Ryan (inglés, Estados Unidos)", "en-US", "m", "vits", _RYAN,
          _piper_files("en_US-ryan-medium")),
    Voice("pt_BR-dii-high", "Dii (portugués, Brasil)", "pt-BR", "f", "vits", _DII, _piper_files("pt_BR-dii-high")),
    Voice("pt_BR-faber-medium", "Faber (portugués, Brasil)", "pt-BR", "m", "vits", _FABER,
          _piper_files("pt_BR-faber-medium")),
]

DEFAULT_VOICES = ["es_MX-claude-high", "es_ES-sharvard-medium-m"]
LANGUAGE_VOICES = {
    "es": {"f": "es_MX-claude-high", "m": "es_ES-sharvard-medium-m"},
    "en": {"f": "en_US-amy-medium", "m": "en_US-ryan-medium"},
    "pt": {"f": "pt_BR-dii-high", "m": "pt_BR-faber-medium"},
}
GENDERS = ("f", "m")


def find_stt(model_id: str) -> SttModel | None:
    return next((m for m in STT_MODELS if m.id == model_id), None)


def find_voice(voice_id: str) -> Voice | None:
    return next((v for v in VOICES if v.id == voice_id), None)


def installed_stt() -> list[SttModel]:
    return [m for m in STT_MODELS if m.installed()]


def installed_voices() -> list[Voice]:
    return [v for v in VOICES if v.installed()]


def gender_of(wanted: str | None) -> str | None:
    text = str(wanted or "").strip().lower()
    return text[5:] if text in ("auto:f", "auto:m") else None


def auto_voice(gender: str) -> Voice | None:
    found = [v for v in installed_voices() if v.gender == gender]
    return next((v for v in found if v.language.startswith("es")), found[0] if found else None)
