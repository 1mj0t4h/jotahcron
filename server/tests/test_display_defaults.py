import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _defaults():
    return json.loads((ROOT / "config.default.json").read_text(encoding="utf-8"))["display"]


def _renderer_default(key):
    text = (ROOT / "web/js/holo/config.js").read_text(encoding="utf-8")
    block = text[text.index("DEFAULT_DISPLAY"):text.index("});")]
    match = re.search(rf"^\s*{key}: ([^,\n]+),", block, re.M)
    assert match, key
    return match.group(1).strip().strip("'")


def test_real_look_is_the_default():
    display = _defaults()
    assert display["look"] == "real"
    assert _renderer_default("look") == "real"


def test_shadows_and_brightness_defaults_agree_and_are_in_range():
    display = _defaults()
    assert 0 <= display["shadows"] <= 1
    assert float(_renderer_default("shadows")) == display["shadows"]
    assert float(_renderer_default("brightness")) == display["brightness"] == 1.0


def test_hologram_effect_defaults_are_unchanged():
    effects = _defaults()["effects"]
    assert effects == {"scanlines": 0.5, "flicker": 0.3, "glitch": 0.4, "rim": 0.6, "beam": True, "particles": True,
                       "captions": True}


def test_panel_offers_look_shadows_and_wider_brightness():
    html = (ROOT / "web/panel.html").read_text(encoding="utf-8")
    assert html.count('data-path="display.look"') == 2
    assert 'data-path="display.shadows"' in html
    assert re.search(r'max="3"[^>]*data-path="display.brightness"', html)
    for path in ("display.effects.scanlines", "display.effects.flicker", "display.effects.glitch"):
        assert re.search(rf'<label class="field" data-look="holo">\s*<span[^>]*>[^<]*<output data-for="{path}"', html), path
