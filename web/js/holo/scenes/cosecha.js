import { combine, grainCart, grainStream } from './_props-a.js';
import { asWritten } from './_props-c.js';

const HEADER = 0.2;
const HARVEST_S = 40;
const START = 0.5;
const REGROW_S = 3;
const LAG = 0.43;
const INSET = 0.07;

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const num = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const log = data.logistica ?? {};
  const calc = log.calculos ?? {};
  const group = new THREE.Group();

  const island = kit.loteIsland(data, { stage: 1, size: 1.3, centre: [0.16, -0.04] });
  group.add(island.object3d);
  const poly = island.polygon;

  let turn = 0;
  let longest = 0;
  poly.forEach((p, i) => {
    const q = poly[(i + 1) % poly.length];
    const len = Math.hypot(q[0] - p[0], q[1] - p[1]);
    if (len > longest) { longest = len; turn = Math.atan2(q[1] - p[1], q[0] - p[0]); }
  });
  if (turn > Math.PI / 2) turn -= Math.PI;
  if (turn < -Math.PI / 2) turn += Math.PI;
  const ct = Math.cos(turn);
  const st = Math.sin(turn);
  const toPlan = ([x, z]) => [x * ct + z * st, -x * st + z * ct];
  const toWorld = (x, z) => [x * ct - z * st, x * st + z * ct];
  const plan = poly.map(toPlan);
  const zs = plan.map((p) => p[1]);
  const zmax = Math.max(...zs);
  const zmin = Math.min(...zs);
  const passes = Math.max(1, Math.ceil((zmax - zmin) / HEADER));
  const xRange = (z) => {
    let lo = Infinity;
    let hi = -Infinity;
    for (let i = 0; i < plan.length; i++) {
      const [ax, az] = plan[i];
      const [bx, bz] = plan[(i + 1) % plan.length];
      if ((az - z) * (bz - z) > 0 || az === bz) continue;
      const x = ax + ((z - az) / (bz - az)) * (bx - ax);
      lo = Math.min(lo, x);
      hi = Math.max(hi, x);
    }
    return [lo, hi];
  };
  const bands = [];
  for (let k = 0; k < passes; k++) {
    const zc = zmax - HEADER * (k + 0.5);
    let lo = Infinity;
    let hi = -Infinity;
    for (const dz of [-0.45, 0, 0.45]) {
      const [a, b] = xRange(Math.min(zmax - 1e-3, Math.max(zmin + 1e-3, zc + dz * HEADER)));
      lo = Math.min(lo, a);
      hi = Math.max(hi, b);
    }
    if (!Number.isFinite(lo)) [lo, hi] = [-0.4, 0.4];
    bands.push({ zc, lo: lo + INSET, hi: hi - INSET, dir: k % 2 ? -1 : 1 });
  }
  for (let k = 0; k + 1 < passes; k++) {
    if (bands[k].dir > 0) bands[k].hi = bands[k + 1].hi = Math.max(bands[k].hi, bands[k + 1].hi);
    else bands[k].lo = bands[k + 1].lo = Math.min(bands[k].lo, bands[k + 1].lo);
  }
  const segs = [];
  let total = 0;
  bands.forEach((band, k) => {
    const x0 = band.dir > 0 ? band.lo : band.hi;
    const x1 = band.dir > 0 ? band.hi : band.lo;
    band.s0 = total;
    band.x0 = x0;
    segs.push({ line: true, s: total, len: Math.abs(x1 - x0), x0, z: band.zc, dir: band.dir });
    total += Math.abs(x1 - x0);
    if (k + 1 < passes) {
      const r = HEADER / 2;
      segs.push({ line: false, s: total, len: Math.PI * r, cx: x1, cz: band.zc - r, r, dir: band.dir });
      total += Math.PI * r;
    }
  });
  const at = (s) => {
    const q = Math.min(Math.max(0, s), total - 1e-6);
    let seg = segs[0];
    for (const g of segs) if (g.s <= q) seg = g;
    const d = q - seg.s;
    let x;
    let z;
    let vx;
    let vz;
    if (seg.line) {
      [x, z, vx, vz] = [seg.x0 + seg.dir * d, seg.z, seg.dir, 0];
    } else {
      const phi = Math.PI / 2 - (seg.dir > 0 ? 1 : -1) * (d / seg.r);
      x = seg.cx + seg.r * Math.cos(phi);
      z = seg.cz + seg.r * Math.sin(phi);
      vx = seg.dir > 0 ? Math.sin(phi) : -Math.sin(phi);
      vz = seg.dir > 0 ? -Math.cos(phi) : Math.cos(phi);
    }
    const [wx, wz] = toWorld(x, z);
    const [dx, dz] = toWorld(vx, vz);
    return [wx, wz, Math.atan2(-dz, dx)];
  };

  const rows = island.crop?.object3d ?? null;
  if (rows?.material) {
    rows.material.vertexColors = false;
    rows.material.color.set(PALETTE.straw);
    rows.material.needsUpdate = true;
  }
  const plants = [];
  if (rows?.isInstancedMesh) {
    const m = new THREE.Matrix4();
    const p = new THREE.Vector3();
    const q = new THREE.Quaternion();
    const sc = new THREE.Vector3();
    for (let i = 0; i < rows.count; i++) {
      rows.getMatrixAt(i, m);
      m.decompose(p, q, sc);
      const [px, pz] = toPlan([p.x, p.z]);
      const k = Math.min(passes - 1, Math.max(0, Math.floor((zmax - pz) / HEADER)));
      const band = bands[k];
      const s = band.s0 + band.dir * (px - band.x0);
      plants.push({ i, s, full: m.clone(), cut: new THREE.Matrix4().compose(p.clone(), q.clone(), new THREE.Vector3(sc.x * 0.8, sc.y * 0.14, sc.z * 0.8)), p: p.clone(), q: q.clone(), sc: sc.clone() });
    }
    plants.sort((a, b) => a.s - b.s);
  }
  let cutUpTo = 0;
  const setCut = (s) => {
    if (!rows) return;
    let changed = false;
    while (cutUpTo < plants.length && plants[cutUpTo].s <= s) {
      rows.setMatrixAt(plants[cutUpTo].i, plants[cutUpTo].cut);
      cutUpTo++;
      changed = true;
    }
    if (changed) rows.instanceMatrix.needsUpdate = true;
  };
  const grown = new THREE.Matrix4();
  const grownScale = new THREE.Vector3();
  const regrow = (k) => {
    if (!rows) return;
    const n = Math.max(1, plants.length);
    plants.forEach((pl, j) => {
      const f = kit.ease((k - 0.6 * (j / n)) / 0.4);
      if (f >= 1) rows.setMatrixAt(pl.i, pl.full);
      else rows.setMatrixAt(pl.i, grown.compose(pl.p, pl.q, grownScale.set(pl.sc.x * (0.8 + 0.2 * f), pl.sc.y * (0.14 + 0.86 * f), pl.sc.z * (0.8 + 0.2 * f))));
    });
    rows.instanceMatrix.needsUpdate = true;
    if (k >= 1) cutUpTo = 0;
  };

  const harvester = combine(THREE, kit, { len: 0.4, header: HEADER });
  const cart = grainCart(THREE, kit, { len: 0.3 });
  const stream = grainStream(THREE, kit, { count: 26, size: 0.011, speed: 1.6, arc: 0.05 });
  group.add(harvester.group, cart, stream.mesh);
  const HEAD = 0.21;

  const days = num(calc.dias_de_cosecha);
  const railFrom = [-0.78, 0.02, 0.92];
  const railLen = 1.05;
  let fill = null;
  let nodes = null;
  let nodeCount = 0;
  if (days != null && days > 0) {
    const rail = new THREE.Mesh(kit.own(new THREE.BoxGeometry(railLen, 0.012, 0.012).translate(railLen / 2, 0, 0)), kit.light(accent, 0.35));
    rail.position.set(...railFrom);
    fill = new THREE.Mesh(kit.own(new THREE.BoxGeometry(1, 0.022, 0.022).translate(0.5, 0, 0)), kit.light(accent, 1));
    fill.position.set(...railFrom);
    group.add(rail, fill);
    nodeCount = Math.min(12, Math.round(days));
    if (nodeCount >= 1 && Math.round(days) <= 12) {
      nodes = new THREE.InstancedMesh(kit.own(new THREE.OctahedronGeometry(0.03, 0)), kit.light(PALETTE.white, 1), nodeCount);
      nodes.frustumCulled = false;
      for (let i = 0; i < nodeCount; i++) nodes.setColorAt(i, new THREE.Color(PALETTE.muted));
      group.add(nodes);
    }
  }

  const tons = num(calc.toneladas) ?? num(data.lote?.calculos?.toneladas);
  if (tons != null) {
    const crop = data.lote?.cultivo ? String(data.lote.cultivo) : null;
    group.add(kit.counter(tons, { unit: 't', decimals: 0, sub: crop, color: PALETTE.gold, pct: 5.2, at: [-0.62, 0.62, -0.42], duration: 1.6, delay: 0.35 }));
  }
  if (days != null) {
    const dx = railFrom[0] + railLen + 0.06;
    const deep = island.outline.some(([x, z]) => x > dx - 0.1 && z > 0.55);
    group.add(kit.counter(days, { unit: days === 1 ? 'día' : 'días', decimals: Number.isInteger(days) ? 0 : 1, sub: 'de cosecha', color: accent, align: 'left', at: [dx, deep ? -0.24 : -0.03, railFrom[2]], duration: 1.1, delay: 0.55 }));
  }
  const perDay = num(calc.toneladas_por_dia);
  if (perDay != null) {
    const ha = num(log.cosechadora_ha_dia);
    group.add(kit.counter(perDay, { unit: 't/día', decimals: 0, sub: ha != null ? `cosechadora ${kit.formatUnit(ha, 'ha/día', asWritten(ha))}` : null, color: PALETTE.lime, at: [0.62, 0.66, -0.55], duration: 1.4, delay: 0.75 }));
  }

  const SPEED = Math.min(0.3, Math.max(0.06, (total - START) / HARVEST_S));
  const harvestS = Math.max(1, (total - START) / SPEED);
  const period = harvestS + REGROW_S;
  const tipLocal = new THREE.Vector3();
  const tip = [0, 0, 0];
  const hopper = [0, 0, 0];
  const color = new THREE.Color();
  const UP = new THREE.Vector3(0, 1, 0);
  const mtx = new THREE.Matrix4();
  const spin = new THREE.Quaternion();
  const size = new THREE.Vector3();
  let lastCycle = 0;

  return {
    object3d: group,
    update(t, dt, live) {
      const time = Math.max(0, live.since);
      const cycle = Math.floor(time / period);
      const local = time - cycle * period;
      if (cycle !== lastCycle) {
        lastCycle = cycle;
        regrow(1);
      }
      const driving = local < harvestS;
      const k = driving ? 0 : (local - harvestS) / REGROW_S;
      const s = driving ? START + local * SPEED : k < 0.5 ? total : START;
      const [x, z, yaw] = at(s);
      harvester.group.position.set(x, 0, z);
      harvester.group.rotation.y = yaw;
      harvester.group.scale.setScalar(driving ? 1 : Math.max(1e-3, kit.ease(Math.abs(k - 0.5) * 2)));
      harvester.reel.rotation.z = -t * 5;
      if (driving) setCut(s + HEAD);
      else regrow(k);
      const progress = driving ? Math.min(1, (s + HEAD) / total) : 1 - kit.ease(k);

      const [cx, cz, cyaw] = at(Math.max(0, s - LAG));
      cart.position.set(cx, 0, cz);
      cart.rotation.y = cyaw;
      cart.scale.setScalar(harvester.group.scale.x);
      const swing = Math.min(1, Math.max(0, (live.since - 0.6) / 0.6));
      harvester.auger.rotation.y = -Math.PI / 2 - swing * 0.75;
      tipLocal.set(0, -harvester.augerDrop, harvester.augerLength).applyAxisAngle(UP, harvester.auger.rotation.y).add(harvester.auger.position);
      tipLocal.applyAxisAngle(UP, yaw);
      tip[0] = x + tipLocal.x; tip[1] = tipLocal.y; tip[2] = z + tipLocal.z;
      hopper[0] = cx - Math.cos(cyaw) * 0.058; hopper[1] = 0.125; hopper[2] = cz + Math.sin(cyaw) * 0.058;
      stream.update(t, driving ? swing * (0.75 + 0.25 * live.voice) : 0, tip, hopper);

      if (fill) fill.scale.x = Math.max(1e-4, railLen * progress * kit.easeOut((live.since - 0.5) / 0.8));
      if (nodes) {
        for (let i = 0; i < nodeCount; i++) {
          const nx = railFrom[0] + (railLen * (i + 1)) / nodeCount;
          const reached = progress * nodeCount >= i + 1 - 1e-6;
          const current = !reached && progress * nodeCount > i;
          const grow = kit.easeOut((live.since - 0.5 - i * 0.08) / 0.4);
          const pulse = current ? 1.25 + 0.25 * Math.sin(t * 5) + 0.4 * live.voice : 1;
          tipLocal.set(nx, railFrom[1], railFrom[2]);
          mtx.compose(tipLocal, spin.setFromAxisAngle(UP, t * 0.8), size.setScalar(Math.max(1e-4, grow * pulse)));
          nodes.setMatrixAt(i, mtx);
          nodes.setColorAt(i, color.set(reached ? accent : current ? PALETTE.white : PALETTE.muted));
        }
        nodes.instanceMatrix.needsUpdate = true;
        if (nodes.instanceColor) nodes.instanceColor.needsUpdate = true;
      }
    },
    dispose() {
    },
  };
}
