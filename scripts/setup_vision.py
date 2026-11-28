from __future__ import annotations

import argparse
import hashlib
import io
import sys
import tarfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

DEST = Path(__file__).resolve().parents[1] / "web" / "vendor" / "mediapipe"
CHUNK = 1 << 20


@dataclass(frozen=True)
class Download:
    name: str
    urls: tuple[str, ...]
    size: int
    sha256: str


@dataclass(frozen=True)
class Member:
    path: str
    dest: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Package:
    archive: Download
    members: tuple[Member, ...] = field(default_factory=tuple)


TASKS_VISION = Package(
    archive=Download(
        name="@mediapipe/tasks-vision 1.2.3",
        urls=("https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-1.2.3.tgz",),
        size=8_798_983,
        sha256="469602650dab70256df387983ea44e85fa66020335bae85a54fa8fda062ca0a0",
    ),
    members=(
        Member("package/vision_bundle.mjs", "tasks-vision.js", 155_990,
               "fb0c02c296f44ce0cc324ba16bd646d8773eb4a7847db4019cc4d0430db7a9b5"),
        Member("package/wasm/vision_wasm_internal.js", "vision_wasm_internal.js", 336_624,
               "2aa5fd3fdd3d8208cd7587df0bb19fb6925c4ea16a76dd025aedc1f64d6a6309"),
        Member("package/wasm/vision_wasm_internal.wasm", "vision_wasm_internal.wasm", 14_665_716,
               "225bc06c0f51a9cf31fea0e9e0b0243e9e01fb5ef332cc1a7fa6656dbdfdaabf"),
    ),
)

MODELS = (
    Download(
        name="face_landmarker.task",
        urls=(
            "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
            "https://huggingface.co/litert-community/MediaPipe-FaceLandmarker/resolve/main/face_landmarker.task",
        ),
        size=3_758_596,
        sha256="64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    ),
    Download(
        name="selfie_multiclass_256x256.tflite",
        urls=(
            "https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/1/"
            "selfie_multiclass_256x256.tflite",
            "https://huggingface.co/litert-community/MediaPipe-ImageSegmenter-Selfie-Multiclass/resolve/main/"
            "selfie_multiclass_256x256.tflite",
        ),
        size=16_371_837,
        sha256="c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0",
    ),
)


class SetupError(RuntimeError):
    pass


def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description="Descarga en web/vendor/mediapipe/ el análisis facial de los retratos holográficos.")
    parser.add_argument("--check", action="store_true", help="solo comprueba lo instalado, sin descargar nada")
    parser.add_argument("--dest", type=Path, default=DEST, help="carpeta de destino (por defecto web/vendor/mediapipe)")
    args = parser.parse_args()
    dest = args.dest.resolve()

    started = time.monotonic()
    if args.check:
        report = status(dest)
        missing = [name for name, ok in report if not ok]
        for name, ok in report:
            print(f"[{'ok' if ok else '--'}] {name}")
        print("Completo." if not missing else f"Faltan: {', '.join(missing)}")
        return 1 if missing else 0

    dest.mkdir(parents=True, exist_ok=True)
    failed = []
    steps = [(TASKS_VISION.archive.name, lambda: install_package(TASKS_VISION, dest))]
    steps += [(model.name, lambda model=model: install_file(model, dest)) for model in MODELS]
    for name, step in steps:
        try:
            step()
        except (SetupError, OSError, tarfile.TarError) as exc:
            print(f"  ERROR: {exc}")
            failed.append(name)
    elapsed = time.monotonic() - started
    print(f"Listo en {elapsed:.1f} s: {dest}" if not failed else f"Fallaron: {', '.join(failed)}")
    return 1 if failed else 0


def status(dest: Path = DEST) -> list[tuple[str, bool]]:
    files = [(m.dest, m.size, m.sha256) for m in TASKS_VISION.members]
    files += [(d.name, d.size, d.sha256) for d in MODELS]
    return [(name, intact(dest / name, size, digest)) for name, size, digest in files]


def intact(path: Path, size: int, digest: str) -> bool:
    return path.is_file() and path.stat().st_size == size and sha256_file(path) == digest


def install_package(package: Package, dest: Path = DEST) -> None:
    todo = [m for m in package.members if not intact(dest / m.dest, m.size, m.sha256)]
    if not todo:
        print(f"[ok] {package.archive.name}: ya instalado ({', '.join(m.dest for m in package.members)})")
        return
    data = fetch(package.archive)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in todo:
            info = tar.getmember(member.path)
            source = tar.extractfile(info) if info.isfile() else None
            if source is None:
                raise SetupError(f"{member.path} no es un archivo dentro del paquete")
            content = source.read()
            if len(content) != member.size or hashlib.sha256(content).hexdigest() != member.sha256:
                raise SetupError(f"{member.path} no coincide con el sha256 fijado")
            write_atomic(dest / member.dest, content)
            print(f"[ok] {member.dest} ({member.size / 1e6:.1f} MB)")


def install_file(download: Download, dest: Path = DEST) -> None:
    target = dest / download.name
    if intact(target, download.size, download.sha256):
        print(f"[ok] {download.name}: ya instalado")
        return
    write_atomic(target, fetch(download))
    print(f"[ok] {download.name} ({download.size / 1e6:.1f} MB)")


def fetch(download: Download) -> bytes:
    errors = []
    for url in download.urls:
        print(f"[..] {download.name}: {download.size / 1e6:.1f} MB desde {url}", flush=True)
        try:
            data = read_url(url, download.size)
        except OSError as exc:
            errors.append(f"{url}: {exc}")
            print(f"     no se pudo descargar ({exc}); pruebo la siguiente dirección", flush=True)
            continue
        if len(data) == download.size and hashlib.sha256(data).hexdigest() == download.sha256:
            return data
        errors.append(f"{url}: {len(data)} bytes con otro sha256")
        print("     el contenido no coincide con el sha256 fijado; pruebo la siguiente dirección", flush=True)
    raise SetupError(f"no pude descargar {download.name}: " + "; ".join(errors))


def read_url(url: str, size: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "jotahcron-setup"})
    parts, done, started, next_report = [], 0, time.monotonic(), 0.1
    with urllib.request.urlopen(request, timeout=60) as response:
        while chunk := response.read(CHUNK):
            parts.append(chunk)
            done += len(chunk)
            if done > size:
                break
            if done / size >= next_report:
                speed = done / 1e6 / max(time.monotonic() - started, 1e-3)
                print(f"     {done / 1e6:6.1f} / {size / 1e6:.1f} MB  {100 * done / size:3.0f}%  {speed:5.1f} MB/s",
                      flush=True)
                next_report += 0.1
    return b"".join(parts)


def write_atomic(path: Path, content: bytes) -> None:
    part = path.with_name(path.name + ".part")
    part.write_bytes(content)
    part.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    sys.exit(main())
