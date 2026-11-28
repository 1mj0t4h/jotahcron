from __future__ import annotations

import argparse
import asyncio
import io
import itertools
import json
import mimetypes
import re
import sys
import random
import time
import unicodedata
import uuid
import wave
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

ROOT = Path(__file__).resolve().parents[1]
WEB = (ROOT / "web").resolve()
CHARACTERS = (ROOT / "characters").resolve()
sys.path.insert(0, str(ROOT / "server"))
from jotahcron.config import DEFAULT_PATH, Config
from jotahcron.vision import FRAME_MIMES, LOOK_TIMEOUT_S, is_visual_request, pick_filler

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("model/gltf-binary", ".vrm")
mimetypes.add_type("image/webp", ".webp")

NO_STORE = {"Cache-Control": "no-store"}
TTS_RATE = 22050
PORTRAIT_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
CATEGORIES = ["identidad", "gustos", "familia", "trabajo", "salud", "planes", "ideas", "rutina", "otros"]
REPLIES = [
    "Hola, qué gusto escucharte. Hoy tengo ganas de conversar contigo. ¿Qué tal te ha ido?",
    "Eso suena interesante. Cuéntame un poco más, que me encanta escucharte.",
    "Entiendo. A veces los días se hacen largos, pero aquí estoy para acompañarte.",
]
EMOTIONS = ["happy", "neutral", "relaxed"]
PERSONA_REPLIES = {
    "marina": [
        "¡Me encanta! ¿Y si empiezas con una prueba pequeña este fin de semana? Cuéntame qué te ilusiona más.",
        "Sí, y además podrías darle una vuelta: hazlo con alguien más. ¿Qué parte quieres probar primero?",
        "Qué buena idea. Imagina la versión más sencilla posible. ¿Cómo sería?",
    ],
    "jotah": [
        "Vamos por partes. Me dijiste que tienes poco tiempo entre semana; ¿cuántas horas reales le darías?",
        "Entonces queda decidido el qué; falta el cuándo y con cuánto dinero. ¿Lo anotamos así?",
        "Me parece una buena pregunta. Vamos a ordenarla juntos, con calma.",
    ],
    "mateo": [
        "¿Cuánto cuesta y cuánto te deja al mes? Sin esos dos números no te puedo decir si conviene.",
        "Todavía no. El supuesto débil es la demanda: prueba con diez clientes antes de invertir.",
        "Conviene, si el margen pasa del treinta por ciento. Si no, no.",
    ],
}
BASE_HZ = {"f": 200.0, "m": 120.0}
GREETINGS = {
    "none": "Hola de nuevo, qué gusto. ¿De qué quieres hablar?",
    "mild": "Ah, has vuelto. Bueno, me alegra. ¿Qué tal?",
    "hurt": "Vaya, ahora sí te acuerdas de mí. Cuéntame, anda.",
    "very_hurt": "Hola. Ya veo que te acordaste de mí. ¿Qué quieres?",
}
MOOD_EMOTION = {"hurt": "sad", "very_hurt": "angry"}
SWITCH_RE = re.compile(
    r"\b(?:(?:quiero|quisiera|necesito|d[eé]jame|puedo)\s+hablar\s+con|p[aá]same\s+(?:a|con)|ponme\s+con"
    r"|llama\s+a|trae\s+a|que\s+venga|c[aá]mbiame\s+a|cambia\s+a|mejor\s+con|let\s+me\s+talk\s+to|switch\s+to)"
    r"\s+(\w+)", re.IGNORECASE)
GREETING_WORDS = {"hola", "oye", "hey", "buenas", "eh", "hi", "hello"}
CLEAR_RANGES = {"1h": timedelta(hours=1), "24h": timedelta(days=1), "7d": timedelta(days=7),
                "30d": timedelta(days=30), "all": None}

EXCHANGES = {
    "marina": [
        ("Estoy pensando en abrir una cafetería pequeña en mi barrio.",
         "¡Qué buena idea! Sí, y además podrías empezar con un puesto los sábados en el mercado. "
         "¿Qué café servirías primero?"),
        ("Me gustaría dar talleres de cerámica los domingos.",
         "Me encanta. ¿Y si haces uno de prueba con tres amigas para ver qué funciona?"),
        ("Quiero viajar a Japón en primavera.",
         "¡Qué ilusión! Podrías aprovechar para visitar cafeterías de especialidad allí. ¿Qué ciudad te llama más?"),
        ("Hoy no tengo muchas ganas de nada.",
         "Pasa, y no tiene nada de malo. ¿Te animas a algo pequeño, como un paseo corto o un café con calma?"),
        ("Se me ocurrió vender bolsas de café con ilustraciones mías.",
         "Sí, y además cada bolsa podría contar una historia del barrio. ¿Empezamos con tres diseños?"),
        ("¿Qué nombre le pondrías a la cafetería?",
         "Algo cálido, como «La Esquina» o «Grano y Barro». ¿Cuál te suena más a ti?"),
        ("Me llamo Ana y vivo en Valencia, por cierto.",
         "¡Encantada, Ana! Valencia tiene muy buena luz para un café con terraza. ¿Qué te trae por aquí hoy?"),
        ("Mi hermana Marta quiere ayudarme.",
         "¡Qué suerte! Podríais repartiros: tú el diseño y ella las cuentas. ¿Qué le gusta más a Marta?"),
        ("Tengo miedo de que no funcione.",
         "Es normal sentirlo. ¿Y si lo pruebas en pequeño un mes antes de decidir nada grande?"),
        ("Hoy salí a caminar temprano y pensé en el local.",
         "¡Qué bien empezar así el día! ¿Qué te imaginaste del local mientras caminabas?"),
    ],
    "jotah": [
        ("Ayúdame a ordenar lo de la cafetería.",
         "Vamos por partes. Ya tienes clara la idea; falta el local, el dinero y el tiempo. "
         "¿Empezamos por el tiempo que le puedes dar?"),
        ("Solo tengo libres las tardes de los martes y los jueves.",
         "Entonces son unas seis horas por semana. Con eso, lo realista es preparar el plan durante dos meses."),
        ("Trabajo como diseñadora gráfica a jornada completa.",
         "Lo anoto. Tu oficio te ahorra el coste de la marca y del diseño del local; eso cuenta a tu favor."),
        ("¿Qué tengo decidido hasta ahora?",
         "Decidido: la cafetería en tu barrio y el café de especialidad. Pendiente: el local y la financiación."),
        ("No sé si pedir un préstamo.",
         "Antes de decidirlo, apunta cuánto necesitas y cuánto tienes. Con esos dos números lo vemos con calma."),
        ("Me cuesta concentrarme por las noches.",
         "Entonces dejemos las tareas de pensar para las tardes libres, y las noches para descansar."),
        ("Quiero tenerlo todo listo para septiembre.",
         "Son unos diez meses. Si reservas los martes para el plan y los jueves para ver locales, llegas con margen."),
        ("¿Me recuerdas por qué quería hacer esto?",
         "Dijiste que querías un sitio tranquilo donde la gente del barrio se encontrara. Esa es tu razón."),
    ],
    "mateo": [
        ("¿Crees que la cafetería puede ser rentable?",
         "Depende de dos números: cuánto cuesta abrir y cuántos cafés vendes al día. Sin eso no te puedo decir si "
         "conviene."),
        ("Tengo unos ocho mil euros ahorrados.",
         "Con ocho mil no alcanza para un local con obra. Todavía no: prueba primero con el puesto del mercado."),
        ("Un café me costaría unos cuarenta céntimos.",
         "Si lo vendes a uno ochenta, el margen es bueno. El supuesto débil es la demanda: cuenta cuántos pasan por "
         "tu calle."),
        ("¿Y las bolsas de café ilustradas?",
         "Conviene, si cada bolsa te deja al menos tres euros. Haz veinte y véndelas antes de encargar más."),
        ("Mi hermana dice que es un riesgo.",
         "Tiene razón en parte. El riesgo baja si no firmas un alquiler hasta tener clientes fijos."),
        ("El alquiler del local cuesta novecientos al mes.",
         "Necesitarías vender unos quince cafés por hora abierta para cubrirlo. No conviene todavía."),
        ("¿Qué número miro primero?",
         "La demanda. Pasa una mañana contando gente en la calle del local. Sin ese dato, todo lo demás es un deseo."),
    ],
    "leo-jotah": [
        ("Hola, soy Leo.", "Hola, Leo. Encantado. ¿En qué te ayudo hoy?"),
        ("Estudio ingeniería y tengo exámenes en enero.",
         "Entonces ordenemos las semanas que quedan: cuántas asignaturas y cuántas horas al día tienes."),
        ("Son cuatro asignaturas y unas tres horas al día.",
         "Con doce horas por asignatura a la semana llegas. Empieza por la que más te cuesta."),
    ],
    "leo-marina": [
        ("Quiero montar un club de lectura con mis amigos.",
         "¡Qué idea tan bonita! ¿Y si el primer libro lo elige cada uno por turnos?"),
    ],
    "invitado-marina": [
        ("Hola, ¿quién eres?", "Soy Marina. ¿Y tú cómo te llamas?"),
    ],
}
DAY = 24 * 60
SESSIONS = {
    "ana": [
        ("old", 15 * DAY, None, [], None),
        ("je13", 13 * DAY + 120, "marina", [6, 0, 7], "marina"),
        ("jo12", 12 * DAY + 300, "jotah", [0, 3, 4], "jotah"),
        ("ja11", 11 * DAY + 200, "mateo", [0, 1, 2], "mateo"),
        ("je10", 10 * DAY + 90, "marina", [1, 4, 9], "marina"),
        ("jo9", 9 * DAY + 400, "jotah", [2, 1, 5], "jotah"),
        ("ja8", 8 * DAY + 260, "mateo", [2, 3, 4], "mateo"),
        ("je7", 7 * DAY + 30, "marina", [7, 8, 9], "marina"),
        ("jo6", 6 * DAY + 500, "jotah", [4, 5, 6], "jotah"),
        ("ja5", 5 * DAY + 180, "mateo", [4, 5, 6], "mateo"),
        ("je4", 4 * DAY + 240, "marina", [8, 2, 3], "marina"),
        ("jo3", 3 * DAY + 60, "jotah", [6, 7, 0], "jotah"),
        ("ja2", 2 * DAY + 330, "mateo", [6, 0, 3], "mateo"),
        ("je1", 23 * 60, "marina", [9, 3, 5], "marina"),
        ("jo1", DAY + 40, "jotah", [3], "jotah"),
        ("ja0", 300, "mateo", [1], "mateo"),
        ("je0", 40, "marina", [2, 5], "marina"),
        ("jo0", 25, "jotah", [1, 6], "jotah"),
    ],
    "leo": [
        ("lj2", 2 * DAY + 600, "jotah", [0, 1, 2], "leo-jotah"),
        ("le1", DAY + 420, "marina", [0], "leo-marina"),
    ],
    "invitado": [
        ("ij0", 15, "marina", [0], "invitado-marina"),
    ],
}
OLD_TURNS = [("user", "Hola, ¿te acuerdas de mí?"), ("assistant", "Claro que sí, Ana. ¿Qué tal tu paseo de esta mañana?")]
FACTS = {
    "ana": [
        ("Se llama Ana y vive en Valencia.", "identidad", [("je13", 6)]),
        ("Le gusta el café sin azúcar.", "gustos", []),
        ("Quiere abrir una cafetería pequeña en su barrio.", "ideas", [("je13", 0), ("jo12", 0)]),
        ("Tiene unos 8.000 euros ahorrados para la cafetería.", "ideas", [("ja11", 1)]),
        ("Calcula que cada café le costaría unos 40 céntimos.", "ideas", [("ja8", 2)]),
        ("Trabaja como diseñadora gráfica a jornada completa.", "trabajo", [("jo9", 2)]),
        ("Solo tiene libres las tardes de los martes y los jueves.", "rutina", [("jo9", 1)]),
        ("Su hermana Marta quiere ayudarle con la cafetería.", "familia", [("je7", 7)]),
        ("Sale a caminar temprano por las mañanas.", "rutina", [("je1", 9)]),
        ("Quiere viajar a Japón en primavera.", "planes", [("je0", 2)]),
        ("Quiere tener la cafetería lista para septiembre.", "planes", [("jo0", 6)]),
    ],
    "leo": [
        ("Se llama Leo.", "identidad", [("lj2", 0)]),
        ("Estudia ingeniería y tiene exámenes en enero.", "planes", [("lj2", 1)]),
        ("Quiere montar un club de lectura con sus amigos.", "ideas", [("le1", 0)]),
    ],
}
SWITCHES = {
    "ana": [(3 * DAY + 50, "marina", "jotah"), (5 * DAY + 170, "jotah", "mateo"), (30, "marina", "jotah")],
}


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def new_relation() -> dict:
    return {"affinity": 0.5, "hurt": 0.0, "switched_away": 0, "last_left_for": None, "events": []}


def hurt_of(events: list[dict], sensitivity: float, now: float) -> float:
    return min(1.0, sum(0.35 * sensitivity * 0.5 ** ((now - e["ts"]) / 2700) for e in events))


def bucket(hurt: float) -> str:
    for limit, name in ((0.15, "none"), (0.4, "mild"), (0.7, "hurt")):
        if hurt < limit:
            return name
    return "very_hurt"


def tone_wav(text: str, base_hz: float = 200.0) -> tuple[bytes, float]:
    duration = min(4.0, max(0.7, 0.055 * len(text)))
    t = np.arange(int(TTS_RATE * duration)) / TTS_RATE
    f0 = base_hz * (1 + 0.15 * np.sin(2 * np.pi * 0.6 * t))
    phase = 2 * np.pi * np.cumsum(f0) / TTS_RATE
    voice = sum(np.sin(k * phase) / k ** 1.3 for k in range(1, 7))
    syllables = (0.5 - 0.5 * np.cos(2 * np.pi * 4.2 * t)) ** 1.5
    fade = np.minimum(1, np.minimum(t, duration - t) / 0.03)
    signal = 0.28 * voice / np.max(np.abs(voice)) * syllables * fade
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TTS_RATE)
        w.writeframes((signal * 32767).astype("<i2").tobytes())
    return buf.getvalue(), duration


def analyse_pcm(pcm: np.ndarray, rate: int) -> dict:
    x = pcm.astype(np.float64) / 32768
    frame = rate // 50
    n = len(x) // frame
    if n == 0:
        return {"duration_s": round(len(x) / rate, 3)}
    rms = np.sqrt((x[: n * frame].reshape(n, frame) ** 2).mean(axis=1))
    voiced = np.flatnonzero(rms > max(rms.max() * 0.1, 1e-3))
    info = {
        "duration_s": round(len(x) / rate, 3),
        "rms": round(float(np.sqrt((x ** 2).mean())), 4),
        "peak": round(float(np.abs(x).max()), 4),
        "voiced_span_s": round((voiced[-1] - voiced[0] + 1) / 50, 3) if len(voiced) else 0.0,
        "lead_silence_s": round(voiced[0] / 50, 3) if len(voiced) else None,
        "tail_silence_s": round((n - 1 - voiced[-1]) / 50, 3) if len(voiced) else None,
    }
    pitches = []
    for i in voiced[np.argsort(rms[voiced])[-20:]]:
        seg = x[i * frame : i * frame + 2 * frame]
        if len(seg) < 2 * frame:
            continue
        seg = seg - seg.mean()
        ac = np.correlate(seg, seg, "full")[len(seg) - 1 :]
        lo, hi = rate // 400, rate // 70
        lag = lo + int(np.argmax(ac[lo:hi]))
        pitches.append(rate / lag)
    if pitches:
        info["pitch_hz"] = round(float(np.median(pitches)), 1)
    return info


def wav_bytes(pcm: np.ndarray, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.astype("<i2").tobytes())
    return buf.getvalue()


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip()]


def portrait(folder: Path) -> Path | None:
    try:
        files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in PORTRAIT_SUFFIXES]
    except OSError:
        return None
    return min(files, key=lambda f: f.name.lower(), default=None)


class Mock:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.started = time.monotonic()
        self.log_file = open(args.log, "a", encoding="utf-8") if args.log else None
        self.cfg = Config(json.loads(DEFAULT_PATH.read_text(encoding="utf-8")))
        self.clients: dict[WebSocket, str] = {}
        self.send_lock = asyncio.Lock()
        self.state = "idle"
        self.turn_task: asyncio.Task | None = None
        self.turn_id: str | None = None
        self.drained: dict[str, asyncio.Event] = {}
        self.turn_ids = itertools.count(1)
        self.reply_ids = itertools.count()
        self.calibrate = False
        self.confirm_tokens: dict[str, str] = {}
        self.people = {
            "invitado": self._person("invitado", "Invitado", guest=True),
            "ana": self._person("ana", "Ana"),
            "leo": self._person("leo", "Leo"),
        }
        self.active = "ana"
        self.memories: dict[str, list[dict]] = {pid: [] for pid in self.people}
        self.turns: dict[str, list[dict]] = {pid: [] for pid in self.people}
        self.relations: dict[tuple[str, str], dict] = {}
        self._seed()
        self.stt_ready_at = time.monotonic() + args.stt_load_s
        self.awake = self.cfg.get("audio.listen_mode") != "name"
        self.attention_task: asyncio.Task | None = None
        self.cameras: set[WebSocket] = set()
        self.looks: dict[str, asyncio.Future] = {}
        self.look_ids = itertools.count(1)

    @staticmethod
    def _person(pid: str, name: str, guest: bool = False) -> dict:
        return {"id": pid, "name": name, "created_at": now_iso(), "last_seen": now_iso(),
                "memory_count": 0, "is_guest": guest}

    def _add_memory(self, pid: str, text: str, category: str, *, created_at: str | None = None,
                    source_turns: list[str] | None = None) -> dict:
        memory = {"id": uuid.uuid4().hex[:10], "text": text, "category": category if category in CATEGORIES else "otros",
                  "created_at": created_at or now_iso(), "updated_at": created_at or now_iso(),
                  "source_turns": list(source_turns or [])}
        self.memories[pid].append(memory)
        self.people[pid]["memory_count"] = len(self.memories[pid])
        return memory

    def _seed(self) -> None:
        now = datetime.now()
        user_turn: dict[tuple[str, int], dict] = {}
        for pid, sessions in SESSIONS.items():
            for key, minutes, persona, picks, bank in sessions:
                at = now - timedelta(minutes=minutes)
                lines = OLD_TURNS if bank is None else [
                    line for i in picks for line in (("user", EXCHANGES[bank][i][0]), ("assistant", EXCHANGES[bank][i][1]))]
                for n, (role, text) in enumerate(lines):
                    at += timedelta(seconds=25 + 7 * (len(text) % 9))
                    turn = {"id": f"{key}-{n}", "ts": at.isoformat(timespec="seconds"), "role": role, "text": text,
                            "persona": persona}
                    self.turns[pid].append(turn)
                    if role == "user" and bank is not None:
                        user_turn[(key, picks[n // 2])] = turn
            self.turns[pid].sort(key=lambda t: t["ts"])
        for pid, facts in FACTS.items():
            for text, category, sources in facts:
                turns = [user_turn[source] for source in sources]
                created = max((t["ts"] for t in turns), default=(now - timedelta(days=6)).isoformat(timespec="seconds"))
                self._add_memory(pid, text, category, created_at=created, source_turns=[t["id"] for t in turns])
        stamp = now.timestamp()
        for pid, switches in SWITCHES.items():
            for minutes, left, other in sorted(switches, reverse=True):
                rel = self.rel_of(pid, left)
                rel["events"].append({"ts": stamp - minutes * 60, "other": other})
                rel["switched_away"] += 1
                rel["last_left_for"] = other
        for (pid, persona_id), rel in self.relations.items():
            rel["hurt"] = hurt_of(rel["events"], float(self.persona(persona_id).get("sensitivity", 0.5)), stamp)
        for pid, persona_id, affinity in (("ana", "marina", 0.66), ("ana", "jotah", 0.57), ("ana", "mateo", 0.52),
                                          ("leo", "jotah", 0.53)):
            self.rel_of(pid, persona_id)["affinity"] = affinity

    def log(self, event: str, **fields) -> None:
        line = json.dumps({"t": round(time.monotonic() - self.started, 3), "event": event, **fields}, ensure_ascii=False)
        print(line, flush=True)
        if self.log_file:
            self.log_file.write(line + "\n")
            self.log_file.flush()


    def providers(self) -> dict:
        stt_loading = time.monotonic() < self.stt_ready_at
        return {
            "llm": {"ok": True, "chat": "gemma3:1b", "memory": "gemma3:4b", "error": None},
            "stt": {"ok": not self.args.no_stt and not stt_loading, "name": None if self.args.no_stt else "mock-stt",
                    "loading": stt_loading and not self.args.no_stt,
                    "error": "No hay ningún proveedor de STT instalado" if self.args.no_stt else None},
            "tts": {"ok": not self.args.no_tts, "name": None if self.args.no_tts else "mock-tono", "loading": False,
                    "error": "No hay ningún proveedor de TTS instalado" if self.args.no_tts else None},
        }

    def hello(self) -> dict:
        data = self.cfg.data
        return {"type": "hello", "server": "jotahcron-mock/0.1.0", "state": self.state,
                "person": self.people[self.active], "persona": self.public(), "personas": self.personas_view(),
                "awake": self.awake, "providers": self.providers(), "vision": self.vision(),
                "config": {"audio": data["audio"], "display": data["display"]}}

    def vision(self) -> dict:
        v = self.cfg.section("vision")
        model = str(v.get("model") or "auto")
        cloud = model.endswith("cloud")
        return {"enabled": bool(v.get("enabled")), "available": not cloud,
                "model": None if cloud else ("gemma4:e2b-it-q4_K_M" if model == "auto" else model),
                "reason": "La cámara nunca usa un modelo en la nube." if cloud else None,
                "camera": bool(self.cameras), "max_side": int(v.get("max_side") or 512),
                "jpeg_quality": float(v.get("jpeg_quality") or 0.8)}


    def persona_list(self) -> list[dict]:
        return [p for p in self.cfg.get("personas.list", []) if isinstance(p, dict) and p.get("id")]

    def persona(self, pid: str | None = None) -> dict:
        items = self.persona_list() or [{"id": "marina", "name": "Marina", "gender": "f"}]
        wanted = pid or self.cfg.get("personas.active")
        return next((p for p in items if p["id"] == wanted), items[0])

    def public(self, pid: str | None = None) -> dict:
        p = self.persona(pid)
        avatar = p.get("avatar") or "auto"
        if avatar == "auto":
            image = portrait(CHARACTERS / p["id"])
            if image is not None:
                avatar = f"/characters/{p['id']}/{image.name}"
            elif (WEB / "avatars" / f"{p['id']}.vrm").is_file():
                avatar = f"/avatars/{p['id']}.vrm"
            else:
                avatar = f"procedural-{p.get('gender', 'f')}"
        return {"id": p["id"], "name": p.get("name", p["id"]), "gender": p.get("gender", "f"),
                "role": p.get("role", ""), "voice": p.get("voice", f"auto:{p.get('gender', 'f')}"),
                "pitch": float(p.get("pitch") or 0), "avatar": avatar, "tint": p.get("tint")}

    def voice_hz(self, pid: str) -> float:
        p = self.persona(pid)
        pitch = min(6.0, max(-6.0, float(p.get("pitch") or 0)))
        return BASE_HZ.get(p.get("gender", "f"), 200.0) * 2 ** (pitch / 12)

    def relation(self, pid: str) -> dict:
        return self.rel_of(self.active, pid)

    def rel_of(self, person_id: str, persona_id: str) -> dict:
        return self.relations.setdefault((person_id, persona_id), new_relation())

    def feelings(self, person_id: str, persona_id: str) -> dict:
        rel = self.rel_of(person_id, persona_id)
        return {"bucket": bucket(rel["hurt"]), "hurt": round(rel["hurt"], 3), "affinity": round(rel["affinity"], 3),
                "switched_away": rel["switched_away"], "last_left_for": rel["last_left_for"]}

    def personas_view(self) -> list[dict]:
        return [{**self.public(p["id"]), "relation": self.feelings(self.active, p["id"])} for p in self.persona_list()]

    def names_in(self, text: str) -> list[str]:
        words = set(re.findall(r"\w+", fold(text)))
        return [p["id"] for p in self.persona_list()
                if words & {fold(n) for n in [p.get("name", ""), *p.get("aliases", [])] if n}]

    def detect_switch(self, text: str) -> str | None:
        active = self.persona()["id"]
        match = SWITCH_RE.search(fold(text))
        if match:
            target = self.names_in(match.group(1))
        else:
            words = re.findall(r"\w+", fold(text))
            target = self.names_in(text) if 0 < len(words) <= 3 and set(words[:-1]) <= GREETING_WORDS else []
        target = [t for t in target if t != active]
        return target[0] if target else None

    async def set_awake(self, awake: bool) -> None:
        if awake == self.awake:
            return
        self.awake = awake
        self.log("attention", awake=awake)
        await self.broadcast({"type": "attention", "awake": awake})

    def restart_attention(self) -> None:
        if self.attention_task:
            self.attention_task.cancel()
            self.attention_task = None
        if self.cfg.get("audio.listen_mode") != "name":
            return

        async def doze():
            await asyncio.sleep(float(self.cfg.get("audio.attention_s", 45)))
            await self.set_awake(False)

        self.attention_task = asyncio.create_task(doze())

    async def on_user_text(self, text: str, *, stt_ms: int | None = None) -> None:
        if self.cfg.get("audio.listen_mode") == "name" and not self.awake:
            if not self.names_in(text):
                self.log("dropped_asleep", text=text)
                return
            await self.set_awake(True)
        await self.interrupt("new_input")
        target = self.detect_switch(text)
        if target:
            self.start_turn(self.switch(target, "voice", utterance=text))
        elif self.vision()["enabled"] and self.cameras and is_visual_request(text):
            self.start_turn(self.look_turn(text, stt_ms=stt_ms))
        else:
            self.start_turn(self.run_turn(text, stt_ms=stt_ms))

    async def look_turn(self, text: str, *, stt_ms: int | None = None) -> None:
        filler = pick_filler(self.cfg.get("vision.fillers"))
        look_id = f"k{next(self.look_ids)}"
        future = self.looks[look_id] = asyncio.get_running_loop().create_future()
        v = self.vision()
        started = time.monotonic()
        msg = json.dumps({"type": "look", "id": look_id, "max_side": v["max_side"], "jpeg_quality": v["jpeg_quality"]})
        for ws in list(self.cameras):
            try:
                await ws.send_text(msg)
            except Exception:
                self.cameras.discard(ws)
        self.log("look", id=look_id, cameras=len(self.cameras))
        filler_task = asyncio.create_task(self.run_turn(text, say=filler, stt_ms=stt_ms, exchange=False))
        try:
            try:
                frame = await asyncio.wait_for(future, LOOK_TIMEOUT_S)
            except TimeoutError:
                frame = {"error": "timeout"}
            finally:
                self.looks.pop(look_id, None)
            self.log("look_done", id=look_id, ms=round((time.monotonic() - started) * 1000), **frame)
            await filler_task
        finally:
            filler_task.cancel()
        if frame.get("error"):
            reply = ("No me llega la imagen de la cámara, así que ahora mismo no puedo ver." if frame["error"] == "timeout"
                     else "Ahora mismo no puedo ver: la cámara no está disponible.")
        else:
            reply = (f"Veo una imagen de {frame['width']} por {frame['height']} píxeles, "
                     f"{round(frame['bytes'] / 1024)} kilobytes. Aquí el servidor real te diría qué hay en ella.")
        await self.run_turn(None, reply=reply)

    def on_frame(self, header: dict, data: bytes | None) -> None:
        future = self.looks.get(str(header.get("id")))
        meta = {"mime": header.get("mime"), "bytes": len(data) if data is not None else 0,
                "announced": header.get("bytes"), "width": header.get("width"), "height": header.get("height")}
        if data is None:
            meta = {"error": str(header.get("error") or "no_camera")}
        elif header.get("mime") not in FRAME_MIMES or len(data) != header.get("bytes") or data[:2] != b"\xff\xd8":
            meta["error"] = "bad_frame"
        self.log("frame", id=header.get("id"), expected=future is not None, **meta)
        if future is not None and not future.done():
            future.set_result(meta)

    async def switch(self, target: str, reason: str, *, utterance: str | None = None, silent: bool = False) -> None:
        old = self.persona()
        if target == old["id"]:
            return
        rel = self.relation(old["id"])
        hour_ago = time.time() - 3600
        recent = sum(1 for e in rel["events"] if e["ts"] >= hour_ago)
        s = float(old.get("sensitivity", 0.5))
        rel["hurt"] = min(1.0, rel["hurt"] + 0.35 * s * (1 + 0.25 * min(recent, 4)))
        rel["affinity"] = max(0.0, rel["affinity"] - 0.03 * s)
        rel["switched_away"] += 1
        rel["last_left_for"] = target
        rel["events"] = [*rel["events"], {"ts": time.time(), "other": target}][-20:]
        other = self.persona(target)
        self.log("persona_switch", previous=old["id"], persona=target, reason=reason, silent=silent,
                 hurt=round(rel["hurt"], 3))
        if not silent:
            farewells = old.get("farewells") or {}
            key = {"none": "calm", "mild": "calm"}.get(bucket(rel["hurt"]), bucket(rel["hurt"]))
            lines = farewells.get(key) or farewells.get("calm") or ["Te paso con {other}."]
            farewell = random.choice(lines).replace("{other}", other.get("name", target))
            await self.run_turn(utterance, say=farewell, exchange=False,
                                emotion=MOOD_EMOTION.get(bucket(rel["hurt"]), "neutral"))
        self.cfg.patch({"personas": {"active": target}})
        await self.broadcast({"type": "persona", "persona": self.public(target), "previous": old["id"],
                              "reason": reason})
        if not silent:
            mood = bucket(self.relation(target)["hurt"])
            await self.run_turn(None, reply=GREETINGS[mood], emotion=MOOD_EMOTION.get(mood))


    def fact_view(self, pid: str, memory: dict, persona_of: dict[str, str | None]) -> dict:
        learned = [persona_of.get(t) for t in memory.get("source_turns", [])]
        return {"id": memory["id"], "text": memory["text"], "category": memory["category"],
                "created_at": memory["created_at"], "updated_at": memory["updated_at"],
                "learned_with": list(dict.fromkeys(c for c in learned if c))}

    def history(self, pid: str, persona: str, before: str, limit: int) -> dict:
        everyone = persona == "all"
        pool = [t for t in self.turns[pid] if everyone or t.get("persona") in (persona, None)]
        pool = [t for _, t in sorted(enumerate(pool), key=lambda it: (it[1]["ts"], it[0]), reverse=True)]
        if before:
            pool = [t for t in pool if t["ts"] < before]
        page = pool[:limit]
        persona_of = {t["id"]: t.get("persona") for t in self.turns[pid]}
        return {"person": self.people[pid], "persona": persona,
                "facts": [] if before else [self.fact_view(pid, m, persona_of) for m in self.memories[pid]],
                "turns": [{k: t.get(k) for k in ("id", "ts", "role", "text", "persona")} for t in page],
                "next_before": page[-1]["ts"] if page and len(pool) > limit else None,
                "feelings": None if everyone else self.feelings(pid, persona)}

    def plan_clear(self, pid: str, rng: str, persona: str) -> dict:
        span = CLEAR_RANGES[rng]
        since = None if span is None else datetime.now() - span
        cutoff = "" if since is None else since.isoformat(timespec="seconds")
        everyone = persona == "all"
        turns = [t for t in self.turns[pid] if t["ts"] >= cutoff and (everyone or t.get("persona") == persona)]
        gone = {t["id"] for t in turns}
        facts = [m for m in self.memories[pid] if (m["source_turns"] and set(m["source_turns"]) <= gone)
                 or (everyone and m["created_at"] >= cutoff)]
        feelings = []
        for c in [p["id"] for p in self.persona_list()] if everyone else [persona]:
            rel = self.relations.get((pid, c))
            if rel is not None and (rel != new_relation() if since is None
                                    else any(e["ts"] >= since.timestamp() for e in rel["events"])):
                feelings.append(c)
        return {"turns": turns, "facts": facts, "feelings": feelings, "since": since,
                "forget_all": everyone and span is None}

    def apply_clear(self, pid: str, plan: dict) -> None:
        if plan["forget_all"]:
            for key in [k for k in self.relations if k[0] == pid]:
                del self.relations[key]
            if self.people[pid]["is_guest"]:
                self.memories[pid], self.turns[pid] = [], []
                self.people[pid]["memory_count"] = 0
            else:
                del self.people[pid], self.memories[pid], self.turns[pid]
            return
        gone = {t["id"] for t in plan["turns"]}
        dropped = {m["id"] for m in plan["facts"]}
        self.turns[pid] = [t for t in self.turns[pid] if t["id"] not in gone]
        self.memories[pid] = [m for m in self.memories[pid] if m["id"] not in dropped]
        for m in self.memories[pid]:
            m["source_turns"] = [t for t in m["source_turns"] if t not in gone]
        self.people[pid]["memory_count"] = len(self.memories[pid])
        for c in plan["feelings"]:
            if plan["since"] is None:
                self.relations[(pid, c)] = new_relation()
                continue
            rel = self.rel_of(pid, c)
            kept = [e for e in rel["events"] if e["ts"] < plan["since"].timestamp()]
            rel["switched_away"] = max(0, rel["switched_away"] - (len(rel["events"]) - len(kept)))
            rel["events"] = kept
            rel["last_left_for"] = kept[-1]["other"] if kept else None
            rel["hurt"] = hurt_of(kept, float(self.persona(c).get("sensitivity", 0.5)), time.time())


    async def broadcast(self, msg: dict, binary: bytes | None = None) -> None:
        await asyncio.shield(self._send_all(msg, binary))

    async def _send_all(self, msg: dict, binary: bytes | None) -> None:
        text = json.dumps(msg, ensure_ascii=False)
        panel_text = json.dumps({**msg, "bytes": 0}, ensure_ascii=False) if binary is not None else text
        async with self.send_lock:
            for ws, role in list(self.clients.items()):
                try:
                    if binary is not None and role == "device":
                        await ws.send_text(text)
                        await ws.send_bytes(binary)
                    else:
                        await ws.send_text(panel_text)
                except Exception:
                    self.clients.pop(ws, None)

    async def set_state(self, state: str, turn: str | None = None) -> None:
        self.state = state
        await self.broadcast({"type": "state", "state": state, **({"turn": turn} if turn else {})})


    def start_turn(self, coro) -> asyncio.Task:
        self.turn_task = asyncio.create_task(coro)
        return self.turn_task

    async def interrupt(self, reason: str) -> None:
        task, turn = self.turn_task, self.turn_id
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            self.log("turn_interrupted", turn=turn, reason=reason)
            await self.broadcast({"type": "interrupt", "turn": turn})
            await self.broadcast({"type": "assistant_done", "turn": turn, "text": "", "interrupted": True})
        self.turn_task = None

    async def run_turn(self, user_text: str | None, *, say: str | None = None, reply: str | None = None,
                       stt_ms: int | None = None, exchange: bool = True, emotion: str | None = None) -> str:
        turn = self.turn_id = f"t{next(self.turn_ids)}"
        started = time.monotonic()
        persona = self.persona()["id"]
        if self.attention_task:
            self.attention_task.cancel()
            self.attention_task = None
        if stt_ms is not None:
            await self.set_state("transcribing", turn)
            await asyncio.sleep(stt_ms / 1000)
        if user_text is not None:
            await self.broadcast({"type": "transcript", "turn": turn, "role": "user", "text": user_text,
                                  "elapsed_ms": stt_ms or 0})
            self.turns[self.active].append({"id": turn + "u", "ts": now_iso(), "role": "user", "text": user_text,
                                            "persona": persona})
            await self.set_state("thinking", turn)
            await asyncio.sleep(0.4)
        first_token_ms = round((time.monotonic() - started) * 1000)
        replies = PERSONA_REPLIES.get(persona, REPLIES)
        reply = say or reply or replies[next(self.reply_ids) % len(replies)]
        if say is None:
            for piece in re.findall(r"\S+\s*", reply):
                await self.broadcast({"type": "assistant_delta", "turn": turn, "text": piece})
                await asyncio.sleep(0.03)

        drained = self.drained[turn] = asyncio.Event()
        try:
            sentences = split_sentences(reply)
            total_s = 0.0
            first_audio_ms = None
            await self.set_state("speaking", turn)
            for seq, sentence in enumerate(sentences):
                chunk = {"turn": turn, "seq": seq, "text": sentence,
                         "emotion": emotion if emotion and seq == 0 else EMOTIONS[seq % len(EMOTIONS)],
                         "last": seq == len(sentences) - 1, "persona": persona}
                if self.args.no_tts:
                    await self.broadcast({"type": "speak_text", **chunk})
                    total_s += 0.09 * len(sentence)
                else:
                    data, duration = tone_wav(sentence, self.voice_hz(persona))
                    total_s += duration
                    await self.broadcast({"type": "audio", "mime": "audio/wav", "bytes": len(data), **chunk}, data)
                first_audio_ms = first_audio_ms or round((time.monotonic() - started) * 1000)
                await asyncio.sleep(0.25)
            await self.broadcast({"type": "assistant_done", "turn": turn, "text": reply, "interrupted": False})
            await self.broadcast({"type": "metrics", "turn": turn, "stt_ms": stt_ms, "recall_ms": 12,
                                  "llm_first_token_ms": first_token_ms, "tts_first_audio_ms": 180,
                                  "to_first_audio_ms": first_audio_ms, "model": "gemma3:1b"})
            self.turns[self.active].append({"id": turn + "a", "ts": now_iso(), "role": "assistant", "text": reply,
                                            "persona": persona})
            if exchange:
                rel = self.relation(persona)
                rel["hurt"] = round(rel["hurt"] * 0.85, 4)
                rel["affinity"] = min(1.0, rel["affinity"] + 0.01)
            try:
                await asyncio.wait_for(drained.wait(), total_s + 4)
                self.log("turn_drained", turn=turn)
            except TimeoutError:
                self.log("turn_drain_timeout", turn=turn)
        finally:
            self.drained.pop(turn, None)
        await self.set_state("idle")
        self.restart_attention()
        return reply


    async def set_camera(self, ws: WebSocket, on: bool) -> None:
        if (ws in self.cameras) == on:
            return
        if on:
            self.cameras.add(ws)
        else:
            self.cameras.discard(ws)
            for future in self.looks.values():
                if not self.cameras and not future.done():
                    future.set_result({"error": "no_camera"})
        await self.broadcast({"type": "vision", "vision": self.vision()})

    async def on_text_frame(self, ws: WebSocket, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "hello":
            await ws.send_text(json.dumps(self.hello(), ensure_ascii=False))
        elif kind == "camera" and self.clients.get(ws) == "device":
            await self.set_camera(ws, bool(msg.get("on")))
        elif kind == "frame":
            self.on_frame(msg, None)
        elif kind == "ping":
            await ws.send_text('{"type":"pong"}')
        elif kind == "text":
            await self.on_user_text(str(msg.get("text", "")))
        elif kind == "set_persona":
            try:
                await self.activate_persona(str(msg.get("id", "")), silent=bool(msg.get("silent")))
            except HTTPException as exc:
                await ws.send_text(json.dumps({"type": "error", "code": "bad_request", "message": exc.detail},
                                              ensure_ascii=False))
        elif kind == "interrupt":
            await self.interrupt(msg.get("reason", "button"))
            await self.set_state("idle")
        elif kind == "vad":
            if msg.get("speaking"):
                await self.interrupt("vad")
                await self.set_state("listening")
            elif self.turn_task is None or self.turn_task.done():
                await self.set_state("idle")
        elif kind == "playback" and msg.get("event") == "drained":
            event = self.drained.get(str(msg.get("turn")))
            if event:
                event.set()
        elif kind == "set_person":
            pid = msg.get("id") or str(msg.get("name", "")).lower()
            if pid in self.people:
                self.active = pid
                await self.broadcast({"type": "person", "person": self.people[pid]})

    async def on_utterance(self, header: dict, data: bytes) -> None:
        samples, rate = int(header.get("samples", 0)), int(header.get("sample_rate", 0))
        pcm = np.frombuffer(data, dtype="<i2") if len(data) % 2 == 0 else np.zeros(0, dtype="<i2")
        analysis = analyse_pcm(pcm, rate or 16000)
        self.log("utterance_audio", id=header.get("id"), reason=header.get("reason"), sample_rate=rate,
                 samples=samples, bytes=len(data), expected_bytes=samples * 2, size_ok=len(data) == samples * 2,
                 **analysis)
        if self.args.dump:
            path = Path(self.args.dump) / f"{header.get('id', 'u')}-{int(time.time() * 1000)}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(wav_bytes(pcm, rate or 16000))
        await self.on_user_text(f"(audio de {analysis['duration_s']:.1f} s)", stt_ms=300)

    async def activate_persona(self, pid: str, *, silent: bool = False) -> dict:
        if pid not in {p["id"] for p in self.persona_list()}:
            raise HTTPException(404, "No conozco a ese personaje")
        if pid != self.persona()["id"]:
            await self.interrupt("new_input")
            task = self.start_turn(self.switch(pid, "panel", silent=silent))
            if silent:
                await task
        return self.public(pid)


def build_app(mock: Mock) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async def stt_ready():
            await asyncio.sleep(mock.args.stt_load_s)
            await mock.broadcast({"type": "providers", "providers": mock.providers()})

        task = asyncio.create_task(stt_ready()) if mock.args.stt_load_s > 0 and not mock.args.no_stt else None
        yield
        if task:
            task.cancel()

    app = FastAPI(lifespan=lifespan)

    async def body(request: Request) -> dict:
        raw = await request.body()
        data = json.loads(raw) if raw else {}
        mock.log("rest", method=request.method, path=request.url.path, body=data)
        return data

    def person_or_404(pid: str) -> dict:
        if pid not in mock.people:
            raise HTTPException(404, "No conozco a esa persona")
        return mock.people[pid]

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.get("/api/status")
    async def status():
        models = [
            {"name": "gemma3:1b", "size_bytes": 815_000_000, "parameter_size": "999.89M", "family": "gemma3",
             "capabilities": ["completion"], "is_cloud": False, "size_gb": 0.82},
            {"name": "gemma3:4b", "size_bytes": 3_340_000_000, "parameter_size": "4.3B", "family": "gemma3",
             "capabilities": ["completion", "vision"], "is_cloud": False, "size_gb": 3.34},
            {"name": "embeddinggemma:latest", "size_bytes": 621_000_000, "parameter_size": "307M",
             "family": "gemma3", "capabilities": ["embedding"], "is_cloud": False, "size_gb": 0.62},
            {"name": "gemma4:31b-cloud", "size_bytes": 0, "parameter_size": "31B", "family": "gemma4",
             "capabilities": ["completion"], "is_cloud": True, "size_gb": 0.0},
        ]
        roles = list(mock.clients.values())
        return {"state": mock.state, "person": mock.people[mock.active], "persona": mock.public(),
                "personas": mock.personas_view(), "awake": mock.awake, "providers": mock.providers(),
                "vision": mock.vision(), "ollama": {"ok": True, "version": "0.40.1", "models": models},
                "clients": {"device": roles.count("device"), "panel": roles.count("panel")},
                "uptime_s": round(time.monotonic() - mock.started)}

    @app.get("/api/config")
    async def get_config():
        return mock.cfg.data

    @app.patch("/api/config")
    async def patch_config(request: Request):
        patch = await body(request)
        mode_before = mock.cfg.get("audio.listen_mode")
        data = mock.cfg.patch(patch)
        if "display" in patch:
            await mock.broadcast({"type": "display", "config": data["display"], "calibrate": False})
        mode = mock.cfg.get("audio.listen_mode")
        if mode != mode_before:
            mock.restart_attention()
            await mock.set_awake(mode != "name")
        if "vision" in patch:
            await mock.broadcast({"type": "vision", "vision": mock.vision()})
        return data

    @app.get("/api/personas")
    async def personas():
        return {"active": mock.persona()["id"], "personas": mock.personas_view()}

    @app.post("/api/personas/{pid}/activate")
    async def activate_persona(pid: str, request: Request):
        data = await body(request)
        return await mock.activate_persona(pid, silent=bool(data.get("silent")))

    @app.post("/api/personas/{pid}/voice-test")
    async def voice_test(pid: str, request: Request):
        if pid not in {p["id"] for p in mock.persona_list()}:
            raise HTTPException(404, f"No existe el personaje «{pid}».")
        p, pitch = mock.persona(pid), (await body(request)).get("pitch")
        hz = mock.voice_hz(pid)
        if isinstance(pitch, (int, float)):
            hz = BASE_HZ.get(p.get("gender", "f"), 200.0) * 2 ** (min(6.0, max(-6.0, pitch)) / 12)
        data, _ = tone_wav(f"Hola, soy {p.get('name', pid)}. Así suena mi voz cuando hablamos.", hz)
        return Response(data, media_type="audio/wav", headers=NO_STORE)

    @app.get("/api/people")
    async def people():
        return {"people": list(mock.people.values()), "active": mock.active}

    @app.post("/api/people")
    async def create_person(request: Request):
        name = str((await body(request)).get("name", "")).strip()
        if not name:
            raise HTTPException(400, "Falta el nombre")
        pid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "persona"
        if pid not in mock.people:
            mock.people[pid] = mock._person(pid, name)
            mock.memories[pid], mock.turns[pid] = [], []
        return mock.people[pid]

    @app.post("/api/people/{pid}/activate")
    async def activate(pid: str, request: Request):
        await body(request)
        person = person_or_404(pid)
        mock.active = pid
        await mock.broadcast({"type": "person", "person": person})
        return person

    @app.delete("/api/people/{pid}")
    async def delete_person(pid: str, request: Request):
        await body(request)
        person = person_or_404(pid)
        if person["is_guest"]:
            raise HTTPException(400, "El perfil de invitado no se puede borrar")
        del mock.people[pid], mock.memories[pid], mock.turns[pid]
        for key in [k for k in mock.relations if k[0] == pid]:
            del mock.relations[key]
        if mock.active == pid:
            mock.active = "invitado"
            await mock.broadcast({"type": "person", "person": mock.people["invitado"]})
        return {"ok": True}

    @app.get("/api/people/{pid}/memories")
    async def memories(pid: str):
        person_or_404(pid)
        return {"memories": mock.memories[pid]}

    @app.post("/api/people/{pid}/memories")
    async def add_memory(pid: str, request: Request):
        data = await body(request)
        person_or_404(pid)
        text = str(data.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "El recuerdo está vacío")
        memory = mock._add_memory(pid, text, str(data.get("category") or "otros"))
        await mock.broadcast({"type": "memory", "event": "added", "count": 1, "items": [memory]})
        return memory

    @app.patch("/api/people/{pid}/memories/{mid}")
    async def update_memory(pid: str, mid: str, request: Request):
        data = await body(request)
        person_or_404(pid)
        for memory in mock.memories[pid]:
            if memory["id"] == mid:
                memory.update(text=str(data.get("text", memory["text"])), updated_at=now_iso())
                await mock.broadcast({"type": "memory", "event": "updated", "count": 1, "items": [memory]})
                return memory
        raise HTTPException(404, "No encuentro ese recuerdo")

    @app.delete("/api/people/{pid}/memories/{mid}")
    async def delete_memory(pid: str, mid: str, request: Request):
        await body(request)
        person_or_404(pid)
        before = len(mock.memories[pid])
        mock.memories[pid] = [m for m in mock.memories[pid] if m["id"] != mid]
        if len(mock.memories[pid]) == before:
            raise HTTPException(404, "No encuentro ese recuerdo")
        mock.people[pid]["memory_count"] = len(mock.memories[pid])
        return {"ok": True}

    @app.get("/api/people/{pid}/turns")
    async def turns(pid: str, limit: int = 50):
        person_or_404(pid)
        return {"turns": mock.turns[pid][-limit:]}

    @app.get("/api/people/{pid}/history")
    async def history(pid: str, persona: str = "all", before: str = "", limit: int = 50):
        person_or_404(pid)
        if persona != "all" and persona not in {p["id"] for p in mock.persona_list()}:
            raise HTTPException(400, "No conozco a ese personaje")
        return mock.history(pid, persona, before, max(1, min(limit, 500)))

    @app.post("/api/people/{pid}/clear")
    async def clear(pid: str, request: Request):
        data = await body(request)
        person_or_404(pid)
        rng, persona, dry_run = data.get("range"), data.get("persona"), data.get("dry_run")
        if rng not in CLEAR_RANGES:
            raise HTTPException(400, "Ese periodo no existe")
        if persona != "all" and persona not in {p["id"] for p in mock.persona_list()}:
            raise HTTPException(400, "No conozco a ese personaje")
        if not isinstance(dry_run, bool):
            raise HTTPException(400, "Falta dry_run")
        if not dry_run and pid == mock.active:
            await mock.interrupt("clear")
        plan = mock.plan_clear(pid, rng, persona)
        result = {"range": rng, "persona": persona, "dry_run": dry_run, "turns": len(plan["turns"]),
                  "memories": len(plan["facts"]), "feelings_reset": plan["feelings"],
                  "person_deleted": plan["forget_all"]}
        if dry_run:
            return result
        mock.apply_clear(pid, plan)
        mock.log("clear", person=pid, **result)
        await mock.broadcast({"type": "memory", "event": "forgotten", "count": result["memories"], "items": []})
        if plan["forget_all"] and pid == mock.active and pid not in mock.people:
            mock.active = "invitado"
            await mock.broadcast({"type": "person", "person": mock.people["invitado"]})
        return result

    @app.post("/api/people/{pid}/forget")
    async def forget(pid: str, request: Request):
        data = await body(request)
        person_or_404(pid)
        text = str(data.get("text", "")).lower()
        token = data.get("confirm_token")
        if token:
            if mock.confirm_tokens.pop(token, None) != pid:
                raise HTTPException(400, "La confirmación caducó")
            count, turns_count = len(mock.memories[pid]), len(mock.turns[pid])
            mock.memories[pid], mock.turns[pid] = [], []
            for key in [k for k in mock.relations if k[0] == pid]:
                del mock.relations[key]
            mock.people[pid]["memory_count"] = 0
            await mock.broadcast({"type": "memory", "event": "forgotten", "count": count, "items": []})
            return {"handled": True, "scope": "all", "needs_confirmation": False, "confirm_token": None,
                    "forgotten_memories": count, "forgotten_turns": turns_count, "removed_turn_ids": [],
                    "spoken_reply": "Hecho. He olvidado todo lo que sabía de ti."}
        if "olvida" not in text:
            return {"handled": False, "scope": "none", "needs_confirmation": False, "confirm_token": None,
                    "forgotten_memories": 0, "forgotten_turns": 0, "removed_turn_ids": [], "spoken_reply": ""}
        if "todo" in text:
            token = uuid.uuid4().hex
            mock.confirm_tokens[token] = pid
            return {"handled": True, "scope": "all", "needs_confirmation": True, "confirm_token": token,
                    "forgotten_memories": 0, "forgotten_turns": 0, "removed_turn_ids": [],
                    "spoken_reply": "¿Seguro que quieres que olvide todo lo que sé de ti?"}
        words = {w for w in re.findall(r"\w{4,}", text) if w not in {"olvida", "olvidar", "sobre"}}
        keep = [m for m in mock.memories[pid] if not words & set(re.findall(r"\w{4,}", m["text"].lower()))]
        count = len(mock.memories[pid]) - len(keep)
        mock.memories[pid] = keep
        mock.people[pid]["memory_count"] = len(keep)
        if count:
            await mock.broadcast({"type": "memory", "event": "forgotten", "count": count, "items": []})
        return {"handled": True, "scope": "topic", "needs_confirmation": False, "confirm_token": None,
                "forgotten_memories": count, "forgotten_turns": 0, "removed_turn_ids": [],
                "spoken_reply": "Listo, ya lo he olvidado." if count else "No tenía nada guardado sobre eso."}

    @app.post("/api/people/{pid}/consolidate")
    async def consolidate(pid: str, request: Request):
        await body(request)
        person_or_404(pid)
        await asyncio.sleep(0.6)
        memory = mock._add_memory(pid, "Hoy ha conversado un rato por la tarde.", "rutina")
        await mock.broadcast({"type": "memory", "event": "added", "count": 1, "items": [memory]})
        return {"memories": [memory]}

    @app.get("/api/avatars")
    async def avatars():
        folder = WEB / "avatars"
        files = sorted(folder.glob("*.vrm")) if folder.is_dir() else []
        try:
            sidecar = json.loads((folder / "avatars.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sidecar = {}
        genders = {p["id"]: p.get("gender", "f") for p in mock.persona_list()}

        def entry(f: Path) -> dict:
            item = {"id": f.name, "url": f"/avatars/{f.name}", "label": f.stem, "kind": "vrm"}
            gender = (sidecar.get(f.name) or {}).get("gender") if isinstance(sidecar, dict) else None
            gender = gender or next((g for pid, g in genders.items() if f.stem.lower().startswith(pid)), None)
            return {**item, "gender": gender} if gender else item

        portraits = []
        for p in mock.persona_list():
            image = portrait(CHARACTERS / p["id"])
            if image is not None:
                portraits.append({"id": f"{p['id']}/{image.name}", "url": f"/characters/{p['id']}/{image.name}",
                                  "label": f"{p.get('name', p['id'])} (retrato)", "kind": "photo",
                                  "gender": p.get("gender", "f"), "persona": p["id"]})
        return {"avatars": portraits + [entry(f) for f in files]
                + [{"id": "procedural", "url": None, "label": "Procedural", "kind": "procedural"}]}

    @app.get("/api/voices")
    async def voices():
        return {"voices": [
            {"id": "es_MX-claude-high", "label": "Claude (México)", "language": "es-MX", "gender": "f",
             "installed": True},
            {"id": "es_ES-sharvard-medium", "label": "Sharvard (España)", "language": "es-ES", "installed": True},
            {"id": "es_MX-ald-medium", "label": "Ald (México)", "language": "es-MX", "gender": "m", "installed": True},
            {"id": "supertonic-2-es-f3", "label": "Supertonic 2 F3 (latina, suave y grave)", "language": "es-419",
             "gender": "f", "installed": True},
            {"id": "supertonic-2-es-m4", "label": "Supertonic 2 M4 (latino, serena)", "language": "es-419",
             "gender": "m", "installed": True},
            {"id": "supertonic-2-es-m2", "label": "Supertonic 2 M2 (latino, muy grave)", "language": "es-419",
             "gender": "m", "installed": True},
            {"id": "es_ES-davefx-medium", "label": "Davefx (España)", "language": "es-ES", "gender": "m",
             "installed": False},
            {"id": "es_AR-daniela-high", "label": "Daniela (Argentina)", "language": "es-AR", "gender": "f",
             "installed": False},
        ]}

    @app.post("/api/say")
    async def say(request: Request):
        text = str((await body(request)).get("text", "")).strip()
        if not text:
            raise HTTPException(400, "No hay nada que decir")
        await mock.interrupt("say")
        mock.start_turn(mock.run_turn(None, say=text, exchange=False))
        return {"ok": True}

    @app.post("/api/chat")
    async def chat(request: Request):
        text = str((await body(request)).get("text", "")).strip()
        await mock.interrupt("new_input")
        task = mock.start_turn(mock.run_turn(text))
        try:
            reply = await task
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
            reply = ""
        return {"reply": reply, "turn": mock.turn_id}

    @app.post("/api/interrupt")
    async def interrupt(request: Request):
        await body(request)
        await mock.interrupt("button")
        await mock.set_state("idle")
        return {"ok": True}

    @app.post("/api/display/calibrate")
    async def calibrate(request: Request):
        mock.calibrate = bool((await body(request)).get("on"))
        await mock.broadcast({"type": "display", "config": mock.cfg.data["display"], "calibrate": mock.calibrate})
        return {"ok": True}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        role = ws.query_params.get("role", "panel")
        mock.clients[ws] = role
        mock.log("ws_open", role=role)
        header: dict | None = None
        try:
            while True:
                frame = await ws.receive()
                if frame["type"] == "websocket.disconnect":
                    break
                if frame.get("bytes") is not None:
                    data = frame["bytes"]
                    if header is None:
                        mock.log("binary_without_header", role=role, bytes=len(data))
                        continue
                    announced, header = header, None
                    if announced.get("type") == "frame":
                        mock.on_frame(announced, data)
                    else:
                        await mock.on_utterance(announced, data)
                    continue
                msg = json.loads(frame.get("text") or "{}")
                if header is not None:
                    mock.log("header_without_binary", role=role, header=header)
                    header = None
                if msg.get("type") != "ping":
                    mock.log("ws_in", role=role, msg=msg)
                if msg.get("type") == "utterance" or (msg.get("type") == "frame" and int(msg.get("bytes") or 0) > 0):
                    header = msg
                else:
                    await mock.on_text_frame(ws, msg)
        except WebSocketDisconnect:
            pass
        finally:
            mock.clients.pop(ws, None)
            if ws in mock.cameras:
                await mock.set_camera(ws, False)
            mock.log("ws_close", role=role)

    @app.get("/")
    async def index():
        return FileResponse(WEB / "index.html", headers=NO_STORE)

    @app.get("/panel")
    async def panel():
        return FileResponse(WEB / "panel.html", headers=NO_STORE)

    @app.get("/characters/{path:path}")
    async def character_image(path: str):
        target = (CHARACTERS / path).resolve()
        if CHARACTERS not in target.parents or target.suffix.lower() not in PORTRAIT_SUFFIXES or not target.is_file():
            raise HTTPException(404, "No existe")
        return FileResponse(target, headers=NO_STORE)

    @app.get("/{path:path}")
    async def static(path: str):
        target = (WEB / path).resolve()
        if WEB not in target.parents or not target.is_file():
            raise HTTPException(404, "No existe")
        return FileResponse(target, headers=NO_STORE)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="jotahcron mock server for the web client")
    parser.add_argument("--port", type=int, default=8772)
    parser.add_argument("--log", help="append the JSON event log to this file")
    parser.add_argument("--dump", help="write every received utterance as a WAV file in this folder")
    parser.add_argument("--no-stt", action="store_true", help="report no STT provider")
    parser.add_argument("--no-tts", action="store_true", help="answer with speak_text instead of audio")
    parser.add_argument("--stt-load-s", type=float, default=0, help="report STT as loading for this many seconds")
    args = parser.parse_args()
    mock = Mock(args)
    mock.log("start", port=args.port, no_stt=args.no_stt, no_tts=args.no_tts)
    uvicorn.run(build_app(mock), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
