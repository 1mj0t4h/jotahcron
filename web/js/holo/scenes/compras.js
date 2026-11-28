import { num, text, money, roundedRect, coinGeometry, instanced, sack, tagGeometry, farmhouse } from './_props-b.js';
import { short } from './_props-c.js';

const LOTS = [
  [-0.7, -0.52, '#5cc74a', 0],
  [0.62, -0.58, '#e8c860', 0],
  [-0.84, 0.2, '#9be05a', 90],
  [0.8, 0.02, '#c4f25a', 90],
  [0.0, 0.6, '#5cc74a', 0],
];

export default function create({ THREE, kit, data, accent, quality }) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const cc = data.finanzas?.compra_conjunta ?? {};
  const calc = data.finanzas?.calculos?.compra_conjunta ?? {};
  const discount = num(cc.descuento_pct);
  const items = Array.isArray(cc.rubros) ? cc.rubros.map(text).filter(Boolean) : [];
  const saveHa = num(calc.ahorro_us_ha);
  const saveTotal = num(calc.ahorro_total_us);
  const HUB = [0, -0.06];

  const b = kit.batch();
  kit.island(roundedRect(0.8, 0.66, 0.26, { cx: HUB[0], cz: HUB[1], seg: 4 }), { b, thickness: 0.12 });
  kit.patch(roundedRect(0.5, 0.4, 0.12, { cx: HUB[0], cz: HUB[1] }), { b, color: PALETTE.sand, y: 0.003 });
  kit.shed(b, HUB[0] - 0.08, HUB[1] - 0.08, { w: 0.3, d: 0.18, h: 0.13, color: PALETTE.blue });
  kit.silo(b, HUB[0] + 0.18, HUB[1] - 0.12, { r: 0.05, h: 0.24 });
  LOTS.forEach(([x, z, crop, angle], i) => {
    const w = 0.44;
    const d = 0.32;
    kit.island(roundedRect(w, d, 0.08, { cx: x, cz: z }), { b, thickness: 0.09 });
    const soil = [[x - w / 2 + 0.04, z - d / 2 + 0.04], [x + w / 2 - 0.04, z - d / 2 + 0.04], [x + w / 2 - 0.04, z + d / 2 - 0.04], [x - w / 2 + 0.04, z + d / 2 - 0.04]];
    kit.patch(soil, { b, color: PALETTE.soil });
    const along = angle === 0;
    const rows = along ? 5 : 7;
    for (let r = 0; r < rows; r++) {
      const f = (r + 0.5) / rows;
      const at = along ? [x, 0.018, z - d / 2 + 0.05 + f * (d - 0.1)] : [x - w / 2 + 0.05 + f * (w - 0.1), 0.018, z];
      b.add(new THREE.BoxGeometry(along ? w - 0.1 : 0.026, 0.03, along ? 0.026 : d - 0.1), { color: crop, at });
    }
    if (i % 2 === 0) farmhouse(THREE, kit, b, x + (x < 0 ? -0.15 : 0.15), z + 0.17, { s: 0.9 });
    else kit.tree(b, x + (x < 0 ? -0.17 : 0.17), z - 0.13, { h: 0.14 });
  });
  group.add(b.mesh());

  const mine = LOTS[LOTS.length - 1];
  const ring = roundedRect(0.48, 0.36, 0.1, { cx: mine[0], cz: mine[1] }).map(([x, z]) => [x, 0.02, z]);
  group.add(kit.path(ring, { color: accent, radius: 0.007, closed: true, sharp: true, period: 5, delay: 0.3 }).object3d);

  const arcs = LOTS.map(([x, z], i) => {
    const dx = HUB[0] - x;
    const dz = HUB[1] - z;
    const len = Math.hypot(dx, dz) || 1;
    const from = [x + (dx / len) * 0.12, 0.04, z + (dz / len) * 0.1];
    const to = [HUB[0] - (dx / len) * 0.22, 0.1, HUB[1] - (dz / len) * 0.18];
    const a = kit.arc(from, to, { height: 0.3, color: i === LOTS.length - 1 ? accent : PALETTE.white, radius: 0.005, marker: false, delay: 0.4 + i * 0.08 });
    a.object3d.children[0].material.opacity = i === LOTS.length - 1 ? 0.85 : 0.45;
    group.add(a.object3d);
    return a.curve;
  });
  const orders = instanced(THREE, kit, kit.own(new THREE.BoxGeometry(0.06, 0.008, 0.045)), LOTS.length, { color: PALETTE.white, glow: 0.4 });
  const coins = saveHa != null || saveTotal != null ? instanced(THREE, kit, coinGeometry(THREE, kit, { r: 0.028 }), LOTS.length * 2, { color: PALETTE.gold, glow: 0.4 }) : null;
  group.add(orders);
  if (coins) group.add(coins);

  const sb = kit.batch();
  sack(THREE, kit, sb, 0, 0, 0, { color: PALETTE.white, h: 1 });
  const sackGeo = sb.geometry();
  const SACKS = [[0.06, 0, 0.12], [0.15, 0, 0.12], [0.105, 0.075, 0.12], [0.06, 0, 0.2], [0.15, 0, 0.2]];
  const sacks = new THREE.InstancedMesh(sackGeo, kit.mat(PALETTE.white), SACKS.length);
  const sackColors = [PALETTE.sand, PALETTE.white, PALETTE.sand, PALETTE.cyan, PALETTE.white];
  sackColors.forEach((c, i) => sacks.setColorAt(i, new THREE.Color(c)));
  sacks.frustumCulled = false;
  group.add(sacks);

  let tag = null;
  const TAG_Y = 0.6;
  if (discount != null) {
    tag = new THREE.Group();
    tag.position.set(HUB[0] - 0.1, TAG_Y, HUB[1]);
    const plate = new THREE.Mesh(tagGeometry(THREE, kit, { w: 0.3, h: 0.15 }), kit.mat(accent, { glow: 0.35 }));
    plate.rotation.z = -0.35;
    const thread = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.003, 0.003, 0.2, 4).translate(0, 0.1, 0)), kit.light(PALETTE.white, 0.7));
    tag.add(plate, thread);
    group.add(tag);
  }

  if (discount != null) {
    const sub = items.length ? short(items.join(', '), 40) : 'en insumos';
    group.add(kit.label(kit.formatDelta(-Math.abs(discount), '%'), { sub, color: accent, pct: 5.2, at: [HUB[0] + 0.12, TAG_Y + 0.16, HUB[1]], delay: 0.8 }));
  }
  group.add(kit.label(text(data.lote?.nombre) ? short(data.lote.nombre, 18) : 'tu lote', { color: accent, pct: 4, mark: false, at: [mine[0] - 0.29, 0.0, mine[1] + 0.06], align: 'right', delay: 0.6 }));
  if (saveHa != null || saveTotal != null) {
    const sub = saveHa != null && saveTotal != null ? `ahorro · ${money(kit, data, saveTotal)} en total` : 'ahorro';
    const per = saveHa != null;
    group.add(kit.counter(per ? saveHa : saveTotal, { format: (v) => (per ? money(kit, data, v, 'ha') : money(kit, data, v)), sub, color: accent, pct: 5, at: [0.05, -0.6, 0.74], delay: 1.3, duration: 1.6 }));
  }

  const P = 6;
  const START = 0.9;
  const FLY = 1.1;
  const dummy = new THREE.Object3D();
  const v = new THREE.Vector3();
  return {
    object3d: group,
    update(t, dt, live) {
      const running = live.since > START;
      const u = running ? (live.since - START) % P : -1;
      let arrived = 0;
      arcs.forEach((curve, i) => {
        const k = (u - i * 0.3) / FLY;
        if (k >= 1) arrived++;
        const s = k > 0 && k < 1 ? Math.min(1, k * 8, (1 - k) * 8) : 0;
        curve.getPointAt(kit.clamp01(k), v);
        dummy.position.copy(v);
        dummy.rotation.set(0.4 * Math.sin(k * 8), k * 4 + i, 0);
        dummy.scale.setScalar(Math.max(1e-4, s));
        dummy.updateMatrix();
        orders.setMatrixAt(i, dummy.matrix);
      });
      orders.instanceMatrix.needsUpdate = true;
      const fold = u > P - 0.5 ? (P - u) / 0.5 : 1;
      SACKS.forEach(([x, y, z], i) => {
        const on = running && i < arrived ? 1 : 0;
        dummy.position.set(HUB[0] + x, y, HUB[1] + z);
        dummy.rotation.set(0, i * 0.7, 0);
        dummy.scale.setScalar(Math.max(1e-4, 0.095 * on * fold * (1 + 0.04 * Math.sin(t * 4 + i))));
        dummy.updateMatrix();
        sacks.setMatrixAt(i, dummy.matrix);
      });
      sacks.instanceMatrix.needsUpdate = true;
      if (tag) {
        const drop = kit.ease((u - 2.6) / 0.35) * (1 - kit.ease((u - (P - 0.6)) / 0.5));
        const bounce = drop > 0.98 ? 0.012 * Math.sin((u - 2.95) * 18) * Math.exp(-(u - 2.95) * 4) : 0;
        tag.position.y = TAG_Y - 0.09 * drop + bounce + 0.008 * Math.sin(t * 1.7);
        tag.rotation.z = 0.06 * Math.sin(t * 1.3) + 0.04 * live.voice * Math.sin(t * 9);
        tag.rotation.y = 0.25 * Math.sin(t * 0.6);
      }
      if (coins) {
        arcs.forEach((curve, i) => {
          for (let j = 0; j < 2; j++) {
            const k = (u - 3.0 - i * 0.12 - j * 0.25) / FLY;
            const s = k > 0 && k < 1 ? Math.min(1, k * 8, (1 - k) * 6) : 0;
            curve.getPointAt(kit.clamp01(1 - k), v);
            dummy.position.set(v.x, v.y + 0.03, v.z);
            dummy.rotation.set(Math.PI / 2, k * 10, 0);
            dummy.scale.setScalar(Math.max(1e-4, s));
            dummy.updateMatrix();
            coins.setMatrixAt(i * 2 + j, dummy.matrix);
          }
        });
        coins.instanceMatrix.needsUpdate = true;
      }
    },
    dispose() {
    },
  };
}
