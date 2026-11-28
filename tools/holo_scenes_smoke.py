import argparse
import asyncio
import base64
import functools
import http.server
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
SCENES = WEB / "js" / "holo" / "scenes"
NOT_SCENES = {"engine", "kit", "format", "layout"}
CHROME = r"C:/Program Files/Google/Chrome/Application/chrome.exe"
BUDGET = {"triangles": 40000, "calls": 40, "ms": 1000 / 30}

BLACK_JS = """
async (a, b, r) => {
  const load = async (b64) => {
    const bmp = await createImageBitmap(await (await fetch('data:image/png;base64,' + b64)).blob());
    const c = new OffscreenCanvas(bmp.width, bmp.height);
    const g = c.getContext('2d');
    g.drawImage(bmp, 0, 0);
    return g.getImageData(0, 0, bmp.width, bmp.height);
  };
  const img = await load(a);
  const mask = await load(b);
  const w = img.width, h = img.height;
  let m = new Uint8Array(w * h);
  for (let i = 0; i < w * h; i++) m[i] = mask.data[i * 4] > 127 ? 1 : 0;
  const covered = m.reduce((s, v) => s + v, 0);
  for (let k = 0; k < r; k++) {
    const n = m.slice();
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (m[i]) continue;
      if ((x > 0 && m[i - 1]) || (x < w - 1 && m[i + 1]) || (y > 0 && m[i - w]) || (y < h - 1 && m[i + w])) n[i] = 1;
    }
    m = n;
  }
  let max = 0, lit = 0;
  for (let i = 0; i < w * h; i++) {
    if (m[i]) continue;
    const v = Math.max(img.data[i * 4], img.data[i * 4 + 1], img.data[i * 4 + 2]);
    if (v > 0) lit++;
    if (v > max) max = v;
  }
  return { maxOutside: max, litOutside: lit, coveredPx: covered };
}
"""


def scene_modules():
    return sorted(p.stem for p in SCENES.glob("*.js") if p.stem not in NOT_SCENES and not p.stem.startswith("_"))


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {"": "application/octet-stream", ".html": "text/html", ".js": "text/javascript",
                      ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json",
                      ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                      ".svg": "image/svg+xml", ".wasm": "application/wasm"}

    def translate_path(self, path):
        p = urllib.parse.unquote(path.split("?", 1)[0].split("#", 1)[0])
        base, rest = (ROOT / "characters", p[len("/characters/"):]) if p.startswith("/characters/") else (WEB, p.lstrip("/"))
        full = (base / rest).resolve()
        return str(full if full == base or base.resolve() in full.parents else base / "__forbidden__")

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


class Cdp:
    def __init__(self, ws):
        self.ws, self.next, self.pending, self.log = ws, 0, {}, []

    async def reader(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            if "id" in msg and msg["id"] in self.pending:
                self.pending.pop(msg["id"]).set_result(msg)
            elif msg.get("method") == "Runtime.consoleAPICalled" and msg["params"]["type"] in ("error", "assert"):
                args = msg["params"].get("args", [])
                self.log.append("console.error: " + " ".join(str(a.get("value", a.get("description", ""))) for a in args)[:500])
            elif msg.get("method") == "Runtime.exceptionThrown":
                d = msg["params"]["exceptionDetails"]
                self.log.append("exception: " + str(d.get("exception", {}).get("description", d.get("text")))[:500])

    async def send(self, method, **params):
        self.next += 1
        fut = asyncio.get_running_loop().create_future()
        self.pending[self.next] = fut
        await self.ws.send(json.dumps({"id": self.next, "method": method, "params": params}))
        msg = await asyncio.wait_for(fut, 180)
        if "error" in msg:
            raise RuntimeError(f"{method}: {msg['error']}")
        return msg.get("result", {})

    async def eval(self, expr):
        r = await self.send("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "error"))
        return r.get("result", {}).get("value")

    async def call(self, fn, *args):
        return await self.eval(f"({fn})(...{json.dumps(list(args))})")

    async def shot(self, path):
        data = (await self.send("Page.captureScreenshot", format="png"))["data"]
        if path:
            Path(path).write_bytes(base64.b64decode(data))
        return data


async def wait_for(cdp, expr, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        if await cdp.eval(expr):
            return True
        await asyncio.sleep(0.1)
    return False


async def check_scene(cdp, base, scene, args, out):
    q = f"scene={scene}&persona={args.persona}&mode={args.mode}&look={args.look}&quality={args.quality}&state=speaking&mouth=0.5"
    cdp.log.clear()
    await cdp.send("Page.navigate", url=f"{base}/holo-demo.html?{q}")
    res = {"scene": scene, "problems": []}
    if not await wait_for(cdp, "window.holoReady === true && window.sceneLog && window.sceneLog.length > 0", 150):
        res["problems"].append("the scene never resolved")
        return res
    t0 = time.time()
    log = await cdp.eval("window.sceneLog[0]")
    state = await cdp.eval("holo.scene")
    res["resolved"] = log
    if not log.get("ok"):
        res["problems"].append("showScene resolved false")
    if state and state.get("type") != scene:
        res["problems"].append(f"shown as '{state.get('type')}' (the module failed: see the errors)")
    for at in (0.5, 2.0, 6.0):
        await asyncio.sleep(max(0, at - (time.time() - t0)))
        await cdp.shot(out / f"{scene}-{at:g}s.png")
    await cdp.eval("holo.debug.freeze({ time: 7, state: 'speaking', visemes: { aa: 0.5 } }), new Promise((r) => setTimeout(r, 300))")
    frame = await cdp.shot(out / f"{scene}-frozen.png")
    await cdp.eval("holo.debug.mask(true), new Promise((r) => setTimeout(r, 300))")
    mask = await cdp.shot(out / f"{scene}-mask.png")
    await cdp.eval("holo.debug.mask(false), holo.debug.freeze(null)")
    res["black"] = await cdp.call(BLACK_JS, frame, mask, 0)
    if res["black"]["maxOutside"] != 0 and args.look == "real":
        res["problems"].append(f"not black outside the coverage: max {res['black']['maxOutside']}, {res['black']['litOutside']} px")
    cost = await cdp.eval("holo.debug.scene()")
    res["triangles"], res["calls"] = cost["triangles"], cost["calls"]
    res["frame_ms"] = await cdp.eval("holo.debug.bench(60)")
    res["fps"] = await cdp.eval("holo.info.fps")
    if res["triangles"] > BUDGET["triangles"]:
        res["problems"].append(f"{res['triangles']} triangles (budget {BUDGET['triangles']})")
    if res["calls"] > BUDGET["calls"]:
        res["problems"].append(f"{res['calls']} draw calls (budget {BUDGET['calls']})")
    errors = await cdp.eval("window.holoErrors")
    res["errors"] = errors + [line for line in cdp.log if "[demo]" not in line]
    if res["errors"]:
        res["problems"].append(f"{len(res['errors'])} errors")
    return res


async def check_memory(cdp, base, scenes, args):
    avatar = {"jota": "orb"}.get(args.persona, "orb")
    await cdp.send("Page.navigate", url=f"{base}/holo-demo.html?avatar={avatar}&mode={args.mode}&look={args.look}&quality={args.quality}")
    await wait_for(cdp, "window.holoReady === true")
    await asyncio.sleep(1)
    frames = "new Promise((r) => setTimeout(() => requestAnimationFrame(() => requestAnimationFrame(r)), 70))"
    await cdp.eval(f"(async () => {{ await showDemoScene({json.dumps(scenes[0])}); await {frames}; holo.clearScene({{ instant: true }}); await {frames}; }})()")
    before = await cdp.eval("holo.debug.scene().memory")
    results = {}
    for scene in scenes:
        await cdp.eval(f"""(async () => {{
          for (let i = 0; i < {args.cycles}; i++) {{
            await showDemoScene({json.dumps(scene)});
            await {frames};
            holo.clearScene({{ instant: true }});
            await {frames};
          }}
        }})()""")
        results[scene] = await cdp.eval("holo.debug.scene().memory")
    after = await cdp.eval("holo.debug.scene().memory")
    return before, after, results


async def run(args):
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    scenes = [s for s in args.scenes.split(",") if s] if args.scenes else scene_modules()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.http), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{args.http}"
    w, h = (int(v) for v in args.size.lower().split("x"))
    profile = Path(tempfile.mkdtemp(prefix="holo-smoke-", dir=out))
    proc = subprocess.Popen([
        CHROME, "--headless=new", "--mute-audio", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
        f"--window-size={w},{h}", f"--remote-debugging-port={args.debug}", f"--user-data-dir={profile}",
        "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    failed = False
    try:
        page = None
        for _ in range(150):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{args.debug}/json") as r:
                    page = next((t for t in json.load(r) if t.get("type") == "page"), None)
                if page:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=128 * 1024 * 1024) as ws:
            cdp = Cdp(ws)
            reader = asyncio.create_task(cdp.reader())
            await cdp.send("Runtime.enable")
            await cdp.send("Page.enable")
            await cdp.send("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
            gpu = await cdp.eval("(() => { const gl = document.createElement('canvas').getContext('webgl2'); const x = gl && gl.getExtension('WEBGL_debug_renderer_info'); return gl ? (x ? gl.getParameter(x.UNMASKED_RENDERER_WEBGL) : 'webgl2') : 'no webgl2'; })()")
            print(f"GPU: {gpu}\n{args.mode}, {args.look}, {args.quality}, {w}x{h}, persona {args.persona}")
            report = []
            for scene in scenes:
                res = await check_scene(cdp, base, scene, args, out)
                report.append(res)
                ok = not res["problems"]
                failed |= not ok
                print(f"{'ok  ' if ok else 'FAIL'} {scene:14} tris {res.get('triangles', '-'):>6}  calls {res.get('calls', '-'):>3}  "
                      f"frame {res.get('frame_ms', '-')} ms  black max {res.get('black', {}).get('maxOutside', '-')}"
                      + ("" if ok else "  <- " + "; ".join(res["problems"])))
                for e in res.get("errors", [])[:6]:
                    print("       ", e)
            if args.cycles > 0:
                before, after, per = await check_memory(cdp, base, scenes, args)
                same = before == after
                failed |= not same
                print(f"{'ok  ' if same else 'FAIL'} memory after {args.cycles} show/clear cycles of each scene: before {before}, after {after}")
                report.append({"memory": {"before": before, "after": after, "per_scene": per}})
            (out / "smoke.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
            reader.cancel()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        server.shutdown()
        shutil.rmtree(profile, ignore_errors=True)
    print(f"screenshots and smoke.json in {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--http", type=int, required=True)
    ap.add_argument("--debug", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--scenes", default="")
    ap.add_argument("--persona", default="jota")
    ap.add_argument("--mode", default="single", choices=["single", "pepper", "pyramid", "fan"])
    ap.add_argument("--look", default="real", choices=["real", "holo"])
    ap.add_argument("--quality", default="medium", choices=["low", "medium", "high"])
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--cycles", type=int, default=50)
    a = ap.parse_args()
    if {a.http, a.debug} & {8765, 8766, 8767, 8799}:
        sys.exit("those ports belong to the real app")
    sys.exit(asyncio.run(run(a)))
