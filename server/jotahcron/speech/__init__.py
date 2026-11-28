from __future__ import annotations

import logging
import time
from typing import Callable, TypeVar

from ..config import Config
from ..interfaces import STT, TTS
from . import catalog
from .sherpa_stt import load_sherpa_stt
from .sherpa_tts import load_sherpa_tts

log = logging.getLogger(__name__)

_DISABLED = {"none", "off"}
_SETUP_HINT = r"ejecuta .venv\Scripts\python.exe scripts\setup_speech.py"
T = TypeVar("T")


def build_stt(cfg: Config) -> STT | None:
    section = cfg.section("stt")
    provider = _text(section, "provider")
    if provider in _DISABLED:
        log.info("STT desactivado (stt.provider=%s)", provider)
        return None
    if provider not in ("auto", "sherpa"):
        log.warning("Proveedor de STT desconocido %r: usa auto, sherpa o none", provider)
        return None
    model = _pick("STT", str(section.get("model") or "auto"), catalog.find_stt, catalog.installed_stt())
    if model is None:
        return None
    lead_in = None
    if _text(section, "language").startswith("es"):
        lead_in = catalog.lead_in_path()
        if not lead_in.exists():
            log.warning("Falta %s: las frases de una o dos palabras pueden salir en inglés; %s", lead_in, _SETUP_HINT)
            lead_in = None
    return _load(f"STT {model.id}", lambda: load_sherpa_stt(model, _threads(section), lead_in))


def build_tts(cfg: Config) -> TTS | None:
    section = cfg.section("tts")
    provider = _text(section, "provider")
    if provider in _DISABLED:
        log.info("TTS desactivado (tts.provider=%s)", provider)
        return None
    if provider == "edge":
        from .edge import load_edge_tts

        return _load("TTS edge", lambda: load_edge_tts(str(section.get("voice") or "auto"), _speed(section)))
    if provider not in ("auto", "sherpa"):
        log.warning("Proveedor de TTS desconocido %r: usa auto, sherpa, edge o none", provider)
        return None
    voice = _pick("TTS", str(section.get("voice") or "auto"), catalog.find_voice, catalog.installed_voices())
    if voice is None:
        return None
    return _load(f"TTS {voice.id}", lambda: load_sherpa_tts(voice, _threads(section), _speed(section)))


def _pick(kind: str, wanted: str, find: Callable[[str], T | None], installed: list[T]) -> T | None:
    if wanted != "auto":
        chosen = find(wanted)
        if chosen is not None and chosen.installed():
            return chosen
        reason = "no existe en el catálogo" if chosen is None else "no está descargado"
        log.warning("%s %r %s; uso el mejor instalado", kind, wanted, reason)
    if installed:
        return installed[0]
    log.warning("No hay ningún modelo de %s en %s: %s", kind, catalog.models_dir(), _SETUP_HINT)
    return None


def _load(what: str, loader: Callable[[], T]) -> T | None:
    started = time.monotonic()
    try:
        provider = loader()
    except ImportError as exc:
        log.warning("No pude cargar %s, falta un paquete (%s): instala requirements-speech.txt", what, exc)
        return None
    except Exception:
        log.exception("No pude cargar %s", what)
        return None
    log.info("%s listo: %s en %.1f s", what, provider.name, time.monotonic() - started)
    return provider


def _text(section: dict, key: str) -> str:
    return str(section.get(key) or "auto").strip().lower()


def _threads(section: dict) -> int:
    try:
        return max(1, int(section.get("threads", 4)))
    except (TypeError, ValueError):
        return 4


def _speed(section: dict) -> float:
    try:
        return min(2.0, max(0.5, float(section.get("speed", 1.0))))
    except (TypeError, ValueError):
        return 1.0
