import { siloBags, bagger, truckFleet, grainStream, smooth, ribbon } from './_props-a.js';
import { asWritten } from './_props-c.js';

const BAG_S = 1.3;
const BAG_GAP_S = 0.45;
const MAX_BAGS = 8;
const TRUCK_S = 9;

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const num = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const log = data.logistica ?? {};
  const calc = log.calculos ?? {};
  const sym = data.simbolo_moneda || 'US$';
  const group = new THREE.Group();

  const b = kit.batch();
  kit.island([[-0.92, -0.5], [-0.2, -0.62], [0.7, -0.58], [0.95, -0.3], [0.92, 0.55], [0.1, 0.66], [-0.85, 0.56], [-0.97, 0.1]], { b });
  kit.patch([[-0.85, -0.5], [0.62, -0.52], [0.62, -0.08], [-0.85, -0.08]], { b, color: PALETTE.sand, y: 0.003 });
  kit.patch([[-0.72, 0.0], [0.82, 0.0], [0.82, 0.56], [-0.72, 0.56]], { b, color: PALETTE.straw, y: 0.003 });
  const silos = [[-0.62, -0.32, 0.085, 0.46], [-0.4, -0.32, 0.085, 0.46], [-0.18, -0.32, 0.085, 0.46], [0.04, -0.32, 0.075, 0.38]];
  for (const [x, z, r, h] of silos) kit.silo(b, x, z, { r, h });
  b.add(new THREE.BoxGeometry(0.72, 0.03, 0.05), { color: PALETTE.steel, at: [-0.29, 0.5, -0.32] });
  b.add(new THREE.BoxGeometry(0.08, 0.6, 0.09), { color: PALETTE.white, at: [0.2, 0.3, -0.36] });
  b.add(new THREE.BoxGeometry(0.082, 0.03, 0.092), { color: PALETTE.amber, at: [0.2, 0.55, -0.36] });
  kit.shed(b, 0.42, -0.34, { w: 0.22, d: 0.16, h: 0.12 });
  ribbon(THREE, b, smooth(THREE, [[-0.95, -0.12], [0.0, -0.14], [0.9, -0.12]], 12), { width: 0.1, color: PALETTE.road, y: 0.005 });
  kit.tree(b, 0.78, -0.42, { h: 0.2 });
  kit.tree(b, -0.9, 0.38, { h: 0.18 });
  group.add(b.mesh());

  const bandGeo = kit.own(new THREE.CylinderGeometry(1, 1, 1, 14, 1, true).translate(0, 0.5, 0));
  const bands = silos.map(([x, z, r, h], i) => {
    const m = new THREE.Mesh(bandGeo, kit.light(accent, 0.55, { side: THREE.DoubleSide }));
    m.position.set(x, 0.004, z);
    m.scale.set(r * 1.08, 1e-3, r * 1.08);
    group.add(m);
    return { m, h: h * (0.92 - 0.08 * (i % 2)), delay: 0.3 + i * 0.4 };
  });

  const bagsNeeded = num(calc.silobolsas);
  const drawn = Math.max(0, Math.min(MAX_BAGS, Math.round(bagsNeeded ?? 0)));
  const bags = drawn ? siloBags(THREE, kit, drawn, { r: 0.045 }) : null;
  const bagLen = 1.15;
  const bagX = -0.6;
  const rowsZ = Array.from({ length: drawn }, (_, i) => (drawn === 1 ? 0.28 : 0.08 + (0.42 * i) / Math.max(1, drawn - 1)));
  const machine = bagger(THREE, kit, { size: 0.12 });
  if (bags) group.add(bags.mesh, machine);
  const sensorGeo = kit.own(new THREE.OctahedronGeometry(0.014, 0));
  const sensors = drawn ? new THREE.InstancedMesh(sensorGeo, kit.light(PALETTE.lime, 1), drawn * 2) : null;
  if (sensors) {
    sensors.frustumCulled = false;
    group.add(sensors);
  }

  const fleet = truckFleet(THREE, kit, 1, { len: 0.3 });
  const stream = grainStream(THREE, kit, { count: 20, size: 0.012, speed: 1.4 });
  group.add(fleet.mesh, stream.mesh);
  const pitX = 0.2;

  const tons = num(calc.toneladas) ?? num(data.lote?.calculos?.toneladas);
  if (tons != null) {
    group.add(kit.counter(tons, { unit: 't', decimals: 0, sub: data.lote?.cultivo ? String(data.lote.cultivo) : null, color: PALETTE.gold, pct: 5.2, at: [-0.4, 0.66, -0.34], duration: 1.6, delay: 0.35 }));
  }
  const bagT = num(log.silobolsa_t);
  if (bagsNeeded != null) {
    group.add(kit.counter(bagsNeeded, {
      format: (v) => `${kit.formatNumber(Math.round(v))} ${Math.round(v) === 1 ? 'silobolsa' : 'silobolsas'}`,
      sub: bagT != null ? `de ${kit.formatUnit(bagT, 't')} cada una` : null, color: accent, at: [0.25, -0.32, 0.72], duration: Math.min(3, 0.4 + drawn * (BAG_GAP_S + 0.1)), delay: 0.5,
    }));
  }
  const cost = num(calc.guardar_en_bolsa_total_us);
  if (cost != null) {
    const perT = num(log.silobolsa_costo_us_t);
    group.add(kit.counter(cost, { format: (v) => kit.formatMoney(Math.round(v), sym), sub: perT != null ? `guardar · ${kit.formatNumber(perT, asWritten(perT))} ${sym}/t` : 'guardar en bolsa', color: PALETTE.lime, at: [0.5, 0.74, -0.3], duration: 1.6, delay: 0.9 }));
  }

  const dummy = new THREE.Object3D();
  const truckFrom = -1.0;
  const truckTo = 1.0;
  const lane = -0.12;
  return {
    object3d: group,
    update(t, dt, live) {
      for (const band of bands) {
        const p = kit.easeOut((live.since - band.delay) / 2.6);
        band.m.scale.y = Math.max(1e-3, band.h * p * (1 + 0.03 * live.voice));
      }
      if (bags) {
        let active = -1;
        rowsZ.forEach((z, i) => {
          const p = kit.ease((live.since - 0.35 - i * BAG_GAP_S) / BAG_S);
          bags.place(i, bagX, z, bagLen * p);
          if (p > 0 && p < 1) active = i;
          else if (p >= 1 && active < 0) active = i;
        });
        bags.commit();
        const i = Math.max(0, active);
        const p = kit.ease((live.since - 0.35 - i * BAG_GAP_S) / BAG_S);
        machine.position.set(bagX + bagLen * p + 0.04, 0, rowsZ[i]);
        machine.scale.setScalar(Math.max(1e-3, kit.easeOut((live.since - 0.3) / 0.4)));
        rowsZ.forEach((z, j) => {
          const laid = kit.ease((live.since - 0.35 - j * BAG_GAP_S) / BAG_S) >= 1;
          for (let k = 0; k < 2; k++) {
            const u = (t * 0.12 + k * 0.5 + j * 0.17) % 1;
            dummy.position.set(bagX + 0.05 + u * (bagLen - 0.1), 0.082, z);
            dummy.rotation.set(0, t * 2, 0);
            dummy.scale.setScalar(laid ? 1 + 0.6 * live.voice : 1e-4);
            dummy.updateMatrix();
            sensors.setMatrixAt(j * 2 + k, dummy.matrix);
          }
        });
        sensors.instanceMatrix.needsUpdate = true;
      }
      const k = ((live.since + TRUCK_S * 0.22) / TRUCK_S) % 1;
      const ease = kit.ease;
      const x = k < 0.3 ? truckFrom + (pitX + 0.1 - truckFrom) * ease(k / 0.3) : k < 0.7 ? pitX + 0.1 : pitX + 0.1 + (truckTo - pitX - 0.1) * ease((k - 0.7) / 0.3);
      const grow = Math.min(1, k / 0.06, (1 - k) / 0.06);
      fleet.place(0, x, 0.006, lane, 0, grow * kit.easeOut((live.since - 0.2) / 0.5));
      fleet.commit();
      const pour = k > 0.33 && k < 0.66 ? Math.min(1, (k - 0.33) / 0.04, (0.66 - k) / 0.04) : 0;
      stream.update(t, pour, [x - 0.14, 0.1, lane], [pitX - 0.02, 0.0, lane - 0.12]);
    },
    dispose() {
    },
  };
}
