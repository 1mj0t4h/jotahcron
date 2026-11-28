# Scenes (holo.showScene)

An animated 3D diorama of what is being talked about, next to the character: the lot of the person, its health,
the weather, the harvest, the truck to the port, the margin… One module per scene type:
`web/js/holo/scenes/<type>.js`. The engine (`engine.js`) loads it on demand by its name, builds it, brings it in,
keeps it turning gently, takes it away and frees it. A module that is missing or throws falls back to `tarjeta.js`
(the spec's title over a small island with hectares and tons), so nothing ever breaks.

Helpers of your own that are not scenes (shared props of a track, say) go in files whose name starts with `_`
(`_logistica.js`): the smoke check skips them and nothing loads them by name. Import them relatively
(`import { combine } from './_logistica.js'`) and take THREE and the kit from `ctx` (pass them in), never import
three.js a second time.

Files here: `engine.js` (the engine), `kit.js` (what scenes are built with), `format.js` (Spanish number formats,
pure), `layout.js` (staging arithmetic, pure), `lote.js` (the first scene: copy it), `tarjeta.js` (the fallback),
`ejemplo.json` (the vertical message for the example lot, which the demo uses).

## The interface of a scene module

```js
// web/js/holo/scenes/flete.js
export default function create(ctx) {
  const { THREE, kit, data, spec, persona, quality, track, accent } = ctx;
  const group = new THREE.Group();
  // ... build inside the box (below) with the kit ...
  return {
    object3d: group,
    update(t, dt, live) { /* per frame */ },
    dispose() { /* free what you made without the kit (kit.own makes that unnecessary) */ },
  };
}
```

- `ctx.THREE`: three.js 0.187 (the bundled `vendor/holo-deps.js`; import nothing else).
- `ctx.kit`: a kit made for this scene (below). Everything made through it is freed by the engine.
- `ctx.data`: `current.data` of the vertical message (the lot; Spanish keys, every derived number under
  `calculos` in each block). `ctx.spec`: the scene's entry (`{ id, type, track, title, words, phrases }`).
- `ctx.persona`: the character on stage (`jota` or one you add); `ctx.track`: the spec's track
  (`A`, `B`, `C`); `ctx.accent`: that track's colour (A amber, B gold, C cyan); `ctx.quality`: `low` | `medium` |
  `high` (cropRows already scales with it; scale your own counts with it too).
- `update(t, dt, live)`: `t` seconds of the engine's clock (it keeps running between scenes; use `live.since`
  for anything timed from the scene's start), `dt` the frame's seconds, `live = { since, enter, exit, voice, t }`:
  `since` seconds since the scene started coming in, `enter` 0..1 over the entrance (`form`, 0.6 s by default),
  `exit` 0..1 while leaving, `voice` the mouth level of the voice 0..1 while the character speaks (pulse with it).
- Called every frame from `kit.update` first, then yours. Throwing in `create` shows the card instead; throwing in
  `update` removes the scene at once, in any phase (also while it leaves or cross-fades), and a scene still loading
  behind it arrives all the same (both reported through onError).

**The box.** Build around the origin inside x and z from -1 to 1, the island's top at y = 0, its body down to
y = -0.2, things standing up to about y = 0.8 and labels up to y = 1.0. +z is towards the viewer, +x to the right;
the camera looks down at about 31 degrees from the front. The engine places and sizes the box on stage for each
display mode and turns it slowly (±6 degrees over 14 s): do not move or scale the box yourself.

**Entrances** are staggered and done within about a second (use `delay` options and `live.since`); the engine
reveals the whole scene with a cut that rises through the box over `form` seconds and falls on the way out, so you
do not need fades. **Loops**: a scene may stay on for 45 s; everything that moves must loop without a seam (closed
paths, `% period`, sines).

**dispose()** frees every geometry, material and texture you made without the kit. Easiest: wrap your own with
`kit.own(x)` (returns x) and leave `dispose` empty. After 50 show/clear cycles `renderer.info.memory` must be back
where it started (the smoke check measures it). The engine itself calls `dispose()` on every `InstancedMesh` of a
scene it removes (three.js frees their instance buffers only that way, and `renderer.info` does not count them), and
the kit empties the canvas of each label.

## Rules

- **Black is transparent** on a Pepper's ghost and dark colours vanish: use the palette (mid to bright) and light
  (`kit.light`) for data. Never draw a background, a sky, fog, a ground beyond the island or a dark panel: the
  island floats on pure black. No full-screen pass, no stage effects of your own.
- **Labels**: at most four on stage at once (including the counter chips), each a number with its unit or two words
  (`86,7 ha`, `824 t`, `riesgo alto`); a second, smaller line is fine. Default size 4.4 % of the stage height; never
  under 4 except the engine's tag under the scene. The engine adds that tag itself (`format.originNote(data, type)`):
  «datos de ejemplo» when what the scene draws is an example (`data.ejemplo` true, or the scene's part listed in
  `data.de_ejemplo`: a real lot has real blocks and example ones), else the source the file names
  (`data.fuente.nota`: «datos abiertos de la NASA»), else nothing. A new scene type gets the source note; add it to
  `SCENE_PART` in format.js with the part of the data it draws.
- **An example figure inside a scene of real data** says so on its second line: `sub: 'próximos 7 días' +
  kit.exampleMark(data, 'clima.pronostico')` gives «próximos 7 días · ejemplo» (and nothing when the whole file is
  an example or that part is real). `kit.isExample(data, part)` is the test. A date that is an estimate
  (`estimada: true` on a stage) says « · estimada»; a measurement that ends on a day says the day («30 días al 14
  nov»).
- **Numbers** in Spanish: `kit.formatUnit(86.7, 'ha')` → `86,7 ha`, `kit.formatNumber(12355)` → `12.355`,
  `kit.formatUnit(8.1, '%')` → `8,1 %`, `kit.formatMoney(12355)` → `12.355 US$` (use `data.simbolo_moneda`).
  Words as said in Argentina: lote, rinde, acopio, silobolsa, flete, carta de porte.
- **Cost**, per scene: about 40,000 triangles and 40 draw calls at most (lote: about 19,600 and 15). Merge static
  props into one `kit.batch()` (one draw call); instance anything repeated. WebGL2 core only (it must run on an
  iPhone): no extensions, no float render targets, no geometry shaders.
- Read the data defensively: a person edits their own file; a missing key must not throw (`data.x?.y ?? fallback`).

## The kit (`ctx.kit`)

Palette and constants: `kit.PALETTE` (sRGB strings: grass, grassLight, crop, cropLight, straw, soil, soilLight,
earth, sand, water, leaf, leafLight, trunk, white, metal, steel, red, roof, road, cab, grain, cyan, blue, violet,
amber, orange, gold, green, lime, pink, text, muted, and the vigour zones high, medium, low), `kit.TRACK_COLORS`,
`kit.BOX`, `kit.quality`.

Materials:
- `kit.mat(color, { glow })`: flat-shaded Lambert, lit by the diorama's lights, cached per colour. `kit.mat(PALETTE.red, { glow: 0.3 })`.
- `kit.light(color, opacity = 1, { side, additive })`: unlit, bright, for charts and data layers. `kit.light(accent, 0.6)`.

Building:
- `kit.batch()`: many parts merged into one mesh with vertex colours (one draw call).
  `const b = kit.batch(); b.add(new THREE.BoxGeometry(0.2, 0.1, 0.1), { color: PALETTE.red, at: [x, y, z], rot: [0, 30, 0], scale: 1 }); group.add(b.mesh());`
  `sides` colours an extrusion's walls (`island`), `b.geometry()` gives the geometry for instancing.
- `kit.own(x)`: the kit frees x (geometry, material, texture) with the scene.
- `kit.tick(fn)`: fn(t, dt, live) every frame, with the kit's own animations.

Labels and numbers:
- `kit.label(text, { sub, color, pct = 4.4, at: [x, y, z], align: 'center' | 'left' | 'right', mark = true, delay })`:
  a sprite facing the camera whose bottom centre sits at `at`; `sprite.userData.set(text, sub)` changes it.
  `group.add(kit.label('riesgo alto', { sub: 'lluvia fuerte', color: PALETTE.orange, at: [0.4, 0.6, -0.2] }))`
- `kit.counter(value, { unit, decimals, format, duration = 1.4, delay = 0.4, ...label options })`: counts up.
  `group.add(kit.counter(12355, { format: (v) => kit.formatMoney(v), sub: 'flete al puerto', at: [0, 0.5, 0] }))`
- `kit.formatNumber(n, decimals?)`, `kit.formatUnit(n, unit, decimals?)`, `kit.formatMoney(n, symbol?)`,
  `kit.formatDelta(n, unit)` (`+4,2 %`), `kit.formatDate('2026-12-12')` (`12 dic`).

Charts made of light (each returns `{ object3d, ... }` and animates in by itself):
- `kit.bars(values, { at, width, height, depth, gap, color, colors, max, delay, stagger })` → `{ object3d, tops }`
  (`tops[i]` = where bar i ends, for a label). `kit.bars([18, 12, 20, 55, 96, 78], { at: [0, 0, 0.3], colors })`
- `kit.line(points, { color, radius, area, base, delay, duration })` → `{ object3d, curve, progress(p) }`: a line
  drawn from start to end, `area: true` hangs a translucent curtain to y = base. `kit.line([[-0.8, 0.2, 0], [0, 0.5, 0], [0.8, 0.4, 0]], { area: true })`
- `kit.ring(value01, { at, radius, width, color, flat, delay, duration })` → `{ object3d, set(v) }`: a gauge sweeping
  clockwise from the top over a faint full ring, upright facing the viewer (`flat` lays it on the ground).
- `kit.timeline(count, { at, length, done, current, color })` → `{ object3d, points }`: nodes along x, the first
  `done` lit, a bar of light up to `current` (0..1). Label at most two or three of `points`.
- `kit.path(points, { color, radius, marker, markerColor, period, closed, sharp, delay })` → `{ object3d, curve, marker }`:
  a line of light with a marker travelling along it every `period` s (`sharp`: straight segments with corners).
- `kit.arc(a, b, { height, ...path options })`: an arc between two points with a travelling marker.

Ground and crops:
- `kit.island(outline, { thickness = 0.14, top, sides, b })`: an outline `[[x, z]]` extruded down from y = 0.
- `kit.patch(outline, { y, color, b })`: a flat piece of ground (a road, a yard, soil) into batch b.
- `kit.cropRows(polygon, { crop: 'maiz' | 'soja' | 'generico' (or the data's name), stage 0..1, angle, inset, height })`
  → `{ object3d, count }`: instanced rows (one draw call) that sprout and sway; straw-coloured near stage 1.
- `kit.vigourCells(data.monitoreo, island.toWorld, { lift, opacity })` → `{ object3d, cells }`: the NDVI grid
  (`grilla`) coloured by zone (high green, medium yellow, low red-orange), rising to `lift` over the lot.
- Props into a batch: `kit.tree(b, x, z, { h })`, `kit.treeLine(b, [x, z], [x, z], { count, h })`,
  `kit.silo(b, x, z, { r, h })`, `kit.shed(b, x, z, { w, d, h, rot })`.
- Props as their own movable group: `kit.truck({ len = 0.36, grain })` (nose to +x),
  `kit.cloud({ w, rain, drops })` (rain falls from the cloud to y = 0: put the cloud's group at its height).
- Geometry helpers: `kit.insidePolygon(x, z, poly)`, `kit.edgeDistance(x, z, poly)`, `kit.offsetPolygon(poly, m)`,
  `kit.convexHull(points)`, `kit.cropKind(name)`, and `kit.ease`, `kit.easeOut`, `kit.clamp01`.

The lot, the base of most scenes:
- `kit.loteIsland(data, { crop = true, yard = true, trees = true, stage, size = 1.3, centre = [0.18, -0.02] })` →
  `{ object3d, toWorld(u, v), polygon, outline, yard: { x, z }, centre, width, depth, crop }`: the lot from
  `data.lote.contorno` (u east, v south, 0..1) and `proporcion`, a grass rim, the crop at the season's stage, a tree
  line on its north side and a yard (two silos, a shed) in front of its west corner. `toWorld(0.5, 0.5)` is the
  middle of the lot. Use `size` and `centre` to make it smaller and leave room (a road to the port, a chart).
  Without `stage` the crop stands at `campana.calculos.avance_pct` (half grown when there is no number), which
  knows nothing of the days before the sowing or after the harvest: pass `...season(data)` from `_props-c.js`
  (no crop then, else the season's share) unless the scene wants its own stage (the harvest uses `stage: 1`).
- Helpers that scenes of the three tracks share live in `_props-c.js`: `season(data)`, `asWritten(value)` (the
  decimals a number was written with, up to two, so a chip says «152,35 ha» as the file and the character do),
  `short(text, max)` and `shortPlace(text, max)` (a long name ends in «…»), `innerPoint(kit, polygon)` (a point well
  inside a lot, also a concave one, for a pin).

## Staging (what the engine does, for reference)

While a scene is on, the character moves to a small place (about 0.6 s) and keeps moving and speaking; the scene
takes the main region (`layout.js`): single and pepper landscape, the scene left of centre and the character at the
bottom right; a narrow screen, the scene on top and the character below; pyramid, the scene in the wide outer part
of each copy and the character in the narrow inner part; fan, the scene in the upper half of the circle and the
character below. A drawing gives way to a scene, `showVisual` is refused while one is on, the trio shows none.

## Running the demo and the smoke check

A static server for `web/` and `characters/` (any free port; never 8765, 8766, 8767 or 8799), e.g. the one the
agents use: `python <scratch>/agent-e/serve.py 8801`. Then open:

```
http://127.0.0.1:8801/holo-demo.html?scene=lote&persona=jota
http://127.0.0.1:8801/holo-demo.html?scene=flete&persona=jota&state=speaking&mouth=0.5&mode=pepper&look=holo
http://127.0.0.1:8801/holo-demo.html?scene=all&sceneEvery=6&title=1
```

Parameters: `scene` (a type, or `all`), `persona` (picks the avatar; `jota` is the orb), `look`
(real, holo), `mode` (single, pepper, pyramid, fan), `quality`, `state`, `mouth`, `title=1`, `clearAfter=s`,
`sceneAfter=s`, `payload=<url>`. In the console: `holo.debug.scene()` (triangles, draw calls, memory),
`holo.debug.bench(60)` (ms per frame, waiting for the GPU), `holo.debug.freeze({ time: 7 })` (holds the character
and the scene's clock), `holo.debug.mask(true)` (coverage), `showDemoScene('margen')`.

The smoke check (headless Chrome through the DevTools protocol; `websockets` and `numpy` from the repo's .venv):

```
.venv/Scripts/python.exe tools/holo_scenes_smoke.py --http 8801 --debug 8802 --out <your scratch folder> [--scenes lote,flete] [--persona jota] [--mode single] [--look real]
```

It starts its own static server on `--http` and Chrome on `--debug`, and for every scene module present (or the
ones named) shows it, records exceptions and console errors, takes screenshots at about 0.5, 2 and 6 s, checks
that everything outside the coverage mask is exactly black, reports triangles, draw calls, frame time and memory,
and finally shows and clears a scene 50 times and compares `renderer.info.memory`. Exit code 1 on any failure.
