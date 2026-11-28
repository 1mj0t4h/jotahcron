from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"


def test_the_key_list_names_m_for_the_microphone_and_x_for_the_mode():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert "<dt><kbd>M</kbd></dt><dd>Encender o apagar el micrófono</dd>" in page
    assert "<dt><kbd>X</kbd></dt><dd>Elegir el modo: Normal o Agrotech</dd>" in page
    assert 'id="mode-sheet"' in page and 'href="/css/vertical.css"' in page
    assert 'data-hud="vertical"' in page
    assert "Micrófono apagado (M)" in page and "(E)" not in page
    main = (WEB / "js" / "app" / "device" / "main.js").read_text(encoding="utf-8")
    assert "m: toggleMute" in main and "x: () => openChooser()" in main
    assert "(M)" not in main and "con M." not in main


def test_the_panel_has_the_mode_group():
    panel = (WEB / "panel.html").read_text(encoding="utf-8")
    assert 'data-path="vertical.active"' in panel and 'data-path="vertical.scenes"' in panel
    assert "Escenas 3D" in panel and 'id="vertical-status"' in panel


def test_the_scene_methods_are_optional_for_the_renderer():
    loader = (WEB / "js" / "app" / "device" / "holo-loader.js").read_text(encoding="utf-8")
    for name in ("'showScene'", "'clearScene'", "'setTitle'"):
        assert name in loader
    assert "get scene()" in loader


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("name", ["scenes-match.test.mjs", "scenes.test.mjs"])
def test_the_scene_logic_in_node(name):
    test = ROOT / "server" / "tests" / "js" / name
    run = subprocess.run(["node", "--test", str(test)], capture_output=True, text=True, encoding="utf-8",
                         timeout=120, cwd=ROOT)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


def test_the_data_panel_says_why_the_own_file_is_not_used_in_a_vertical_too():
    main = (WEB / "js" / "app" / "device" / "main.js").read_text(encoding="utf-8")
    assert "return verticalMsg.problem ? `${text} · ${verticalMsg.problem}` : text;" in main
