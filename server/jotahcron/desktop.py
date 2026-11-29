from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote_plus

from .text import fold, parse_confirmation

log = logging.getLogger(__name__)

JOTA_TITLE = "Holograma"


def is_jota_title(title: str) -> bool:
    return "holograma" in fold(title or "")

MAX_ACTIONS = 8
MAX_TEXT = 500
MAX_ELEMENTS = 80
CONFIRM_TIMEOUT_S = 60.0
MAX_ROUNDS = 3
AGENT_ELEMENTS = 45
PAINT_GRACE_S = 1.5
SCAN_TIMEOUT_S = 6.0
TERMINAL_CLASSES = ("CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass", "mintty", "VirtualConsoleClass")

ENTER_LINE = "Te dejo el escritorio. Dime qué hago, o di que quieres hablar conmigo para volver."
BACK_LINE = "Aquí estoy."
DONE_LINE = "Listo."
WORKING_LINE = "Voy."
STUCK_LINE = "Probé, pero no encuentro cómo hacerlo. ¿Me dices el botón o lo hacemos de otra forma?"
CANCEL_LINE = "Vale, no lo hago."
UNSUPPORTED_LINE = "Solo sé usar el ordenador en Windows."
NO_MODEL_LINE = "No puedo ver la pantalla: no tengo un modelo local que entienda imágenes."
FAILED_LINE = "No he podido hacerlo."
NOT_UNDERSTOOD_LINE = "No sé cómo hacer eso en la pantalla. Prueba con abre, haz clic en, escribe o presiona."
NO_TERMINAL_LINE = "No tengo una terminal delante, así que no escribo el comando. Pídeme que la abra."

SITES: dict[str, tuple[str, str]] = {
    "google": ("https://www.google.com/", "Google"),
    "youtube": ("https://www.youtube.com/", "YouTube"),
    "instagram": ("https://www.instagram.com/", "Instagram"),
    "historias de instagram": ("https://www.instagram.com/", "Instagram"),
    "las historias de instagram": ("https://www.instagram.com/", "Instagram"),
    "mis historias": ("https://www.instagram.com/", "Instagram"),
    "historias": ("https://www.instagram.com/", "Instagram"),
    "mensajes de instagram": ("https://www.instagram.com/direct/inbox/", "tus mensajes de Instagram"),
    "chats de instagram": ("https://www.instagram.com/direct/inbox/", "tus mensajes de Instagram"),
    "facebook": ("https://www.facebook.com/", "Facebook"),
    "mensajes de facebook": ("https://www.facebook.com/messages/", "tus mensajes de Facebook"),
    "messenger": ("https://www.facebook.com/messages/", "Messenger"),
    "whatsapp": ("https://web.whatsapp.com/", "WhatsApp"), "chats de whatsapp": ("https://web.whatsapp.com/", "WhatsApp"),
    "mis chats": ("https://web.whatsapp.com/", "WhatsApp"), "chats": ("https://web.whatsapp.com/", "WhatsApp"),
    "tiktok": ("https://www.tiktok.com/", "TikTok"), "twitter": ("https://x.com/", "X"), "x": ("https://x.com/", "X"),
    "gmail": ("https://mail.google.com/", "Gmail"), "correo": ("https://mail.google.com/", "Gmail"),
    "mi correo": ("https://mail.google.com/", "Gmail"), "linkedin": ("https://www.linkedin.com/", "LinkedIn"),
    "reddit": ("https://www.reddit.com/", "Reddit"), "netflix": ("https://www.netflix.com/", "Netflix"),
    "twitch": ("https://www.twitch.tv/", "Twitch"), "github": ("https://github.com/", "GitHub"),
    "mercado libre": ("https://www.mercadolibre.com.ar/", "Mercado Libre"),
    "google maps": ("https://www.google.com/maps", "Google Maps"), "maps": ("https://www.google.com/maps", "Google Maps"),
    "mapas": ("https://www.google.com/maps", "Google Maps"),
    "chatgpt": ("https://chatgpt.com/", "ChatGPT"), "claude": ("https://claude.ai/", "Claude"),
    "telegram": ("https://web.telegram.org/", "Telegram"), "discord": ("https://discord.com/app", "Discord"),
    "spotify": ("https://open.spotify.com/", "Spotify"), "drive": ("https://drive.google.com/", "Google Drive"),
    "google drive": ("https://drive.google.com/", "Google Drive"),
    "calendario": ("https://calendar.google.com/", "Google Calendar"),
}
SEARCHES = {"google": "https://www.google.com/search?q={}", "youtube": "https://www.youtube.com/results?search_query={}",
            "mercado libre": "https://listado.mercadolibre.com.ar/{}", "maps": "https://www.google.com/maps/search/{}",
            "google maps": "https://www.google.com/maps/search/{}", "wikipedia": "https://es.wikipedia.org/w/index.php?search={}",
            "tiktok": "https://www.tiktok.com/search?q={}", "x": "https://x.com/search?q={}",
            "twitter": "https://x.com/search?q={}", "reddit": "https://www.reddit.com/search/?q={}"}

APPS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "terminal": ("terminal", "la terminal", ("terminal", "windows terminal", "powershell")),
    "consola": ("terminal", "la terminal", ("terminal", "windows terminal", "powershell")),
    "powershell": ("powershell", "PowerShell", ("powershell",)),
    "cmd": ("cmd", "el símbolo del sistema", ("command prompt", "simbolo del sistema")),
    "simbolo del sistema": ("cmd", "el símbolo del sistema", ("command prompt", "simbolo del sistema")),
    "kali": ("kali", "Kali", ("kali",)), "kali linux": ("kali", "Kali", ("kali",)),
    "explorador": ("explorer", "el explorador", ("file explorer", "explorador")),
    "explorador de archivos": ("explorer", "el explorador", ("file explorer", "explorador")),
    "archivos": ("explorer", "el explorador", ("file explorer", "explorador")),
    "carpetas": ("explorer", "el explorador", ("file explorer", "explorador")),
    "navegador": ("chrome", "el navegador", ("google chrome", "edge", "firefox")),
    "chrome": ("chrome", "Chrome", ("google chrome",)), "google chrome": ("chrome", "Chrome", ("google chrome",)),
    "google": ("chrome", "Chrome", ("google chrome",)),
    "edge": ("edge", "Edge", ("edge",)), "firefox": ("firefox", "Firefox", ("firefox",)),
    "bloc de notas": ("notepad", "el bloc de notas", ("notepad", "bloc de notas")),
    "notepad": ("notepad", "el bloc de notas", ("notepad", "bloc de notas")),
    "calculadora": ("calc", "la calculadora", ("calculator", "calculadora")),
    "configuracion": ("settings", "la configuración", ("settings", "configuracion")),
    "ajustes": ("settings", "la configuración", ("settings", "configuracion")),
    "administrador de tareas": ("taskmgr", "el administrador de tareas", ("task manager",)),
    "paint": ("paint", "Paint", ("paint",)), "teams": ("teams", "Teams", ("teams",)),
    "vs code": ("code", "VS Code", ("visual studio code",)), "vscode": ("code", "VS Code", ("visual studio code",)),
    "visual studio code": ("code", "VS Code", ("visual studio code",)),
}

_LEAD = r"^(?:(?:oye|jota|ahora|bueno|vale|ok|okay|y|luego|despues|entonces|por favor|porfa|puedes|podrias)\s+)*"
_OPEN = r"(?:abre|abreme|abrime|abri|abrir|abrime|lanza|inicia|arranca|ejecuta|open|launch)"
_ART = r"(?:(?:el|la|los|las|un|una|mi|me|tu) )?"
_APP_NAMES = "|".join(sorted((re.escape(k) for k in {**APPS, **SITES}), key=len, reverse=True))
_CLICK = (r"(?:(?:haz|has|hace|hacer|da|dale|dame|da un)\s+)?(?P<double>doble\s+)?(?:clic|click|clik|clip|cli)"
          r"(?P<right>\s+derecho)?(?:\s+(?:en|a|sobre|al|encima de))\s+")
_ENTER = [re.compile(p) for p in (
    r"\b(?:muestrame|ensename|dejame ver|ve|vamos|llevame|pasa|quiero ver|ir) (?:a |al )?(?:el |mi )?escritorio\b",
    r"\b(?:controla|maneja|usa|manejar|controlar|usar|mueve|move) (?:mi|el|la|tu) (?:pc|compu|computador|computadora"
    r"|ordenador|equipo|laptop|portatil|mouse|raton|puntero|pantalla)\b",
    r"\btoma(?:r)? (?:el )?control\b",
    r"\b" + _OPEN + r" " + _ART + r"(?:" + _APP_NAMES + r"|programa|aplicacion|app)\b",
    r"(?:^|\b)" + _CLICK,
    r"\b(?:mira|revisa|lee|describe|describeme) (?:mi|la) pantalla\b",
    r"\bque (?:hay|ves|tengo|sale|aparece) en (?:mi|la) pantalla\b",
    r"\bopen (?:the )?(?:terminal|desktop)\b",
    r"^(?:busca|buscame|googlea) .+ en (?:google|internet|la web|youtube|mercado ?libre|maps|google maps|wikipedia"
    r"|tiktok|twitter|reddit)$",
    r"\b(?:entra|entrar|ve|vete|anda|ir) (?:a|en) " + _ART + r"(?:" + "|".join(re.escape(k) for k in SITES) + r")$",
    r"^(?:pon|ponme) " + _ART + r"(?:" + "|".join(re.escape(k) for k in SITES) + r")$",
    r"\b(?:cambia|cambiate|pasa|pasate) (?:a|al) " + _ART + r"(?:ventana de )?(?:" + _APP_NAMES + r")\b",
)]
_BACK = [re.compile(p) for p in (
    r"\b(?:quiero|queria|vamos a|volvamos a|podemos|quiero volver a) (?:hablar|conversar|charlar)\b",
    r"\bhablemos\b",
    r"^(?:(?:oye|jota|ya)\s+)*(?:vuelve|volve|regresa|ven|veni|aparece|muestrate)(?: (?:aqui|aca|conmigo|jota|ya"
    r"|por favor))*$",
    r"\b(?:vuelve|volve|regresa|ven|veni) (?:conmigo|a hablar|a la pantalla)\b",
    r"\b(?:sal|salte|salir|cierra) del escritorio\b",
    r"\b(?:deja|suelta|dejá) (?:el|mi) (?:pc|ordenador|computador|computadora|equipo|control)\b",
    r"^(?:ya )?(?:termine|terminamos|eso es todo|ya esta)$",
)]
_DESCRIBE = re.compile(r"\b(?:que (?:hay|ves|tengo|sale|aparece|dice)|describe|describeme|lee|leeme|mira) (?:en )?"
                       r"(?:la|mi|esta) (?:pantalla|ventana)\b")
_STOP = {"el", "la", "los", "las", "un", "una", "de", "del", "en", "a", "al", "mi", "tu", "boton", "icono", "enlace",
         "pestana", "opcion", "menu", "que", "dice", "llamado", "llamada", "favor", "jota", "porfa", "ahi",
         "aqui", "aca", "the", "button", "icon", "link", "tab"}
_KEY_WORDS = {"control": "ctrl", "ctrl": "ctrl", "alt": "alt", "shift": "shift", "mayus": "shift", "mayusculas": "shift",
              "windows": "win", "win": "win", "inicio": "home", "enter": "enter", "intro": "enter", "entrar": "enter",
              "escape": "esc", "esc": "esc", "tab": "tab", "tabulador": "tab", "borrar": "backspace",
              "retroceso": "backspace", "backspace": "backspace", "suprimir": "delete", "supr": "delete",
              "delete": "delete", "espacio": "space", "space": "space", "arriba": "up", "abajo": "down",
              "izquierda": "left", "derecha": "right", "fin": "end", "home": "home", "end": "end"}


_COMMANDS = ("rm", "erase", "rmdir", "format", "diskpart", "shutdown", "reboot", "poweroff", "restart-computer",
             "stop-computer", "remove-item", "clear-content", "mkfs", "fdisk", "parted", "wipefs", "shred", "taskkill",
             "pkill", "killall", "chmod", "chown", "sudo", "runas", "cipher", "bcdedit", "vssadmin", "regedit",
             "net user", "set-executionpolicy", "uninstall", "winget", "choco", "apt", "apt-get", "pip uninstall",
             "git push", "git reset", "git clean", "truncate", "curl", "wget", "invoke-webrequest", "iwr", "iex",
             "ncat", "nmap", "msfconsole", "hydra", "sqlmap")
_SHORT = ("del", "rd", "dd", "su", "reg", "nc", "kill", "halt", "drop")
_VERBS = ("borra", "borrar", "borrame", "elimina", "eliminar", "eliminame", "formatea", "formatear", "apaga", "apagar",
          "reinicia", "reiniciar", "desinstala", "desinstalar", "instala", "instalar", "vacia", "vaciar", "cierra",
          "cerrar", "envia", "enviar", "manda", "mandar", "publica", "publicar", "compra", "comprar", "paga", "pagar",
          "sobrescribe", "sobrescribir")


def _words_re(items: tuple[str, ...]) -> str:
    return r"(?<![\w-])(?:" + "|".join(re.escape(i) for i in items) + r")(?![\w-])"


_RUN_DANGER = re.compile(_words_re(_COMMANDS + _SHORT) + r"|>\s*/dev/|:\(\)\s*\{")
_TYPE_DANGER = re.compile(_words_re(_COMMANDS) + r"|>\s*/dev/|:\(\)\s*\{")
_SPOKEN_DANGER = re.compile(_words_re(_VERBS + _COMMANDS))
_DANGER_KEYS = {"delete", "shift+delete", "alt+f4", "ctrl+shift+delete", "ctrl+w", "ctrl+q", "win+l"}


def _norm(text: str) -> str:
    folded = fold(text or "")
    return " ".join(re.sub(r"[¿?¡!.,;:…\"'«»()]+", " ", folded).split())


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text or ""))


def wants_desktop(text: str) -> bool:
    norm = _norm(text)
    return bool(norm) and any(p.search(norm) for p in _ENTER)


def is_name_only(text: str) -> bool:
    words = _tokens(text)
    return bool(words) and len(words) <= 3 and any(w in ("jota", "jotah", "yota") for w in words) and all(
        w in ("jota", "jotah", "yota", "oye", "hola", "hey", "che", "ey", "estas", "ahi") for w in words)


def wants_back(text: str) -> bool:
    norm = _norm(text)
    return bool(norm) and any(p.search(norm) for p in _BACK)


def is_pure_enter(text: str) -> bool:
    norm = re.sub(_LEAD, "", _norm(text))
    return bool(re.search(r"\bescritorio$|\bcontrol(?: de (?:mi|la|el) \w+)?$|^(?:controla|maneja|usa|controlar|usar"
                          r"|manejar|mueve) (?:mi|el|la|tu) \w+$", norm))


def parse_keys(text: str) -> str | None:
    parts = []
    for token in _tokens(text):
        if token in ("y", "mas", "la", "el", "tecla", "teclas", "boton", "a", "al", "con"):
            continue
        if token in _KEY_WORDS:
            parts.append(_KEY_WORDS[token])
        elif re.fullmatch(r"f(?:[1-9]|1[0-2])", token) or (len(token) == 1 and token.isalnum()):
            parts.append(token)
        else:
            return None
    return "+".join(parts) if parts else None


_SYNONYMS = [set(group.split()) for group in (
    "cero zero", "uno un one um", "dos two dois", "tres three", "cuatro four quatro", "cinco five",
    "seis six", "siete seven sete", "ocho eight oito", "nueve nine nove", "mas plus mais suma sumar",
    "menos minus resta restar", "por multiplicar multiply multiplicado times", "dividido dividir divide entre",
    "igual equals igual", "aceptar ok okay accept", "cancelar cancel", "cerrar close fechar", "guardar save salvar",
    "abrir open", "siguiente next proximo", "atras back voltar anterior", "buscar search pesquisar busqueda",
    "nuevo new novo nueva", "archivo file arquivo", "editar edit", "ver view exibir", "ayuda help ajuda",
    "configuracion settings ajustes configuracoes", "minimizar minimize", "maximizar maximize", "enviar send",
    "copiar copy", "pegar paste colar", "borrar clear delete limpar eliminar", "inicio start home",
    "escritorio desktop", "volumen volume", "red network wifi", "reloj clock hora", "papelera recycle",
    "pantalla screen", "descargas downloads", "documentos documents", "imagenes pictures", "musica music",
    "si yes sim", "no not nao", "recargar reload refresh", "pestana tab aba", "ventana window janela")]


def _variants(token: str) -> set[str]:
    found = {token}
    for group in _SYNONYMS:
        if token in group:
            found |= group
    return found


def match_element(query: str, elements: list[dict]) -> dict | None:
    wanted = [t for t in _tokens(query) if t not in _STOP]
    if not wanted:
        return None
    best, best_score = None, 0.0
    for element in elements:
        name = _tokens(element.get("n", ""))
        if not name:
            continue
        hits = sum(1 for t in wanted if any(v in name or (len(v) >= 4 and any(n.startswith(v) or v.startswith(n)
                                                                              and len(n) >= 4 for n in name))
                                            for v in _variants(t)))
        if hits < len(wanted):
            continue
        score = hits * 10 - (len(name) - hits) * 0.5 + (2 if element.get("w") == "window" else 0)
        if len(name) == len(wanted) or " ".join(wanted) == " ".join(name):
            score += 20
        if score > best_score:
            best, best_score = element, score
    return best


def _strip_lead(raw: str) -> str:
    raw = raw.strip()
    while True:
        cut = re.sub(r"^(?:oye|jota|ahora|bueno|vale|ok|okay|y|luego|despu[eé]s|entonces|por favor|porfa)\b[\s,]*",
                     "", raw, flags=re.I)
        if cut == raw:
            break
        raw = cut
    return re.sub(r"(?:[\s,]+por favor)?[.。!]?$", "", raw).strip()


_SPLIT = re.compile(r"[\s,]+(?:y|luego|despu[eé]s)\s+(?:(?:luego|despu[eé]s)\s+)?(?=(?:abr|escrib|tecle|presion|puls|apriet"
                    r"|haz|has|dale|da |ejecut|corr|cierr|baj|sub|cambi|ve |pas|toc|selecciona|minimiza|maximiza"
                    r"|doble|clic|click|busc)\w*)", re.I)


def parse_command(text: str) -> list[dict] | None:
    pieces = [p for p in _SPLIT.split(text or "") if p and p.strip()]
    actions: list[dict] = []
    for piece in pieces:
        step = _parse_one(piece)
        if step is None:
            return None
        if actions and actions[-1]["do"] == "open":
            actions.append({"do": "wait", "seconds": 1.5})
        actions.extend(step)
    return actions[:MAX_ACTIONS] or None


def _parse_one(piece: str) -> list[dict] | None:
    raw = _strip_lead(piece)
    norm = re.sub(_LEAD, "", _norm(raw))
    if not norm:
        return None
    if _DESCRIBE.search(norm):
        return [{"do": "describe"}]
    match = re.fullmatch(r"(?:" + _OPEN + r"|entra a|entra en|ve a|vete a|anda a|ir a|pon|ponme) " + _ART + r"(.+?)"
                         r"(?: en (?:el )?(?:navegador|chrome|internet))?", norm)
    if match and match.group(1) in SITES:
        url, label = SITES[match.group(1)]
        return [{"do": "url", "url": url, "label": f"Abro {label}."}]
    if re.fullmatch(r"(?:muestra|muestrame|ensename|ve|vete|ir|pasa|vamos)(?: a| al)? (?:el |mi )?escritorio", norm):
        return [{"do": "key", "keys": "win+d"}]
    if re.fullmatch(r"(?:baja|bajale|bajá|desplazate|scroll|mas)(?: (?:hacia |para )?abajo)?(?: (?:un poco|mas))?",
                    norm) or norm in ("abajo", "hacia abajo"):
        return [{"do": "scroll", "amount": -5}]
    if re.fullmatch(r"(?:sube|subele|subí|desplazate|scroll|mas)(?: (?:hacia |para )?arriba)?(?: (?:un poco|mas))?",
                    norm) or norm in ("arriba", "hacia arriba"):
        return [{"do": "scroll", "amount": 5}]
    if re.fullmatch(r"minimiza(?:la|lo)?(?: (?:la|esta) ventana)?", norm):
        return [{"do": "key", "keys": "win+down"}, {"do": "key", "keys": "win+down"}]
    if re.fullmatch(r"maximiza(?:la|lo)?(?: (?:la|esta) ventana)?", norm):
        return [{"do": "key", "keys": "win+up"}]
    match = re.match(r"^(?:escrib[eií]|escrib[ií]me|teclea|tipea|pon(?:e|é)? el texto|escribe el texto)\s+(.+)$", raw,
                     re.I | re.S)
    if match:
        body, enter = match.group(1), False
        tail = re.search(r"[\s,]+y\s+(?:dale|presiona|pulsa|aprieta|toca)\s+(?:a\s+)?(?:enter|intro)\s*$", body, re.I)
        if tail:
            body, enter = body[:tail.start()], True
        body = re.sub(r"^(?:lo siguiente|esto)\s*:?\s*", "", body.strip(), flags=re.I).strip().strip("«»\"")
        if not body:
            return None
        return [{"do": "type", "text": body[:MAX_TEXT]}] + ([{"do": "key", "keys": "enter"}] if enter else [])
    match = re.match(r"^(?:busc[aá]|b[uú]scame|googlea|search)\s+(.+?)(?:\s+en\s+(google|internet|la web|el navegador"
                     r"|chrome|youtube|mercado ?libre|maps|google maps|wikipedia|tiktok|x|twitter|reddit))?$", raw,
                     re.I | re.S)
    if match and not re.match(r"^(?:el|la) (?:boton|icono|ventana)\b", _norm(match.group(1))):
        site = _norm(match.group(2) or "google").replace("mercadolibre", "mercado libre")
        template = SEARCHES.get(site, SEARCHES["google"])
        return [{"do": "url", "url": template.format(quote_plus(match.group(1).strip()[:200])),
                 "label": f"Busco {match.group(1).strip()[:80]}."}]
    match = re.match(r"^(?:ejecut[aá]|corr[eé]|lanz[aá]|pon[eé]?)\s+(?:el\s+)?comando\s+(.+)$", raw, re.I | re.S)
    if match:
        return [{"do": "run", "command": match.group(1).strip()[:MAX_TEXT]}]
    match = re.fullmatch(r"(?:presiona|pulsa|aprieta|oprime|dale a|dale|toca|usa)(?: (?:la|las) teclas?)? (.+)", norm)
    if match:
        keys = parse_keys(match.group(1))
        if keys:
            return [{"do": "key", "keys": keys}]
        return [{"do": "click", "target": match.group(1), "button": "left", "double": False}]
    match = re.fullmatch(_CLICK + r"(.+)", norm)
    if match:
        return [{"do": "click", "target": match.group(match.lastindex), "button": "right" if match.group("right")
                 else "left", "double": bool(match.group("double"))}]
    match = re.fullmatch(r"(?:toca|selecciona|elige|entra (?:a|en)|pincha(?: en)?) (.+)", norm)
    if match:
        return [{"do": "click", "target": match.group(1), "button": "left", "double": False}]
    match = re.fullmatch(r"(?:cierra|cerra) (?:la ventana(?: de)? |el |la )?(.+)", norm)
    if match:
        target = match.group(1)
        return [{"do": "close", "target": "" if target in ("esto", "eso", "ventana", "esta ventana", "la ventana")
                 else target}]
    if norm in ("cierra", "cierrala", "cierralo", "cierra la ventana", "cierra esta ventana"):
        return [{"do": "close", "target": ""}]
    match = re.fullmatch(r"(?:cambia|cambiate|pasa|ve|vete|anda|ir|pon|muestrame|muestra|trae)(?: a| al)? "
                         r"(?:la ventana de |la ventana del |el |la )?(.+)", norm)
    if match:
        return [{"do": "focus", "target": match.group(1)}]
    match = re.fullmatch(_OPEN + r" " + _ART + r"(.+)", norm)
    if match:
        return [{"do": "open", "app": match.group(1)}]
    return None


def risky(action: dict) -> bool:
    kind = action.get("do")
    if kind == "close":
        return True
    if kind == "run":
        return bool(_RUN_DANGER.search(fold(str(action.get("command") or ""))))
    if kind == "type":
        return bool(_TYPE_DANGER.search(fold(str(action.get("text") or ""))))
    if kind == "key":
        return str(action.get("keys") or "").lower().replace(" ", "") in _DANGER_KEYS
    return False


def describe_action(action: dict) -> str:
    kind = action["do"]
    if kind == "close":
        return f"cerrar {action['target']}" if action.get("target") else "cerrar la ventana que tienes delante"
    if kind == "run":
        return f"ejecutar el comando {action['command']}"
    if kind == "type":
        return f"escribir {action['text']}"
    if kind == "key":
        return f"pulsar {action['keys']}"
    if kind == "click":
        return f"hacer clic en {action.get('target') or action.get('label') or 'eso'}"
    if kind == "open":
        return f"abrir {action['app']}"
    if kind == "focus":
        return f"traer delante {action['target']}"
    if kind == "scroll":
        return "desplazar"
    if kind == "wait":
        return "esperar"
    if kind == "url":
        return f"abrir {action['url']}"
    return "hacer eso"


def clean_actions(raw: Any, elements: list[dict]) -> list[dict]:
    actions: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("do") or "").strip().lower()
        if kind == "open" and str(item.get("app") or "").strip():
            actions.append({"do": "open", "app": _norm(str(item["app"]))[:60]})
        elif kind == "click":
            try:
                index = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(elements):
                element = elements[index]
                actions.append({"do": "click", "x": element["x"], "y": element["y"], "label": element.get("n", ""),
                                "button": "right" if item.get("button") == "right" else "left",
                                "double": bool(item.get("double"))})
        elif kind == "type" and str(item.get("text") or ""):
            actions.append({"do": "type", "text": str(item["text"])[:MAX_TEXT]})
        elif kind == "run" and str(item.get("command") or "").strip():
            actions.append({"do": "run", "command": str(item["command"]).strip()[:MAX_TEXT]})
        elif kind == "key" and str(item.get("keys") or "").strip():
            actions.append({"do": "key", "keys": str(item["keys"]).strip().lower().replace(" ", "")[:40]})
        elif kind == "close":
            actions.append({"do": "close", "target": _norm(str(item.get("target") or ""))[:60]})
        elif kind == "focus" and str(item.get("target") or "").strip():
            actions.append({"do": "focus", "target": _norm(str(item["target"]))[:60]})
        elif kind == "scroll":
            try:
                amount = int(item.get("amount") or 0)
            except (TypeError, ValueError):
                continue
            if amount:
                actions.append({"do": "scroll", "amount": max(-20, min(20, amount))})
        elif kind == "wait":
            try:
                seconds = float(item.get("seconds") or 1)
            except (TypeError, ValueError):
                seconds = 1.0
            actions.append({"do": "wait", "seconds": max(0.2, min(5.0, seconds))})
        if len(actions) >= MAX_ACTIONS:
            break
    return actions


def encode_png(rgb: Any) -> bytes:
    import numpy as np

    height, width = rgb.shape[:2]
    rows = np.empty((height, width * 3 + 1), dtype=np.uint8)
    rows[:, 0] = 0
    rows[:, 1:] = rgb.reshape(height, width * 3)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6))
            + chunk(b"IEND", b""))


def shrink(bgra: Any, max_side: int) -> Any:
    import numpy as np

    height, width = bgra.shape[:2]
    scale = min(1.0, max_side / max(width, height))
    ys = (np.arange(max(1, int(height * scale))) / scale).astype(np.int64)
    xs = (np.arange(max(1, int(width * scale))) / scale).astype(np.int64)
    return np.ascontiguousarray(bgra[ys][:, xs][:, :, 2::-1])


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string"},
        "done": {"type": "boolean"},
        "risky": {"type": "boolean"},
        "actions": {"type": "array", "items": {"type": "object", "properties": {
            "do": {"type": "string", "enum": ["open", "click", "type", "run", "key", "scroll", "focus", "close",
                                              "wait"]},
            "app": {"type": "string"}, "id": {"type": "integer"}, "button": {"type": "string"},
            "double": {"type": "boolean"}, "text": {"type": "string"}, "command": {"type": "string"},
            "keys": {"type": "string"}, "target": {"type": "string"}, "amount": {"type": "integer"},
            "seconds": {"type": "number"}}, "required": ["do"]}},
    },
    "required": ["say", "done", "risky", "actions"],
}

PICK_SCHEMA = {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}

PLAN_SYSTEM = (
    "Eres Jota y manejas el ordenador Windows de la persona porque te lo pide. Recibes la orden hablada, la ventana "
    "que tiene delante, las ventanas abiertas y una lista numerada de lo que se puede pulsar en pantalla (los nombres "
    "pueden estar en inglés). Trabajas en pasos: miras el estado, actúas, y en la siguiente vuelta ves el resultado. "
    "Piensa qué quiere de verdad la persona. Contesta solo con JSON: {\"say\": frase muy corta en español, \"done\": "
    "true si la orden ya está cumplida en el estado actual, \"risky\": true o false, \"actions\": las siguientes "
    "acciones}. Si ya está cumplida, actions vacía y en say di qué hiciste. Si algo falló, prueba otro camino; nunca repitas una acción que ya hiciste. Acciones: {\"do\":\"click\",\"id\":número de la lista,\"button\":\"left\" o \"right\","
    "\"double\":false}; {\"do\":\"open\",\"app\":nombre} abre una aplicación; {\"do\":\"focus\",\"target\":título} "
    "trae delante una ventana abierta; {\"do\":\"type\",\"text\":t} escribe donde está el cursor; {\"do\":\"key\","
    "\"keys\":\"ctrl+l\"}; {\"do\":\"run\",\"command\":c} escribe un comando en la terminal de delante y pulsa Enter; "
    "{\"do\":\"scroll\",\"amount\":n} negativo baja; {\"do\":\"close\",\"target\":título o vacío}; {\"do\":\"wait\","
    "\"seconds\":n}. Pon risky en true si algo borra, cierra, apaga, instala, cambia la configuración, envía, publica, "
    "compra o necesita administrador. Nunca escribas contraseñas ni datos de pago. Si no se puede, deja actions vacía y "
    f"explícalo en say. Como mucho {MAX_ACTIONS} acciones."
)

DESCRIBE_SYSTEM = ("Describe en español, en una o dos frases cortas para decir en voz alta, lo importante de esta captura "
                   "de pantalla y responde a lo que te preguntan. No leas datos personales, contraseñas ni números de "
                   "tarjetas.")


_CLASSES = {"terminal": ("CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass"), "notepad": ("Notepad",),
            "explorer": ("CabinetWClass",), "powershell": ("CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass"),
            "cmd": ("ConsoleWindowClass",)}


class Missing(str):
    action: dict | None = None


def _missing(text: str, action: dict) -> Missing:
    line = Missing(text)
    line.action = action
    return line


@dataclass
class Pending:
    actions: list[dict]
    say: str
    at: float = field(default_factory=time.monotonic)


class Windows:
    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes, self.wt = ctypes, wintypes
        self.user32, self.gdi32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32")
        self.dwmapi = ctypes.WinDLL("dwmapi")
        self.user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_int, wintypes.UINT]
        self.user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
        self.user32.VkKeyScanW.restype = ctypes.c_short
        self.user32.SetWindowRgn.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
        self.user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.gdi32.CreateEllipticRgn.restype = ctypes.c_void_p
        self.gdi32.CreateRectRgn.restype = ctypes.c_void_p
        self.dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        with_handles = {"GetDC": ([wintypes.HWND], ctypes.c_void_p),
                        "ReleaseDC": ([wintypes.HWND, ctypes.c_void_p], ctypes.c_int),
                        "GetForegroundWindow": ([], wintypes.HWND),
                        "ShowWindow": ([wintypes.HWND, ctypes.c_int], wintypes.BOOL),
                        "SwitchToThisWindow": ([wintypes.HWND, wintypes.BOOL], None),
                        "GetWindowTextW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
                        "GetClassNameW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
                        "IsWindow": ([wintypes.HWND], wintypes.BOOL),
                        "IsWindowVisible": ([wintypes.HWND], wintypes.BOOL),
                        "IsIconic": ([wintypes.HWND], wintypes.BOOL),
                        "SetForegroundWindow": ([wintypes.HWND], wintypes.BOOL),
                        "GetWindow": ([wintypes.HWND, wintypes.UINT], wintypes.HWND),
                        "PostMessageW": ([wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM],
                                         wintypes.BOOL),
                        "GetCursorPos": ([ctypes.POINTER(wintypes.POINT)], wintypes.BOOL)}
        for name, (args, res) in with_handles.items():
            fn = getattr(self.user32, name)
            fn.argtypes, fn.restype = args, res
        for name, args, res in (("CreateCompatibleDC", [ctypes.c_void_p], ctypes.c_void_p),
                                ("CreateCompatibleBitmap", [ctypes.c_void_p, ctypes.c_int, ctypes.c_int],
                                 ctypes.c_void_p),
                                ("SelectObject", [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_void_p),
                                ("BitBlt", [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p, ctypes.c_int,
                                                                                     ctypes.c_int, wintypes.DWORD],
                                 wintypes.BOOL),
                                ("GetDIBits", [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                                               ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT], ctypes.c_int),
                                ("DeleteObject", [ctypes.c_void_p], wintypes.BOOL),
                                ("DeleteDC", [ctypes.c_void_p], wintypes.BOOL)):
            fn = getattr(self.gdi32, name)
            fn.argtypes, fn.restype = args, res
        try:
            self.user32.SetProcessDPIAware()
        except Exception:
            pass
        ulong_ptr = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

        class UNION(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", UNION)]

        self.INPUT, self.MOUSEINPUT, self.KEYBDINPUT = INPUT, MOUSEINPUT, KEYBDINPUT
        self.hidden: list[int] = []
        console = ctypes.WinDLL("kernel32").GetConsoleWindow
        console.restype = wintypes.HWND
        self.own_console = console()

    def _send(self, items: list) -> None:
        array = (self.INPUT * len(items))(*items)
        self.user32.SendInput(len(items), array, self.ctypes.sizeof(self.INPUT))

    def _key(self, vk: int = 0, scan: int = 0, flags: int = 0) -> Any:
        item = self.INPUT(type=1)
        item.u.ki = self.KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        return item

    def _mouse(self, flags: int, data: int = 0) -> Any:
        item = self.INPUT(type=0)
        item.u.mi = self.MOUSEINPUT(dx=0, dy=0, mouseData=data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=0)
        return item

    def _text_of(self, hwnd: Any, getter: Any) -> str:
        buffer = self.ctypes.create_unicode_buffer(256)
        getter(hwnd, buffer, 256)
        return buffer.value

    def jota_windows(self) -> list[int]:
        found: list[int] = []
        proc = self.ctypes.WINFUNCTYPE(self.wt.BOOL, self.wt.HWND, self.wt.LPARAM)

        def visit(hwnd: Any, _: Any) -> bool:
            if (is_jota_title(self._text_of(hwnd, self.user32.GetWindowTextW))
                    and self._text_of(hwnd, self.user32.GetClassNameW).startswith("Chrome_WidgetWin")):
                found.append(hwnd)
            return True

        self.user32.EnumWindows(proc(visit), 0)
        return found

    def hide_jota(self) -> None:
        self.hidden = self.jota_windows() or self.hidden
        for hwnd in self.hidden:
            self.user32.ShowWindow(hwnd, 6)

    def show_jota(self) -> None:
        for hwnd in self.hidden or self.jota_windows():
            if self.user32.IsWindow(hwnd):
                self.user32.ShowWindow(hwnd, 9)
                self.user32.SwitchToThisWindow(hwnd, True)
        self.hidden = []

    def badge(self, dock: bool, look: dict) -> list[dict]:
        shapes = []
        work = self.wt.RECT()
        self.user32.SystemParametersInfoW(48, 0, self.ctypes.byref(work), 0)
        for hwnd in self.jota_windows():
            rect = self.wt.RECT()
            self.user32.GetWindowRect(hwnd, self.ctypes.byref(rect))
            width, height = rect.right - rect.left, rect.bottom - rect.top
            if width <= 0 or height <= 0:
                continue
            talk = look["size"] * height
            if dock:
                same = (rect.left, rect.top, rect.right) == (work.left, work.top, work.right)
                gap = max(0, rect.bottom - work.bottom) if same else 0
                size = look["dock_size"]
                cx, cy = width - look["dock_margin"] - size / 2, height - gap - look["dock_margin"] - size / 2
            else:
                size, cx, cy = talk, width / 2, look["center_y"] * height
            shapes.append({"hwnd": hwnd, "cx": cx, "cy": cy, "size": size, "width": width, "height": height,
                           "scale": size / talk})
        return shapes

    def clip(self, hwnd: int, cx: float, cy: float, size: float) -> None:
        half = size / 2
        region = self.gdi32.CreateEllipticRgn(int(cx - half), int(cy - half), int(cx + half) + 1, int(cy + half) + 1)
        self.user32.SetWindowRgn(hwnd, region, True)
        self.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def conceal(self, hwnd: int) -> None:
        self.user32.SetWindowRgn(hwnd, self.gdi32.CreateRectRgn(0, 0, 1, 1), True)

    def keep_on_top(self, hwnds: set) -> None:
        for hwnd in hwnds:
            if not self.user32.IsWindow(hwnd):
                continue
            if self.user32.IsIconic(hwnd):
                self.user32.ShowWindow(hwnd, 4)
            self.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def unclip(self) -> None:
        for hwnd in self.jota_windows():
            self.user32.SetWindowRgn(hwnd, None, True)
            self.user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def focus_jota(self) -> None:
        for hwnd in self.jota_windows():
            if self.user32.IsIconic(hwnd):
                self.user32.ShowWindow(hwnd, 9)
            self.user32.SwitchToThisWindow(hwnd, True)

    def focus_other(self) -> None:
        others = self.windows()
        if others:
            self.focus(others[0][0])

    def screen_size(self) -> tuple[int, int]:
        return self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)

    def capture(self, max_side: int) -> bytes:
        import numpy as np

        width, height = self.screen_size()
        screen = self.user32.GetDC(None)
        memory = self.gdi32.CreateCompatibleDC(screen)
        bitmap = self.gdi32.CreateCompatibleBitmap(screen, width, height)
        buffer = self.ctypes.create_string_buffer(width * height * 4)
        try:
            self.gdi32.SelectObject(memory, bitmap)
            self.gdi32.BitBlt(memory, 0, 0, width, height, screen, 0, 0, 0x00CC0020 | 0x40000000)
            header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0) + b"\0" * 4
            info = self.ctypes.create_string_buffer(header, len(header))
            self.gdi32.GetDIBits(memory, bitmap, 0, height, buffer, info, 0)
            pixels = np.frombuffer(buffer, dtype=np.uint8).reshape(height, width, 4)
            png = encode_png(shrink(pixels, max_side))
            pixels = None
            return png
        finally:
            self.ctypes.memset(buffer, 0, len(buffer))
            self.gdi32.DeleteObject(bitmap)
            self.gdi32.DeleteDC(memory)
            self.user32.ReleaseDC(None, screen)

    def scroll(self, amount: int) -> None:
        self._send([self._mouse(0x800, amount * 120)])

    def type_text(self, text: str) -> None:
        for char in text:
            if char == "\n":
                self.keys("enter")
                continue
            scan = self.user32.VkKeyScanW(char) if len(char.encode("utf-16-le")) == 2 else -1
            if scan not in (-1, 0xFFFF) and not scan & 0x600 and char.isascii():
                vk, shift = scan & 0xFF, bool(scan & 0x100)
                items = ([self._key(0x10)] if shift else []) + [self._key(vk), self._key(vk, flags=0x2)]
                self._send(items + ([self._key(0x10, flags=0x2)] if shift else []))
                time.sleep(0.004)
                continue
            encoded = char.encode("utf-16-le")
            for index in range(0, len(encoded), 2):
                unit = int.from_bytes(encoded[index:index + 2], "little")
                self._send([self._key(scan=unit, flags=0x4), self._key(scan=unit, flags=0x4 | 0x2)])
            time.sleep(0.004)

    def keys(self, combo: str) -> None:
        codes = [vk for vk in (_vk(part) for part in combo.replace(" ", "").split("+") if part) if vk]
        if not codes:
            raise ValueError(f"tecla desconocida: {combo}")
        flags = [0x1 if vk in _EXTENDED else 0 for vk in codes]
        self._send([self._key(vk, flags=f) for vk, f in zip(codes, flags)]
                   + [self._key(vk, flags=f | 0x2) for vk, f in reversed(list(zip(codes, flags)))])

    def cursor(self) -> tuple[int, int]:
        point = self.wt.POINT()
        self.user32.GetCursorPos(self.ctypes.byref(point))
        return point.x, point.y

    def move_to(self, x: int, y: int) -> None:
        start_x, start_y = self.cursor()
        steps = 14
        for step in range(1, steps + 1):
            t = step / steps
            ease = t * t * (3 - 2 * t)
            self.user32.SetCursorPos(int(start_x + (x - start_x) * ease), int(start_y + (y - start_y) * ease))
            time.sleep(0.012)

    def click_at(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        self.move_to(int(x), int(y))
        time.sleep(0.05)
        down, up = (0x8, 0x10) if button == "right" else (0x2, 0x4)
        for _ in range(2 if double else 1):
            self._send([self._mouse(down), self._mouse(up)])
            time.sleep(0.08)

    def foreground(self) -> int:
        return self.user32.GetForegroundWindow() or 0

    def windows(self) -> list[tuple[int, str]]:
        found: list[tuple[int, str]] = []
        proc = self.ctypes.WINFUNCTYPE(self.wt.BOOL, self.wt.HWND, self.wt.LPARAM)

        def visit(hwnd: Any, _: Any) -> bool:
            if (self.user32.IsWindowVisible(hwnd) and not self.user32.GetWindow(hwnd, 4) and not self._cloaked(hwnd)
                    and hwnd != self.own_console):
                title = self._text_of(hwnd, self.user32.GetWindowTextW)
                if (title and not is_jota_title(title) and title not in ("Program Manager", "Windows Input Experience")
                        and not self._text_of(hwnd, self.user32.GetClassNameW).startswith("JotahcronOverlay")):
                    found.append((hwnd, title))
            return True

        self.user32.EnumWindows(proc(visit), 0)
        return found

    def _cloaked(self, hwnd: Any) -> bool:
        value = self.wt.DWORD()
        try:
            self.dwmapi.DwmGetWindowAttribute(hwnd, 14, self.ctypes.byref(value), self.ctypes.sizeof(value))
        except Exception:
            return False
        return bool(value.value)

    def focus(self, hwnd: int) -> bool:
        if self.user32.IsIconic(hwnd):
            self.user32.ShowWindow(hwnd, 9)
        for attempt in range(3):
            self._send([self._key(0x87), self._key(0x87, flags=0x2)])
            self.user32.SetForegroundWindow(hwnd)
            time.sleep(0.12)
            if self.foreground() == hwnd:
                return True
            if attempt == 1:
                rect = self.wt.RECT()
                self.user32.GetWindowRect(hwnd, self.ctypes.byref(rect))
                self.click_at((rect.left + rect.right) // 2, rect.top + 12)
        return self.foreground() == hwnd

    def close_window(self, hwnd: int) -> None:
        self.user32.PostMessageW(hwnd, 0x0010, 0, 0)

    def title_of(self, hwnd: int) -> str:
        return self._text_of(hwnd, self.user32.GetWindowTextW) if hwnd else ""

    def class_of(self, hwnd: int) -> str:
        return self._text_of(hwnd, self.user32.GetClassNameW) if hwnd else ""

    def launch(self, key: str, name: str) -> bool:
        home = os.path.expanduser("~")
        console = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

        def spawn(args: list[str], new_console: bool = False) -> bool:
            exe = shutil.which(args[0])
            if exe is None:
                return False
            subprocess.Popen([exe, *args[1:]], cwd=home, creationflags=console if new_console else 0,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True

        def shell(target: str) -> bool:
            try:
                os.startfile(target)
                return True
            except OSError:
                return False

        if key == "terminal" and (spawn(["wt"]) or spawn(["powershell"], True)):
            return True
        if key == "powershell" and spawn(["powershell"], True):
            return True
        if key == "cmd" and spawn(["cmd"], True):
            return True
        if key == "settings" and shell("ms-settings:"):
            return True
        known = {"explorer": "explorer.exe", "chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe",
                 "notepad": "notepad.exe", "calc": "calc.exe", "taskmgr": "taskmgr.exe", "paint": "mspaint.exe"}
        if key in known and shell(known[key]):
            return True
        if key == "code" and spawn(["code"]):
            return True
        self.keys("win")
        time.sleep(0.7)
        self.type_text(name)
        time.sleep(1.0)
        self.keys("enter")
        return True



_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B}
_KEYS = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B, "enter": 0x0D,
         "intro": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "backspace": 0x08, "delete": 0x2E,
         "supr": 0x2E, "del": 0x2E, "insert": 0x2D, "space": 0x20, "espacio": 0x20, "up": 0x26, "down": 0x28,
         "left": 0x25, "right": 0x27, "arriba": 0x26, "abajo": 0x28, "izquierda": 0x25, "derecha": 0x27, "home": 0x24,
         "inicio": 0x24, "end": 0x23, "fin": 0x23, "pageup": 0x21, "pagedown": 0x22}


def _short_title(title: str) -> str:
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", title) if p.strip()]
    return (parts[-1] if len(parts) > 1 else title).strip()[:60] or "la ventana"


def _vk(name: str) -> int | None:
    name = name.lower()
    if name in _KEYS:
        return _KEYS[name]
    if re.fullmatch(r"f([1-9]|1[0-2])", name):
        return 0x6F + int(name[1:])
    if len(name) == 1 and name.isalnum() and name.isascii():
        return ord(name.upper())
    return None



UIA_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$out = New-Object IO.StreamWriter([Console]::OpenStandardOutput(), (New-Object Text.UTF8Encoding $false))
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$AE = [Windows.Automation.AutomationElement]
$kinds = 'Button','MenuItem','ListItem','TabItem','Hyperlink','Edit','TreeItem','CheckBox','ComboBox','SplitButton','RadioButton','DataItem','MenuBarItem'
$or = New-Object Windows.Automation.OrCondition(@($kinds | ForEach-Object { New-Object Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [Windows.Automation.ControlType]::$_) }))
$tray = New-Object Windows.Automation.PropertyCondition($AE::ClassNameProperty, 'Shell_TrayWnd')
function Scan($el, $where, $max) {
  $found = New-Object Collections.ArrayList
  if (-not $el) { return ,$found }
  $all = $el.FindAll([Windows.Automation.TreeScope]::Descendants, $or)
  foreach ($e in $all) {
    if ($found.Count -ge $max) { break }
    $c = $e.Current
    if (-not $c.Name -or $c.IsOffscreen) { continue }
    $r = $c.BoundingRectangle
    if ($r.Width -le 0 -or $r.Height -le 0) { continue }
    [void]$found.Add(@{ n = $c.Name.Substring(0, [Math]::Min(80, $c.Name.Length)); t = $c.ControlType.ProgrammaticName.Substring(12); x = [int]($r.X + $r.Width / 2); y = [int]($r.Y + $r.Height / 2); w = $where })
  }
  return ,$found
}
while (($line = [Console]::In.ReadLine()) -ne $null) {
  $items = New-Object Collections.ArrayList
  $h = [long]$line
  if ($h -ne 0) { $s = Scan ($AE::FromHandle([IntPtr]$h)) 'window' 250; if ($s) { [void]$items.AddRange($s) } }
  $s = Scan ($AE::RootElement.FindFirst([Windows.Automation.TreeScope]::Children, $tray)) 'taskbar' 60
  if ($s) { [void]$items.AddRange($s) }
  $out.WriteLine((ConvertTo-Json -Compress -InputObject @($items)))
  $out.Flush()
}
"""


class Automation:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue | None = None
        self._lock = threading.Lock()

    def _start(self) -> None:
        self._proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", UIA_SCRIPT],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines: queue.Queue = queue.Queue()
        self._lines = lines
        stream = self._proc.stdout

        def pump() -> None:
            for line in stream:
                lines.put(line)

        threading.Thread(target=pump, daemon=True).start()

    def warm(self) -> None:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()

    def scan(self, hwnd: int) -> list[dict]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            try:
                self._proc.stdin.write(f"{int(hwnd or 0)}\n")
                self._proc.stdin.flush()
                line = self._lines.get(timeout=SCAN_TIMEOUT_S)
            except (OSError, queue.Empty):
                self._stop()
                return []
        try:
            data = json.loads(line.lstrip("﻿"))
        except ValueError:
            return []
        items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        return [i for i in items if isinstance(i, dict) and i.get("n")]

    def _stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass

    def close(self) -> None:
        with self._lock:
            self._stop()


class Desktop:
    def __init__(self, cfg: Any, llm: Any, *, hub: Any = None, system: Any = None, automation: Any = None,
                 overlay: Any = None, live: bool = True):
        self.cfg, self.llm, self.hub = cfg, llm, hub
        self.live = live
        self._target: int | None = None
        self._overlay = overlay
        self._badged: set[int] = set()
        self._system = system
        self._automation = automation
        self.active = False
        self.pending: Pending | None = None
        self._models: set[str] = set()
        self._lock = asyncio.Lock()

    def enabled(self) -> bool:
        return self.live and self.cfg.get("desktop.enabled", True) is not False

    def _win(self) -> Any:
        if self._system is None and sys.platform == "win32":
            self._system = Windows()
        return self._system

    def _frame(self) -> Any:
        if self._overlay is None and sys.platform == "win32":
            from .overlay import Overlay

            self._overlay = Overlay()
        return self._overlay

    def badge_on(self) -> bool:
        return self.enabled() and self.cfg.get("desktop.badge", True) is not False

    def _look(self) -> dict:
        def number(key: str, default: float) -> float:
            try:
                return float(self.cfg.get(f"desktop.{key}", default) or default)
            except (TypeError, ValueError):
                return default
        return {"size": number("badge_size", 0.55), "center_y": number("badge_center_y", 0.455),
                "dock_size": number("dock_size", 180), "dock_margin": number("dock_margin", 28)}

    async def _show_badge(self, dock: bool) -> None:
        win = self._win()
        if win is None:
            return
        if not self.badge_on():
            await asyncio.to_thread(win.hide_jota if dock else win.show_jota)
            return
        look = self._look()
        shapes = await asyncio.to_thread(win.badge, dock, look)
        if shapes and self.hub is not None:
            first = shapes[0]
            await self.hub.broadcast({"type": "badge", "dock": dock, "ox": 0.5, "oy": look["center_y"],
                                      "x": first["cx"] / first["width"], "y": first["cy"] / first["height"],
                                      "scale": first["scale"]})
            if dock:
                await asyncio.sleep(0.35)
        for shape in shapes:
            await asyncio.to_thread(win.clip, shape["hwnd"], shape["cx"], shape["cy"], shape["size"])
        self._badged = {shape["hwnd"] for shape in shapes}

    def _page_ready(self) -> bool:
        count = getattr(self.hub, "count", None)
        return count is None or count("device") > 0

    async def watch(self) -> None:
        if not self.live:
            return
        waiting: dict[int, float] = {}
        last_raise = 0.0
        while True:
            await asyncio.sleep(0.2)
            win = self._win()
            if win is None or not self.enabled():
                continue
            try:
                hwnds = set(await asyncio.to_thread(win.jota_windows))
                if not hwnds and (self.active or self._badged):
                    self.active, self.pending, self._badged = False, None, set()
                    if self._overlay is not None:
                        self._overlay.hide()
                if not self.badge_on():
                    continue
                now = time.monotonic()
                for hwnd in hwnds - self._badged - set(waiting):
                    await asyncio.to_thread(win.conceal, hwnd)
                    waiting[hwnd] = now
                for hwnd in list(waiting):
                    if hwnd not in hwnds:
                        waiting.pop(hwnd)
                    elif now - waiting[hwnd] > PAINT_GRACE_S and (self._page_ready() or now - waiting[hwnd] > 20):
                        waiting.clear()
                        await self._show_badge(self.active)
                if self._badged and now - last_raise > 2.0:
                    last_raise = now
                    await asyncio.to_thread(win.keep_on_top, self._badged)
            except Exception as exc:
                log.warning("desktop: badge failed: %s", exc)

    async def bring_up(self) -> None:
        win = self._win()
        if win is None or not self.enabled():
            return
        if self.badge_on():
            await asyncio.to_thread(win.keep_on_top, set(await asyncio.to_thread(win.jota_windows)))
            if not self.active:
                await asyncio.to_thread(win.focus_jota)
        elif not self.active:
            await asyncio.to_thread(win.show_jota)

    async def _enter(self) -> None:
        win = self._win()
        await self._show_badge(True)
        frame = self._frame()
        if frame is not None:
            frame.show()
        if self.badge_on():
            await asyncio.to_thread(win.focus_other)

    def _uia(self) -> Any:
        if self._automation is None and sys.platform == "win32":
            self._automation = Automation()
        return self._automation

    async def handle(self, session: Any, turn: Any) -> bool:
        if not self.enabled():
            return False
        text = turn.text or ""
        if self.active or self.pending is not None or wants_desktop(text):
            turn.text_handled = True
        pending, self.pending = self.pending, None
        if pending is not None and time.monotonic() - pending.at <= CONFIRM_TIMEOUT_S:
            answer = parse_confirmation(text)
            if answer is True:
                await self._execute(session, turn, pending.actions, pending.say)
                return True
            if answer is False:
                await session._speak_lines(turn, CANCEL_LINE, logged=False)
                return True
        if is_name_only(text):
            await self.bring_up()
            return False
        if self.active and wants_back(text):
            await self.leave()
            await session._speak_lines(turn, BACK_LINE, logged=False)
            return True
        if not self.active and not wants_desktop(text):
            return False
        win = self._win()
        if win is None:
            await session._speak_lines(turn, UNSUPPORTED_LINE, logged=False)
            return True
        started = time.monotonic()
        entering = not self.active
        self.active = True
        if entering:
            uia = self._uia()
            if uia is not None:
                asyncio.get_running_loop().run_in_executor(None, uia.warm)
            await self._enter()
            await asyncio.sleep(0.2)
            if is_pure_enter(text):
                await session._speak_lines(turn, ENTER_LINE, logged=False)
                return True
        actions = parse_command(text)
        if actions and actions[0]["do"] == "describe":
            await self._describe(session, turn, text)
        elif actions:
            await self._decide(session, turn, actions, "", text)
        else:
            await self._plan(session, turn, text)
        log.info("desktop: turn handled in %d ms", int((time.monotonic() - started) * 1000))
        return True

    async def _decide(self, session: Any, turn: Any, actions: list[dict], say: str, text: str,
                      flagged: bool = False) -> None:
        dangerous = [a for a in actions if risky(a)]
        if dangerous or flagged or (_SPOKEN_DANGER.search(_norm(text)) and any(a["do"] != "open" for a in actions)):
            self.pending = Pending(actions, say)
            what = describe_action(dangerous[0]) if dangerous else (say.rstrip(". ") or describe_action(actions[-1]))
            await session._speak_lines(turn, f"Voy a {what[0].lower() + what[1:] if what else what}. ¿Lo hago?",
                                       logged=False)
            return
        await self._execute(session, turn, actions, say, "" if say else text)

    async def _state(self) -> tuple[str, list[dict], list[str]]:
        win, uia = self._win(), self._uia()
        hwnd = await asyncio.to_thread(win.foreground)
        if is_jota_title(win.title_of(hwnd)):
            hwnd = 0
        found = await asyncio.to_thread(uia.scan, hwnd) if uia is not None else []
        inside = [e for e in found if e.get("w") == "window"]
        elements = (inside or found)[:AGENT_ELEMENTS]
        titles = [t for _, t in await asyncio.to_thread(win.windows)][:12]
        return win.title_of(hwnd) if hwnd else "", elements, titles

    async def _plan(self, session: Any, turn: Any, text: str) -> None:
        done: list[str] = []
        say = ""
        try:
            model = await self.llm.resolve("chat")
            self._models.add(model)
        except Exception as exc:
            log.warning("desktop: no model: %s", type(exc).__name__)
            await session._speak_lines(turn, FAILED_LINE, logged=False)
            return
        for round_index in range(MAX_ROUNDS):
            front, elements, titles = await self._state()
            listing = "\n".join(f"{i}: {e['n']}{' (barra de tareas)' if e.get('w') == 'taskbar' else ''}"
                                for i, e in enumerate(elements))
            prompt = (f"Orden: {text}\nVentana delante: {front or 'ninguna'}\nVentanas abiertas: "
                      f"{'; '.join(titles) or 'ninguna'}\n"
                      + (f"Ya hiciste, en orden: {' | '.join(done)}\n" if done else "")
                      + f"Elementos:\n{listing or 'ninguno'}")
            try:
                plan = await self.llm.chat_json([{"role": "system", "content": PLAN_SYSTEM},
                                                 {"role": "user", "content": prompt}], PLAN_SCHEMA, role="chat",
                                                model=model, num_predict=160, temperature=0.1)
            except Exception as exc:
                log.warning("desktop: planning failed: %s", type(exc).__name__)
                await session._speak_lines(turn, FAILED_LINE, logged=False)
                return
            finally:
                prompt = listing = None
            actions = clean_actions(plan.get("actions"), elements)
            say = " ".join(str(plan.get("say") or "").split())[:200] or say
            if plan.get("done") is True or not actions:
                break
            signature = "; ".join(describe_action(a) for a in actions)
            if any(step.startswith(signature + " ->") for step in done):
                say = STUCK_LINE
                break
            if plan.get("risky") is True or any(risky(a) for a in actions) or (
                    _SPOKEN_DANGER.search(_norm(text)) and any(a["do"] != "open" for a in actions)):
                await self._decide(session, turn, actions, say, text, flagged=True)
                return
            if round_index == 0:
                await session._speak_lines(turn, WORKING_LINE, logged=False)
            async with self._lock:
                try:
                    outcome = await asyncio.to_thread(self._run, actions)
                except Exception as exc:
                    log.warning("desktop: action failed: %s", exc)
                    outcome = FAILED_LINE
            done.append(f"{'; '.join(describe_action(a) for a in actions)} -> {outcome or 'sin errores'}")
            log.info("desktop: agent round %d: %s", round_index + 1, done[-1][:160])
        if not done:
            await session._speak_lines(turn, say or NOT_UNDERSTOOD_LINE, logged=False)
            return
        await session._speak_lines(turn, say or DONE_LINE, logged=False)

    async def _pick(self, target: str) -> dict | None:
        elements = (await asyncio.to_thread(self._scan))[:MAX_ELEMENTS]
        if not elements:
            return None
        listing = "\n".join(f"{i}: {e['n']}" for i, e in enumerate(elements))
        try:
            model = await self.llm.resolve("chat")
            self._models.add(model)
            answer = await self.llm.chat_json(
                [{"role": "user", "content": f"Elementos en pantalla (pueden estar en otro idioma):\n{listing}\n\n"
                                             f"¿Qué número es «{target}»? Si ninguno encaja, -1."}],
                PICK_SCHEMA, role="chat", model=model, num_predict=12)
            index = int(answer.get("id", -1))
        except Exception as exc:
            log.warning("desktop: picking failed: %s", type(exc).__name__)
            return None
        return elements[index] if 0 <= index < len(elements) else None

    async def _describe(self, session: Any, turn: Any, text: str) -> None:
        try:
            model = await self.llm.resolve("vision")
        except Exception as exc:
            log.info("desktop: no vision model: %s", exc)
            await session._speak_lines(turn, NO_MODEL_LINE, logged=False)
            return
        self._models.add(model)
        max_side = int(self.cfg.get("desktop.max_side", 768) or 768)
        try:
            image = base64.b64encode(await asyncio.to_thread(self._win().capture, max_side)).decode("ascii")
            messages = [{"role": "system", "content": DESCRIBE_SYSTEM},
                        {"role": "user", "content": text, "images": [image]}]
            image = None
            reply = await self.llm.chat(messages, role="vision", model=model, num_predict=120)
            messages = None
        except Exception as exc:
            log.warning("desktop: describing failed: %s", type(exc).__name__)
            await session._speak_lines(turn, FAILED_LINE, logged=False)
            return
        await session._speak_lines(turn, " ".join(reply.split())[:400] or FAILED_LINE, logged=False)

    async def _execute(self, session: Any, turn: Any, actions: list[dict], say: str, text: str = "") -> None:
        async with self._lock:
            try:
                line = await asyncio.to_thread(self._run, actions)
            except Exception as exc:
                log.warning("desktop: action failed: %s", exc)
                line = FAILED_LINE
        if isinstance(line, Missing) and line.action is not None:
            element = await self._pick(line.action["target"])
            if element is not None:
                rest = actions[actions.index(line.action) + 1:]
                clicked = {**line.action, "do": "click", "x": element["x"], "y": element["y"]}
                clicked.pop("target", None)
                await self._execute(session, turn, [clicked, *rest], say)
                return
            if text:
                await self._plan(session, turn, text)
                return
        await session._speak_lines(turn, line or say or DONE_LINE, logged=False)

    def _scan(self) -> list[dict]:
        uia = self._uia()
        win = self._win()
        hwnd = win.foreground()
        if is_jota_title(win.title_of(hwnd)):
            hwnd = 0
        return uia.scan(hwnd) if uia is not None else []

    def _find_window(self, target: str) -> int | None:
        wanted = [t for t in _tokens(target) if t not in _STOP]
        if not wanted:
            return None
        aliases = APPS.get(_norm(target)) or APPS.get(" ".join(wanted))
        names = [" ".join(wanted)] + [" ".join(t for t in _tokens(h) if t not in _STOP) for h in
                                      (aliases[2] if aliases else ())]
        classes = _CLASSES.get(aliases[0], ()) if aliases else ()
        win = self._win()
        for hwnd, title in win.windows():
            if classes and win.class_of(hwnd) in classes:
                return hwnd
            words = _tokens(title)
            for name in names:
                if all(any(w == t or (len(t) >= 4 and w.startswith(t)) for w in words) for t in name.split()):
                    return hwnd
        return None

    def _await_window(self, app: str, hints: tuple[str, ...]) -> int | None:
        win = self._win()
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            for name in (app, *hints):
                hwnd = self._find_window(name)
                if hwnd is not None:
                    if win.foreground() != hwnd:
                        win.focus(hwnd)
                    return hwnd
            time.sleep(0.25)
        return None

    def _open(self, app: str) -> str | None:
        win = self._win()
        key, label, hints = APPS.get(app, (None, app, (app,)))
        for name in (app, *hints):
            hwnd = self._find_window(name)
            if hwnd is not None:
                win.focus(hwnd)
                self._target = hwnd
                return f"Abro {label}."
        taskbar = [e for e in self._scan() if e.get("w") == "taskbar"]
        for hint in hints:
            element = match_element(hint, taskbar)
            if element is not None:
                win.click_at(element["x"], element["y"])
                self._target = self._await_window(app, hints)
                return f"Abro {label}."
        if win.launch(key or "", app):
            self._target = self._await_window(app, hints)
            return f"Abro {label}."
        return FAILED_LINE

    def _run(self, actions: list[dict]) -> str | None:
        win = self._win()
        line = None
        for action in actions:
            kind = action["do"]
            if kind in ("type", "run", "key", "url"):
                target = self._target if self._target and win.user32.IsWindow(self._target) else None
                if target is not None and win.foreground() != target:
                    win.focus(target)
                if is_jota_title(win.title_of(win.foreground())):
                    win.focus_other()
                    time.sleep(0.3)
            if kind == "open":
                line = self._open(action["app"])
                if line == FAILED_LINE:
                    return line
            elif kind == "click":
                if "target" in action:
                    element = match_element(action["target"], self._scan())
                    if element is None:
                        return _missing(f"No encuentro {action['target']} en la pantalla.", action)
                    win.click_at(element["x"], element["y"], action["button"], action["double"])
                else:
                    win.click_at(action["x"], action["y"], action["button"], action["double"])
            elif kind == "focus":
                hwnd = self._find_window(action["target"])
                if hwnd is not None:
                    win.focus(hwnd)
                    self._target = hwnd
                else:
                    element = match_element(action["target"], self._scan())
                    if element is None:
                        return _missing(f"No encuentro {action['target']}.", action)
                    win.click_at(element["x"], element["y"])
            elif kind == "close":
                hwnd = self._find_window(action["target"]) if action.get("target") else win.foreground()
                if not hwnd or is_jota_title(win.title_of(hwnd)):
                    return f"No encuentro {action.get('target') or 'la ventana'}."
                win.close_window(hwnd)
            elif kind == "url":
                os.startfile(action["url"])
                line = action.get("label") or line
                time.sleep(0.5)
            elif kind == "search":
                if win.class_of(win.foreground()) != "Chrome_WidgetWin_1" or is_jota_title(win.title_of(win.foreground())):
                    if self._open("navegador") == FAILED_LINE:
                        return FAILED_LINE
                    time.sleep(2.0)
                win.keys("ctrl+l")
                time.sleep(0.2)
                win.type_text(action["text"])
                win.keys("enter")
                line = f"Busco {action['text']}."
            elif kind == "type":
                where = win.title_of(win.foreground())
                if not where or is_jota_title(where):
                    return "No tengo ninguna ventana delante donde escribir."
                win.type_text(action["text"])
                line = f"Escribí {action['text'][:60]} en {_short_title(where)}."
            elif kind == "run":
                time.sleep(0.2)
                if (win.class_of(win.foreground()) not in TERMINAL_CLASSES
                        or win.foreground() == getattr(win, "own_console", None)):
                    return NO_TERMINAL_LINE
                win.type_text(action["command"])
                win.keys("enter")
            elif kind == "key":
                win.keys(action["keys"])
            elif kind == "scroll":
                win.scroll(action["amount"])
            elif kind == "wait":
                time.sleep(action["seconds"])
            time.sleep(0.15)
        return line

    async def leave(self) -> None:
        self.active, self.pending = False, None
        if self._overlay is not None:
            self._overlay.hide()
        win = self._win()
        if win is not None:
            await self._show_badge(False)
            await asyncio.to_thread(win.focus_jota)

    async def close(self) -> None:
        self.pending = None
        if self._overlay is not None:
            self._overlay.close()
        win = self._win() if self.active or self._badged else None
        if win is not None:
            try:
                await asyncio.to_thread(win.show_jota)
                await asyncio.to_thread(win.unclip)
            except Exception:
                pass
        self.active = False
        self._badged = set()
        if self._automation is not None and hasattr(self._automation, "close"):
            self._automation.close()
        models, self._models = self._models, set()
        unload = getattr(self.llm, "unload", None)
        for model in models if unload is not None else ():
            try:
                await unload(model)
            except Exception:
                pass
