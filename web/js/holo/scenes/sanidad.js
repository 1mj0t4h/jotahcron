import { pin, num, plain, asWritten, short, season } from './_props-c.js';

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const mon = data.monitoreo ?? {};
  const calc = mon.calculos ?? {};
  const zones = Array.isArray(mon.zonas) ? mon.zonas.filter((z) => z && typeof z === 'object') : [];
  const group = new THREE.Group();

  const island = kit.loteIsland(data, { size: 1.2, centre: [0.22, 0.0], yard: false, ...season(data) });
  group.add(island.object3d);
  const LIFT = 0.2;
  const safe = { zonas: zones, grilla: mon.grilla && typeof mon.grilla === 'object' ? mon.grilla : null };
  const layer = kit.vigourCells(safe, island.toWorld, { lift: LIFT, opacity: 0.8, delay: 0.25 });
  group.add(layer.object3d);
  const cells = layer.cells;

  const xs = island.polygon.map((p) => p[0]);
  const zs = island.polygon.map((p) => p[1]);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const z0 = Math.min(...zs) - 0.04;
  const z1 = Math.max(...zs) + 0.04;
  const scan = new THREE.Group();
  const bar = new THREE.Mesh(kit.own(new THREE.BoxGeometry(0.012, 0.012, z1 - z0)), kit.light(PALETTE.white, 0.95));
  bar.position.set(0, LIFT + 0.03, (z0 + z1) / 2);
  const curtain = new THREE.Mesh(kit.own(new THREE.PlaneGeometry(z1 - z0, LIFT + 0.03)), kit.light(accent, 0.22, { side: THREE.DoubleSide, additive: true }));
  curtain.rotation.y = Math.PI / 2;
  curtain.position.set(0, (LIFT + 0.03) / 2, (z0 + z1) / 2);
  scan.add(bar, curtain);
  group.add(scan);
  const SWEEP = 6;

  const zoneColor = { alto: PALETTE.high, medio: PALETTE.medium, bajo: PALETTE.low };
  const base = cells.map((c) => new THREE.Color(zoneColor[c.zone]));
  const white = new THREE.Color(PALETTE.white);
  const tmp = new THREE.Color();

  const low = cells.filter((c) => c.zone === 'bajo');
  const labels = [];
  let lowPin = null;
  const revisar = num(calc.hectareas_a_revisar);
  const bajo = zones.find((z) => plain(z.nombre) === 'bajo');
  if (low.length) {
    const cx = low.reduce((s, c) => s + c.x, 0) / low.length;
    const cz = low.reduce((s, c) => s + c.z, 0) / low.length;
    lowPin = pin(THREE, kit, { color: PALETTE.low, height: 0.36, at: [cx, LIFT + 0.01, cz], pulse: 0.09, period: 1.4 });
    group.add(lowPin.object3d);
    if (revisar != null) {
      const where = mon.zona_baja ? `revisar ${short(mon.zona_baja, 34)}` : null;
      labels.push(kit.counter(revisar, { unit: 'ha', decimals: asWritten(revisar), sub: where, color: PALETTE.low, pct: 5, at: [cx, lowPin.top[1] + 0.02, cz], delay: 0.9 }));
    }
  }

  const order = ['alto', 'medio', 'bajo'];
  const merged = revisar != null && low.length && bajo && Math.abs((num(bajo.hectareas) ?? -1) - revisar) < 0.05;
  const shown = zones
    .filter((z) => order.includes(plain(z.nombre)) && num(z.hectareas) != null)
    .sort((a, b) => order.indexOf(plain(a.nombre)) - order.indexOf(plain(b.nombre)))
    .filter((z) => !(merged && plain(z.nombre) === 'bajo'))
    .slice(0, 3 - labels.length + 1);
  const chipB = kit.batch();
  shown.forEach((z, i) => {
    const name = plain(z.nombre);
    const ha = num(z.hectareas);
    const pct = num(z.pct);
    const y = 0.84 - i * 0.27;
    const at = [-0.95, y, -0.35];
    chipB.add(new THREE.BoxGeometry(0.05, 0.05, 0.05), { color: zoneColor[name], at: [at[0], y + 0.06, at[2]] });
    labels.push(kit.counter(ha, {
      unit: 'ha', decimals: asWritten(ha), sub: `vigor ${String(z.nombre)}${pct != null ? ` · ${kit.formatUnit(pct, '%')}` : ''}`,
      color: zoneColor[name], pct: 4.4, at: [at[0] + 0.06, y, at[2]], align: 'left', delay: 0.5 + i * 0.15, mark: false,
    }));
  });
  let cubes = null;
  if (chipB.size) {
    cubes = new THREE.Mesh(chipB.geometry(), kit.light(PALETTE.white, 1));
    cubes.material.vertexColors = true;
    group.add(cubes);
  }
  labels.forEach((l) => group.add(l));

  const serie = (Array.isArray(mon.serie_ndvi) ? mon.serie_ndvi : []).map((p) => num(Array.isArray(p) ? p[1] : p?.ndvi)).filter((v) => v != null);
  let dot = null;
  if (serie.length >= 2) {
    const lo = Math.min(...serie);
    const hi = Math.max(...serie);
    const pts = serie.map((v, i) => [0.38 + (0.55 * i) / (serie.length - 1), 0.06 + (0.3 * (v - lo)) / Math.max(1e-6, hi - lo), 0.86]);
    const ln = kit.line(pts, { color: PALETTE.high, radius: 0.012, delay: 0.8, duration: 1.2 });
    group.add(ln.object3d);
    dot = new THREE.Mesh(kit.own(new THREE.IcosahedronGeometry(0.026, 0)), kit.light(PALETTE.white));
    dot.position.set(...pts[pts.length - 1]);
    group.add(dot);
    if (labels.length < 4 && num(calc.ndvi_actual) != null) {
      const change = num(calc.cambio_ndvi);
      group.add(kit.label(`NDVI ${kit.formatNumber(num(calc.ndvi_actual), 2)}`, {
        sub: change != null ? kit.formatDelta(change, '', 2) : null, color: PALETTE.high, pct: 4, at: [pts[pts.length - 1][0], pts[pts.length - 1][1] + 0.06, 0.86], delay: 1.6,
      }));
    }
  }

  return {
    object3d: group,
    update(t, dt, live) {
      const on = kit.easeOut((live.since - 1.0) / 0.4);
      const k = ((Math.max(0, live.since - 1.0) / SWEEP) % 2);
      const u = k < 1 ? kit.ease(k) : kit.ease(2 - k);
      const sx = x0 + (x1 - x0) * u;
      scan.position.x = sx;
      scan.scale.setScalar(Math.max(1e-3, on));
      bar.material.opacity = 0.95 * on;
      curtain.material.opacity = 0.22 * on;
      const mesh = layer.object3d;
      cells.forEach((c, i) => {
        const near = on * Math.max(0, 1 - Math.abs(c.x - sx) / 0.09);
        mesh.setColorAt(i, tmp.copy(base[i]).lerp(white, near * 0.65));
      });
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
      if (lowPin) lowPin.update(t, live.voice, kit.easeOut((live.since - 0.7) / 0.5));
      if (dot) dot.scale.setScalar(kit.easeOut((live.since - 2.0) / 0.3) * (1 + 0.3 * Math.sin(t * 4)) + 1e-3);
    },
    dispose() {},
  };
}
