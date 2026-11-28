from __future__ import annotations

import base64
import random
import re
from dataclasses import dataclass, field

from .text import fold

LOOK_TIMEOUT_S = 2.0
MAX_FRAME_BYTES = 4 * 1024 * 1024
FRAME_MIMES = ("image/jpeg", "image/png", "image/webp")
LOOKED_NOTE = "[miró por la cámara]"
DEFAULT_FILLERS = ("Déjame ver…",)

NO_MODEL_LINE = "Ahora mismo no puedo ver: no tengo un modelo que entienda imágenes."
NO_CAMERA_LINE = "Ahora mismo no puedo ver: la cámara no está disponible."
NO_FRAME_LINE = "No me llega la imagen de la cámara, así que ahora mismo no puedo ver."
UNREADABLE_LINE = "La imagen de la cámara me llegó mal, así que ahora mismo no puedo ver."
NO_FRAME_LINES = {"no_camera": NO_CAMERA_LINE, "denied": NO_CAMERA_LINE, "timeout": NO_FRAME_LINE,
                  "bad_frame": UNREADABLE_LINE}


_HOLD = r"(?:tengo|llevo|traigo|sostengo|agarro|tomo|cojo)"
_THIS = r"(?:esto|eso|esta|este|estos|estas|aqui|aca|como me|lo que " + _HOLD + r")"
_END = r"[\s.!?…]*$"
_POSITIVE = [re.compile(p) for p in (
    r"\bque (?:es lo que )?(?:ves|estas viendo|alcanzas a ver|logras ver|puedes ver|consigues ver)\b",
    r"\b(?:me|nos) (?:ves|estas viendo|puedes ver|alcanzas a ver)\b(?! capaz)",
    r"\bpuedes (?:verme|vernos|ver esto|ver eso|ver lo que " + _HOLD + r")\b",
    r"(?<!\blo )(?<!\bla )\bves (?:esto|eso|algo|a alguien|lo que " + _HOLD + r"|lo que hay)\b",
    r"\b(?:como|que tal) me (?:veo|ves|queda|quedan|sienta|sientan)\b",
    r"\bcomo luzco\b",
    r"\bque " + _HOLD + r" (?:en|entre) (?:la|las|mi|mis) manos?\b",
    r"\bque " + _HOLD + r" (?:aqui|aca|puest[oa]s?|en la cabeza|en la cara)\b",
    r"\bcuantos dedos\b",
    r"\bde que color (?:es|son|tengo|llevo) (?:mi|mis|esto|eso|esta|este|estos|estas|lo que)\b",
    r"\bque (?:hay|tengo) (?:detras de mi|a mi espalda|a mi lado|al fondo|delante de (?:mi|ti)|frente a (?:mi|ti))\b",
    r"\bque hay en (?:la|esta|esa) (?:imagen|foto)\b",
    r"\bmirame\b",
    r"\bmira " + _THIS + r"\b",
    r"\bmira lo que (?:hice|compre|encontre|me regalaron|te traje)\b",
    r"\bmira (?:a|hacia) (?:la camara|aca|aqui)\b",
    r"\bfijate (?:en )?" + _THIS + r"\b",
    r"\b(?:echa|echale|echame|dale) (?:un|una) (?:vistazo|ojo|ojito|mirada|miradita)(?: (?:a )?" + _THIS + r")?" + _END,
    r"\b(?:describe|describeme|dime) (?:lo que|que) (?:ves|tengo|llevo)\b",
    r"\b(?:mira|mirame|ve|veme|usa) (?:por |con )?(?:la|tu) camara\b",
    r"\bwhat (?:do|can) you see\b",
    r"\bcan you see (?:me|this|that|us)\b",
    r"\bhow do i look\b",
    r"\blook at (?:me|this|that|my)\b",
    r"\bwhat am i (?:holding|wearing)\b",
    r"\bwhat(?:'s| is) in my hands?\b",
    r"\bwhat colou?r is (?:my|this|that)\b",
    r"\b(?:take|have) a look" + _END,
)]
_WHOLE = re.compile(r"^(?:(?:oye|eh|hey|a ver|y)\s+)?(?:mira|mira (?:mi|mis) \w+(?: \w+)?|que es esto|"
                    r"y esto que es|sabes que es esto|look|what is this|what's this)$")
_ADDRESS = re.compile(r"^[a-z]+\s*,\s*")


def is_visual_request(text: str) -> bool:
    folded = " ".join(fold(text or "").split())
    if not folded:
        return False
    if any(p.search(folded) for p in _POSITIVE):
        return True
    bare = re.sub(r"[¿?¡!.…]+", " ", folded).strip(" ,")
    bare = " ".join(_ADDRESS.sub("", bare).split())
    return bool(_WHOLE.match(bare))


@dataclass
class Look:
    data: bytes = field(default=b"", repr=False)
    mime: str = ""
    width: int = 0
    height: int = 0
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.reason is None and bool(self.data)

    @property
    def size(self) -> str:
        return f"{self.width}x{self.height}"

    def base64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    @classmethod
    def from_frame(cls, header: dict, payload: bytes | None) -> Look:
        error = header.get("error")
        if error or payload is None:
            return cls(reason="denied" if error == "denied" else "no_camera")
        mime = str(header.get("mime") or "")
        try:
            width, height = int(header.get("width") or 0), int(header.get("height") or 0)
        except (TypeError, ValueError):
            width = height = 0
        announced = header.get("bytes")
        if (mime not in FRAME_MIMES or not 0 < len(payload) <= MAX_FRAME_BYTES or announced != len(payload)
                or not _magic_matches(mime, payload)):
            return cls(reason="bad_frame")
        return cls(data=bytes(payload), mime=mime, width=width, height=height)


def _magic_matches(mime: str, data: bytes) -> bool:
    if mime == "image/jpeg":
        return data[:3] == b"\xff\xd8\xff"
    if mime == "image/png":
        return data[:8] == b"\x89PNG\r\n\x1a\n"
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def pick_filler(fillers: object, last: str | None = None) -> str:
    lines = [str(f).strip() for f in fillers if str(f).strip()] if isinstance(fillers, list) else []
    lines = lines or list(DEFAULT_FILLERS)
    fresh = [line for line in lines if line != last] or lines
    return random.choice(fresh)
