import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which("powershell.exe")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="needs Windows PowerShell")


def powershell(script: str) -> str:
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                           script], capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.parametrize("name", ["start.ps1", "setup.ps1"])
def test_script_parses_and_has_a_bom(name):
    assert (ROOT / name).read_bytes().startswith(b"\xef\xbb\xbf")
    out = powershell(f"$e = $null; $t = $null; "
                     f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ROOT / name}', [ref]$t, [ref]$e); "
                     f"$e.Count")
    assert out.strip() == "0"


def placement(screens: list[dict], extra: str = "") -> dict:
    fake = ", ".join(
        f"[pscustomobject]@{{ Primary = ${str(s['primary']).lower()}; Bounds = [pscustomobject]@{{ "
        f"X = {s['x']}; Y = 0; Width = {s['w']}; Height = {s['h']} }} }}" for s in screens)
    out = powershell(f". '{ROOT / 'start.ps1'}'; "
                     f"Get-HologramPlacement -Screens @({fake}) {extra} | ConvertTo-Json -Compress")
    return json.loads(out)


PRIMARY = {"primary": True, "x": 0, "w": 1920, "h": 1080}
SECOND = {"primary": False, "x": 1920, "w": 1280, "h": 720}


def test_single_screen_gets_the_hologram_full_screen():
    assert placement([PRIMARY]) == {"Index": 0, "FullScreen": True, "X": 0, "Y": 0, "Width": 1920, "Height": 1080}
    assert placement([PRIMARY], "-Windowed") == {"Index": 0, "FullScreen": False, "X": 384, "Y": 135,
                                                 "Width": 1152, "Height": 810}


def test_second_screen_gets_the_hologram_full_screen():
    assert placement([PRIMARY, SECOND]) == {"Index": 1, "FullScreen": True, "X": 1920, "Y": 0, "Width": 1280,
                                            "Height": 720}
    assert placement([SECOND, PRIMARY])["Index"] == 0


def test_windowed_and_display_overrides():
    assert placement([PRIMARY, SECOND], "-Windowed")["FullScreen"] is False
    chosen = placement([PRIMARY, SECOND], "-Display 0")
    assert chosen["Index"] == 0 and chosen["FullScreen"] is True
    assert placement([PRIMARY], "-Display 5")["Index"] == 0


def test_browser_arguments_quote_paths_with_spaces():
    out = powershell(f". '{ROOT / 'start.ps1'}'; "
                     "$p = [pscustomobject]@{ FullScreen = $true; X = 1920; Y = 0; Width = 1280; Height = 720 }; "
                     "(Get-HologramArguments -Url 'http://127.0.0.1:8765/' -ProfileDir 'C:\\Mis cosas\\.chrome-profile'"
                     " -Placement $p) -join '|'")
    assert out.strip().split("|") == [
        "--app=http://127.0.0.1:8765/", '--user-data-dir="C:\\Mis cosas\\.chrome-profile"',
        "--autoplay-policy=no-user-gesture-required", "--use-fake-ui-for-media-stream", "--no-first-run",
        "--no-default-browser-check", "--disable-features=Translate,MediaRouter,OptimizationHints,CalculateNativeWinOcclusion",
        "--disable-background-networking", "--disable-component-update", "--disable-sync",
        "--disable-domain-reliability", "--no-pings", "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "--disable-direct-composition",
        "--window-position=1920,0",
        "--window-size=1280,720", "--kiosk"]


def grant(profile) -> str:
    return powershell(f". '{ROOT / 'start.ps1'}'; Grant-MediaAccess -ProfileDir '{profile}' "
                      "-Origin 'http://127.0.0.1:8765'").strip()


def exceptions_of(preferences) -> dict:
    return json.loads(preferences.read_text(encoding="utf-8"))["profile"]["content_settings"]["exceptions"]


def test_a_new_profile_gets_the_microphone_and_the_camera(tmp_path):
    profile = tmp_path / "Mis cosas" / ".chrome-profile"
    assert grant(profile) == "True"
    preferences = profile / "Default" / "Preferences"
    assert not preferences.read_bytes().startswith(b"\xef\xbb\xbf")
    allowed = {"http://127.0.0.1:8765,*": {"setting": 1}}
    assert exceptions_of(preferences) == {"media_stream_mic": allowed, "media_stream_camera": allowed}
    assert grant(profile) == "False"


def test_an_existing_profile_keeps_the_owners_answers_and_gains_only_the_camera(tmp_path):
    profile = tmp_path / ".chrome-profile"
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    owner = {"profile": {"name": "mine", "content_settings": {"exceptions": {
        "media_stream_mic": {"http://127.0.0.1:8765,*": {"last_used": "13439827655835925", "setting": 1}},
        "media_stream_camera": {}}}},
        "browser": {"window_placement": {"left": 10, "maximized": False, "zoom": 1.25}}, "list": [], "text": "<ñ>"}
    preferences.write_text(json.dumps(owner), encoding="utf-8")
    assert grant(profile) == "True"
    stored = json.loads(preferences.read_text(encoding="utf-8"))
    expected = json.loads(json.dumps(owner))
    expected["profile"]["content_settings"]["exceptions"]["media_stream_camera"] = {
        "http://127.0.0.1:8765,*": {"setting": 1}}
    assert stored == expected
    assert grant(profile) == "False"


def test_a_blocked_camera_stays_blocked(tmp_path):
    profile = tmp_path / ".chrome-profile"
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    blocked = {"profile": {"content_settings": {"exceptions": {
        "media_stream_mic": {"http://127.0.0.1:8765,*": {"setting": 2}},
        "media_stream_camera": {"http://127.0.0.1:8765,*": {"setting": 2}}}}}}
    preferences.write_text(json.dumps(blocked), encoding="utf-8")
    assert grant(profile) == "False"
    assert json.loads(preferences.read_text(encoding="utf-8")) == blocked


def test_an_unreadable_profile_is_left_alone(tmp_path):
    profile = tmp_path / ".chrome-profile"
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    preferences.write_text("{not json", encoding="utf-8")
    assert grant(profile).endswith("False")
    assert preferences.read_text(encoding="utf-8") == "{not json"
