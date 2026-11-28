from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from jotahcron.speech import catalog
from jotahcron.speech.audio import decode_wav, encode_wav, float_to_pcm16, pcm16_to_float, resample
from jotahcron.speech.filters import simplify
from jotahcron import voiceprint

SAMPLE_TEXT = "Hola. ¿Cómo estás hoy? Me gusta mucho el café sin azúcar."
SAMPLE_PAD_S = 1.5
SAMPLE_RATES = (48000, 16000)
LEAD_IN_TEXT = "Bueno, a ver, te escucho."
TAKES = 5
CHUNK = 1 << 20


class SetupError(RuntimeError):
    pass


def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Descarga los modelos de voz offline de jotahcron en models/.")
    parser.add_argument("--list", action="store_true", help="muestra los modelos conocidos y los instalados")
    parser.add_argument("--voice", action="append", default=[], metavar="ID", help="instala esta voz (repetible)")
    parser.add_argument("--stt", action="append", default=[], metavar="ID", help="instala este modelo de STT")
    parser.add_argument("--samples", action="store_true",
                        help="vuelve a grabar models/samples/pregunta_*.wav y models/stt/lead_in_es.wav")
    parser.add_argument("--speaker", action="store_true",
                        help="instala el modelo de voz de «Solo mi voz» (models/speaker/)")
    args = parser.parse_args()

    if args.list:
        print_catalog()
        return 0
    try:
        explicit = bool(args.voice or args.stt or args.samples or args.speaker)
        stt_ids = args.stt or ([] if explicit else [catalog.STT_MODELS[0].id])
        voice_ids = args.voice or ([] if explicit else [*catalog.DEFAULT_VOICES, *(v for lang in catalog.LANGUAGE_VOICES.values() for v in lang.values() if v not in catalog.DEFAULT_VOICES)])
        items = [lookup(catalog.find_stt, i, "el modelo de STT") for i in stt_ids]
        items += [lookup(catalog.find_voice, i, "la voz") for i in voice_ids]
    except SetupError as exc:
        print(f"Error: {exc}")
        return 2

    failed = []
    if args.speaker or not explicit:
        try:
            install_speaker()
        except (SetupError, OSError) as exc:
            print(f"  ERROR: {exc}")
            failed.append("speaker")
    for archive in unique_archives(items):
        try:
            install(archive, [i for i in items if i.archive == archive])
        except (SetupError, OSError, tarfile.TarError) as exc:
            print(f"  ERROR: {exc}")
            failed.append(archive.folder)
    if not failed:
        try:
            write_recordings(force=args.samples)
        except SetupError as exc:
            print(f"Error: {exc}")
            failed.append("grabaciones")
    print("Listo." if not failed else f"Fallaron: {', '.join(failed)}")
    return 1 if failed else 0


def lookup(find, item_id: str, what: str):
    item = find(item_id)
    if item is None:
        raise SetupError(f"{what} {item_id!r} no está en el catálogo. Usa --list para ver los disponibles.")
    return item


def unique_archives(items) -> list[catalog.Archive]:
    seen: list[catalog.Archive] = []
    for item in items:
        if item.archive not in seen:
            seen.append(item.archive)
    return seen


def install(archive: catalog.Archive, items) -> None:
    names = ", ".join(i.id for i in items)
    if all(i.installed() for i in items):
        print(f"[ok] {names}: ya instalado en {archive.path}")
        return
    print(f"[..] {names}: {archive.size / 1e6:.0f} MB desde {archive.url}")
    archive.path.parent.mkdir(parents=True, exist_ok=True)
    tarball = archive.path.parent / Path(archive.url).name
    if not (tarball.exists() and tarball.stat().st_size == archive.size and sha256(tarball) == archive.sha256):
        download(archive, tarball)
    extract(archive, tarball)
    missing = [i.id for i in items if not i.installed()]
    if missing:
        raise SetupError(f"el archivo no contiene lo esperado para {', '.join(missing)}")
    print(f"[ok] {names}: instalado en {archive.path}")


def download(archive: catalog.Archive, tarball: Path) -> None:
    part = tarball.with_name(tarball.name + ".part")
    digest, done, started, next_report = hashlib.sha256(), 0, time.monotonic(), 0.0
    request = urllib.request.Request(archive.url, headers={"User-Agent": "jotahcron-setup"})
    with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as out:
        while chunk := response.read(CHUNK):
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if done / archive.size >= next_report:
                speed = done / 1e6 / max(time.monotonic() - started, 1e-3)
                print(f"     {done / 1e6:7.1f} / {archive.size / 1e6:.1f} MB  {100 * done / archive.size:3.0f}%"
                      f"  {speed:5.1f} MB/s", flush=True)
                next_report += 0.1
    if done != archive.size or digest.hexdigest() != archive.sha256:
        part.unlink(missing_ok=True)
        raise SetupError(f"descarga corrupta de {archive.url}: {done} bytes, se esperaban {archive.size} "
                         "con el sha256 del catálogo")
    part.replace(tarball)


def extract(archive: catalog.Archive, tarball: Path) -> None:
    print("     descomprimiendo (puede tardar un par de minutos)...", flush=True)
    staging = archive.path.parent / f".tmp-{archive.folder}"
    shutil.rmtree(staging, ignore_errors=True)
    with tarfile.open(tarball, "r:bz2") as tar:
        tar.extractall(staging, filter="data")
    if not (staging / archive.folder).is_dir():
        shutil.rmtree(staging, ignore_errors=True)
        raise SetupError(f"{tarball.name} no contiene la carpeta {archive.folder}")
    shutil.rmtree(archive.path, ignore_errors=True)
    (staging / archive.folder).replace(archive.path)
    shutil.rmtree(staging, ignore_errors=True)
    tarball.unlink()


def install_speaker() -> None:
    path = voiceprint.model_path()
    if path.is_file() and path.stat().st_size == voiceprint.MODEL_SIZE and sha256(path) == voiceprint.MODEL_SHA256:
        print(f"[ok] modelo de voz: ya instalado en {path}")
        return
    print(f"[..] modelo de voz: {voiceprint.MODEL_SIZE / 1e6:.0f} MB desde {voiceprint.MODEL_URL}")
    path.parent.mkdir(parents=True, exist_ok=True)
    item = catalog.Archive(url=voiceprint.MODEL_URL, size=voiceprint.MODEL_SIZE, sha256=voiceprint.MODEL_SHA256,
                           folder=path.name, kind="speaker")
    download(item, path)
    print(f"[ok] modelo de voz: instalado en {path}")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def write_recordings(force: bool) -> None:
    samples = catalog.models_dir() / "samples"
    recordings = [
        (LEAD_IN_TEXT, 0.0, {16000: catalog.lead_in_path()}),
        (SAMPLE_TEXT, SAMPLE_PAD_S, {rate: samples / f"pregunta_{rate // 1000}k.wav" for rate in SAMPLE_RATES}),
    ]
    todo = [r for r in recordings if force or not all(path.exists() for path in r[2].values())]
    if not todo:
        return
    voices, stt_models = catalog.installed_voices(), catalog.installed_stt()
    if not voices:
        raise SetupError("no hay ninguna voz instalada para grabar las muestras")
    from jotahcron.speech.sherpa_stt import load_sherpa_stt
    from jotahcron.speech.sherpa_tts import load_sherpa_tts

    tts = load_sherpa_tts(voices[0], threads=4, speed=1.0)
    stt = load_sherpa_stt(stt_models[0], threads=4) if stt_models else None
    for text, pad_s, paths in todo:
        clip, rate = best_take(tts, stt, text, pad_s)
        for out_rate, path in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(encode_wav(resample(clip, rate, out_rate), out_rate))
            print(f"[ok] {path} ({voices[0].id}, {len(clip) / rate:.1f} s)")


def best_take(tts, stt, text: str, pad_s: float) -> tuple[np.ndarray, int]:
    for _ in range(TAKES):
        pcm, rate = decode_wav(tts.synthesize(text).data)
        pad = np.zeros(int(pad_s * rate), dtype=np.float32)
        clip = np.concatenate([pad, pcm16_to_float(pcm), pad])
        heard = stt.transcribe(float_to_pcm16(clip), rate).text if stt else text
        if simplify(heard) == simplify(text):
            break
    else:
        print(f"  aviso: ninguna toma de {text!r} se transcribió exacta (la última se oyó: {heard!r})")
    return clip, rate


def print_catalog() -> None:
    auto_stt = next(iter(catalog.installed_stt()), None)
    auto_voice = next(iter(catalog.installed_voices()), None)
    print(f"Carpeta de modelos: {catalog.models_dir()}\n\nSTT (--stt):")
    for m in catalog.STT_MODELS:
        print(f"  {mark(m, auto_stt)} {m.id:26} {m.archive.size / 1e6:5.0f} MB  {m.label}")
    print("\nVoces (--voice):")
    for v in catalog.VOICES:
        print(f"  {mark(v, auto_voice)} {v.id:26} {v.archive.size / 1e6:5.0f} MB  {v.label} [{v.language}, {v.gender}]")
    speaker = voiceprint.model_path()
    print(f"\nModelo de voz (--speaker, «Solo mi voz»):\n  {'*' if speaker.is_file() else ' '} {voiceprint.MODEL_ID:26} "
          f"{voiceprint.MODEL_SIZE / 1e6:5.0f} MB  {voiceprint.MODEL_FILE}")
    print("\n  * = instalado   A = lo que elige \"auto\"")


def mark(item, auto) -> str:
    return ("A" if item is auto else "*") if item.installed() else " "


if __name__ == "__main__":
    sys.exit(main())
