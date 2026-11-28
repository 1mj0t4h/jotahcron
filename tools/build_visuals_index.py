from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import unicodedata
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "vendor" / "visuals-es.json"

CLDR_VERSION = "49.0.0"
EMOJI_VERSION = "18.0"
VARIANTS = ("es", "es-419", "es-MX", "es-US")
URLS = {
    **{f"ann-{v}.json": f"https://cdn.jsdelivr.net/npm/cldr-annotations-full@{CLDR_VERSION}/annotations/{v}/annotations.json"
       for v in VARIANTS},
    **{f"der-{v}.json": (f"https://cdn.jsdelivr.net/npm/cldr-annotations-derived-full@{CLDR_VERSION}/annotationsDerived/"
                         f"{v}/annotations.json") for v in VARIANTS},
    "emoji-test.txt": f"https://unicode.org/Public/emoji/{EMOJI_VERSION}/emoji-test.txt",
}

KEEP_GROUPS = {"Animals & Nature", "Food & Drink", "Travel & Places", "Activities", "Objects"}
DROP_SUBGROUPS = {"time"}
KEEP_ALSO = set("⌛⏳🤖👻👽💀💣🧠🫀🫁🦷🦴👣")
DROP_ALSO = set("♠♥♦♣🀄🎴🃏🧿🪬🔣🎦🔅🔆📶📳📴🛗🏧🛐🕎🔯🧧🪅🎗🎫🎟🎐🎑🎋🎍🏮🪔🗳💮🏵")
DROP_NAMES = re.compile(r"\b(hombre|mujer|persona|bandera|cara)\b")

MAX_SHARED = 3
ABSTRACT = re.compile(r"(?:ar|er|ir|cion|sion|dad|ismo|mente)$")
MAX_WORDS = 4
MAX_CANDIDATES = 3

HAND = {
    "palta": "🥑", "frutilla": "🍓", "frutillas": "🍓", "choclo": "🌽", "durazno": "🍑", "anana": "🍍", "auto": "🚗",
    "celular": "📱", "celu": "📱", "computadora": "💻", "compu": "💻", "notebook": "💻", "laptop": "💻",
    "colectivo": "🚌", "micro": "🚌", "bondi": "🚌", "heladera": "svg:heladera", "refrigerador": "svg:heladera",
    "nevera": "svg:heladera", "refrigeradora": "svg:heladera", "frigorifico": "svg:heladera",
    "pochoclo": "🍿", "pochoclos": "🍿", "palomitas": "🍿", "birome": "🖊", "lapicera": "🖊", "remera": "👕",
    "pollera": "👗", "campera": "🧥", "anteojos": "👓", "lentes": "👓", "zapatillas": "👟", "subte": "🚇",
    "camioneta": "🛻", "bici": "🚲", "moto": "🏍", "manteca": "🧈", "poroto": "🫘", "porotos": "🫘",
    "arveja": "🫛", "arvejas": "🫛", "chaucha": "🫛", "soja": "🫛", "zapallo": "🎃", "calabaza": "🎃", "batata": "🍠",
    "morron": "🫑", "aji": "🌶", "empanada": "🥟", "medialuna": "🥐", "medialunas": "🥐", "pancho": "🌭",
    "papas fritas": "🍟", "chupetin": "🍭", "gaseosa": "🥤", "asado": "🍖", "chancho": "🐖", "cerdo": "🐖",
    "lechuza": "🦉", "vibora": "🐍", "bicho": "🐛", "vaquita de san antonio": "🐞", "yacare": "🐊", "remis": "🚕",
    "plata": "💵", "billete": "💵", "tele": "📺", "televisor": "📺", "lamparita": "💡", "pava": "🫖", "ojotas": "🩴",
    "chancletas": "🩴", "malla": "🩱", "pelota": "⚽", "pelota de futbol": "⚽", "torta": "🎂", "pastel": "🎂",
    "camion": "🚚", "toro": "🐂", "gallina": "🐔", "pollito": "🐤", "trigo": "🌾", "vaca": "🐄", "caballo": "🐎",
    "manzana": "🍎", "sol": "☀", "luna": "🌙", "estrella": "⭐", "arbol": "🌳", "casa": "🏠", "perro": "🐕",
    "gato": "🐈", "pajaro": "🐦", "pez": "🐟", "flor": "🌸", "nube": "☁", "lluvia": "🌧", "rayo": "⚡",
    "arcoiris": "🌈", "nieve": "❄", "fuego": "🔥", "agua": "💧", "planeta tierra": "🌎", "cohete": "🚀",
    "telescopio": "🔭", "libro": "📖", "computador": "💻", "bombilla": "💡", "foco": "💡", "lampara": "💡",
}


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return " ".join("".join(ch for ch in decomposed if not unicodedata.combining(ch)).split())


def fetch(src: Path) -> None:
    src.mkdir(parents=True, exist_ok=True)
    for name, url in URLS.items():
        if not (src / name).is_file():
            print("downloading", url)
            with urllib.request.urlopen(url, timeout=60) as res:
                (src / name).write_bytes(res.read())


def parse_emoji_test(path: Path) -> list[tuple[str, str, str]]:
    out, group, subgroup = [], "", ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# group:"):
            group = line.split(":", 1)[1].strip()
        elif line.startswith("# subgroup:"):
            subgroup = line.split(":", 1)[1].strip()
        elif line and not line.startswith("#") and "; fully-qualified" in line:
            points = line.split(";", 1)[0].split()
            if any(0x1F3FB <= int(p, 16) <= 0x1F3FF for p in points):
                continue
            out.append(("".join(chr(int(p, 16)) for p in points), group, subgroup))
    return out


def kept(emoji: str, group: str, subgroup: str) -> bool:
    base = emoji.replace("️", "")
    if base in DROP_ALSO or emoji in DROP_ALSO:
        return False
    if base in KEEP_ALSO or emoji in KEEP_ALSO:
        return True
    return group in KEEP_GROUPS and subgroup not in DROP_SUBGROUPS


def load_annotations(src: Path) -> dict[str, dict[str, set[str]]]:
    merged: dict[str, dict[str, set[str]]] = {}
    for prefix, key in (("ann", "annotations"), ("der", "annotationsDerived")):
        for variant in VARIANTS:
            path = src / f"{prefix}-{variant}.json"
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))[key]["annotations"]
            for emoji, entry in data.items():
                slot = merged.setdefault(emoji.replace("️", ""), {"tts": set(), "default": set()})
                for field in ("tts", "default"):
                    slot[field].update(entry.get(field) or [])
    return merged


def usable(key: str) -> bool:
    words = key.split()
    return 0 < len(words) <= MAX_WORDS and len(key) >= 3 and re.fullmatch(r"[a-z ]+", key) is not None


def build(src: Path) -> dict:
    order = [e for e in parse_emoji_test(src / "emoji-test.txt") if kept(*e)]
    notes = load_annotations(src)
    emoji_list: list[str] = []
    weights: dict[str, dict[int, int]] = {}
    for emoji, _, _ in order:
        entry = notes.get(emoji.replace("️", ""))
        if not entry:
            continue
        names = {fold(n) for n in entry["tts"]}
        if any(DROP_NAMES.search(n) for n in names) and emoji.replace("️", "") not in KEEP_ALSO:
            continue
        index = len(emoji_list)
        emoji_list.append(emoji)
        for name in names:
            if usable(name):
                weights.setdefault(name, {})[index] = 3
        in_name = {w for n in names for w in n.split()}
        for word in entry["default"]:
            key = fold(word)
            if not usable(key):
                continue
            weight = 2 if key in in_name else 1
            if weight == 1 and " " not in key and ABSTRACT.search(key):
                continue
            slot = weights.setdefault(key, {})
            slot[index] = max(slot.get(index, 0), weight)
    words: dict[str, list[int]] = {}
    for key, found in weights.items():
        named = [i for i, w in found.items() if w >= 2]
        if len(found) > MAX_SHARED:
            if not named:
                continue
            found = {i: found[i] for i in named}
        ranked = sorted(found, key=lambda i: (-found[i], i))
        words[key] = ranked[:MAX_CANDIDATES]
    position = {e: i for i, e in enumerate(emoji_list)}
    svgs: list[str] = []
    for key, value in HAND.items():
        key = fold(key)
        if value.startswith("svg:"):
            words[key] = [f"svg:{value[4:]}"]
            svgs.append(value[4:])
            continue
        emoji = next((e for e in emoji_list if e.replace("️", "") == value.replace("️", "")), None)
        if emoji is None:
            emoji = value
            position[emoji] = len(emoji_list)
            emoji_list.append(emoji)
        first = position[emoji]
        words[key] = [first] + [i for i in words.get(key, []) if i != first][:MAX_CANDIDATES - 1]
    return {
        "about": "Spanish word -> emoji for the drawings (README «Dibujos»), built by tools/build_visuals_index.py",
        "sources": {"cldr_annotations": CLDR_VERSION, "emoji": EMOJI_VERSION, "variants": list(VARIANTS),
                    "license": "Unicode-3.0 (CLDR and emoji data); hand-made table and drawings: this project"},
        "emoji": emoji_list,
        "svg": sorted(set(svgs)),
        "words": dict(sorted(words.items())),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", type=Path, default=Path(tempfile.gettempdir()) / "jotahcron-visuals-src",
                        help="folder for the downloads (default: one in the system's temp folder)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    fetch(args.src)
    index = build(args.src)
    args.out.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(index['emoji'])} drawings, {len(index['words'])} words -> {args.out} "
          f"({args.out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
