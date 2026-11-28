import { smooth, ribbon, dashes, truckFleet, ship, grainStream, terminal } from './_props-a.js';
import { asWritten, short } from './_props-c.js';

const FILL_S = 34;
const SAIL_S = 5;
const TRUCK_S = 6.5;
const QUAY_Z = 0.08;

export default function create({ THREE, kit, data, accent, quality }) {
  const { PALETTE } = kit;
  const num = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const puerto = data.logistica?.puerto ?? {};
  const calc = data.logistica?.calculos ?? {};
  const sym = data.simbolo_moneda || 'US$';
  const group = new THREE.Group();

  const b = kit.batch();
  kit.island([[-0.96, -0.55], [-0.3, -0.64], [0.6, -0.6], [0.97, -0.42], [0.97, 0.62], [-0.96, 0.62]], { b, sides: PALETTE.earth });
  kit.patch([[-0.96, QUAY_Z + 0.02], [0.97, QUAY_Z + 0.02], [0.97, 0.62], [-0.96, 0.62]], { b, color: PALETTE.water, y: 0.004 });
  kit.patch([[-0.7, -0.5], [0.75, -0.5], [0.75, QUAY_Z], [-0.7, QUAY_Z]], { b, color: PALETTE.sand, y: 0.003 });
  b.add(new THREE.BoxGeometry(1.5, 0.022, 0.05), { color: PALETTE.metal, at: [0.02, 0.011, QUAY_Z]});
  const term = terminal(THREE, kit, b, -0.32, -0.33, { cols: 4, rows: 2, r: 0.06, h: 0.44, towardX: 0.42, galleryZ: 0.33 });
  b.add(new THREE.BoxGeometry(1.2, 0.03, 0.035), { color: PALETTE.steel, at: [0.12, term.galleryEnd[1], QUAY_Z - 0.03] });
  for (const x of [-0.42, 0.12, 0.66]) b.add(new THREE.BoxGeometry(0.025, term.galleryEnd[1], 0.025), { color: PALETTE.metal, at: [x, term.galleryEnd[1] / 2, QUAY_Z - 0.03] });
  const road = smooth(THREE, [[-0.97, -0.05], [-0.6, -0.08], [-0.05, -0.08], [0.35, -0.12]], 24);
  ribbon(THREE, b, road, { width: 0.09, color: PALETTE.road, y: 0.006 });
  dashes(THREE, b, road, { every: 0.08, length: 0.03, y: 0.008 });
  kit.shed(b, 0.5, -0.36, { w: 0.24, d: 0.16, h: 0.12 });
  kit.tree(b, 0.82, -0.45, { h: 0.2 });
  kit.tree(b, -0.86, -0.4, { h: 0.18 });
  group.add(b.mesh());

  const lb = kit.batch();
  lb.add(new THREE.BoxGeometry(0.06, 0.5, 0.06), { color: PALETTE.white, at: [0, 0.25, -0.02] });
  lb.add(new THREE.BoxGeometry(0.062, 0.03, 0.062), { color: accent, at: [0, 0.44, -0.02] });
  lb.add(new THREE.BoxGeometry(0.04, 0.035, 0.3), { color: PALETTE.white, at: [0, 0.47, 0.13] });
  lb.add(new THREE.CylinderGeometry(0.012, 0.01, 0.2, 6), { color: PALETTE.amber, at: [0, 0.37, 0.27] });
  for (const s of [-1, 1]) lb.add(new THREE.BoxGeometry(0.09, 0.025, 0.03), { color: PALETTE.steel, at: [0, 0.012, -0.02 + s * 0.03] });
  const loader = new THREE.Group();
  loader.add(lb.mesh());
  loader.position.set(0, 0, QUAY_Z - 0.04);
  group.add(loader);
  const spoutLow = [0, 0.27, QUAY_Z + 0.23];

  const vessel = ship(THREE, kit, { len: 1.05, beam: 0.2, depth: 0.1, holds: 5 });
  const shipZ = QUAY_Z + 0.24;
  vessel.group.position.set(0.05, 0, shipZ);
  group.add(vessel.group);
  const pour = grainStream(THREE, kit, { count: 26, size: 0.017, speed: 1.8, spread: 0.012 });
  group.add(pour.mesh);

  const fleetSize = quality === 'low' ? 2 : 3;
  const fleet = truckFleet(THREE, kit, fleetSize, { len: 0.24 });
  group.add(fleet.mesh);
  const curve = new THREE.CatmullRomCurve3(road.map(([x, z]) => new THREE.Vector3(x, 0.008, z)));

  const km = num(puerto.km);
  const name = puerto.nombre ? short(puerto.nombre, 40).replace(/^./, (c) => c.toUpperCase()) : null;
  if (km != null) {
    group.add(kit.counter(km, { unit: 'km', decimals: asWritten(km), sub: name, color: accent, pct: 5.2, at: [-0.4, 0.7, -0.4], duration: 1.2, delay: 0.4 }));
  } else if (name) {
    group.add(kit.label(name, { color: accent, at: [-0.4, 0.7, -0.4], delay: 0.4 }));
  }
  const pct = num(calc.flete_puerto_pct_del_precio);
  const perT = num(puerto.flete_us_t);
  if (pct != null) {
    group.add(kit.counter(pct, { unit: '%', decimals: Number.isInteger(pct) ? 0 : 1, sub: perT != null ? `del precio · flete ${kit.formatNumber(perT, asWritten(perT))} ${sym}/t` : 'del precio en flete', color: PALETTE.gold, at: [0.55, 0.62, 0.1], duration: 1.3, delay: 0.7 }));
  } else if (perT != null) {
    group.add(kit.label(`${kit.formatNumber(perT, asWritten(perT))} ${sym}/t`, { sub: 'flete', color: PALETTE.gold, at: [0.55, 0.62, 0.1], delay: 0.7 }));
  }

  const period = FILL_S + SAIL_S;
  const tmp = new THREE.Vector3();
  const tan = new THREE.Vector3();
  return {
    object3d: group,
    update(t, dt, live) {
      const time = live.since + FILL_S * 0.12;
      const k = (time % period) / period;
      const fillPart = FILL_S / period;
      let f;
      let x = 0.05;
      let s = 1;
      if (k < fillPart) {
        f = k / fillPart;
      } else {
        const q = (k - fillPart) / (1 - fillPart);
        if (q < 0.5) {
          f = 1;
          x = 0.05 + kit.ease(q * 2) * 0.9;
          s = 1 - kit.ease(q * 2);
        } else {
          f = 0;
          x = 0.05 - (1 - kit.ease((q - 0.5) * 2)) * 0.9;
          s = kit.ease((q - 0.5) * 2);
        }
      }
      vessel.fill(f);
      vessel.group.position.set(x, 0.04 - 0.045 * f + 0.004 * Math.sin(t * 1.4), shipZ);
      vessel.group.scale.setScalar(Math.max(1e-3, s));
      vessel.group.rotation.x = 0.012 * Math.sin(t * 1.1);
      const holds = vessel.holdX.length;
      const hold = Math.min(holds - 1, Math.floor(f * holds));
      const target = vessel.holdX[holds - 1 - hold] + 0.05;
      const filling = k < fillPart && f < 0.999;
      loader.position.x += (target - loader.position.x) * Math.min(1, dt * 2.5);
      const lx = loader.position.x;
      pour.update(t, filling ? kit.easeOut((live.since - 0.6) / 0.5) * (0.8 + 0.2 * live.voice) : 0,
        [lx + spoutLow[0], spoutLow[1], spoutLow[2]], [lx, vessel.group.position.y + vessel.deckY, shipZ]);
      for (let i = 0; i < fleetSize; i++) {
        const u = ((live.since + TRUCK_S * 0.4) / TRUCK_S + i / fleetSize) % 1;
        curve.getPointAt(u, tmp);
        curve.getTangentAt(u, tan);
        const grow = Math.min(1, u / 0.08, (1 - u) / 0.08) * kit.easeOut((live.since - 0.2 - i * 0.1) / 0.5);
        fleet.place(i, tmp.x, 0.008, tmp.z, Math.atan2(-tan.z, tan.x), grow);
      }
      fleet.commit();
    },
    dispose() {
    },
  };
}
