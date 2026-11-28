import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCENES = ROOT / "web" / "js" / "holo" / "scenes"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_pure_parts_in_node():
    test = ROOT / "server" / "tests" / "js" / "holo-scenes.test.mjs"
    run = subprocess.run(["node", "--test", str(test)], capture_output=True, text=True, encoding="utf-8",
                         timeout=120, cwd=ROOT)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


def test_the_engine_has_its_fallback_and_first_scene():
    for name in ("engine.js", "kit.js", "format.js", "layout.js", "tarjeta.js", "lote.js", "README.md", "ejemplo.json"):
        assert (SCENES / name).is_file(), name
    for path in SCENES.glob("*.js"):
        if path.stem in {"engine", "kit", "format", "layout"} or path.stem.startswith("_"):
            continue
        assert path.stem.replace("-", "").replace("_", "").isalnum() and path.stem.islower(), path.name
        assert "export default function" in path.read_text(encoding="utf-8"), path.name


def test_the_renderer_keeps_the_scene_api():
    index = (ROOT / "web" / "js" / "holo" / "index.js").read_text(encoding="utf-8")
    for signature in ("async showScene({ id, type, spec = null, data = null, persona = null, form = 0.6 } = {})",
                      "clearScene({ instant = false } = {})", "get scene()", "setTitle(text, seconds = 3.5)"):
        assert signature in index, signature
