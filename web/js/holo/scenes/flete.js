import { smooth, ribbon, dashes, groundCurve, truckFleet, ship } from './_props-a.js';
import { asWritten } from './_props-c.js';

const TRIP_S = 9;

export default function create({ THREE, kit, data, accent, quality }) {
  const { PALETTE } = kit;
  const num = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const log = data.logistica ?? {};
  const acopio = log.acopio ?? {};
  const puerto = log.puerto ?? {};
  const calc = log.calculos ?? {};
  const sym = data.simbolo_moneda || 'US$';
  const group = new THREE.Group();

  const b = kit.batch();
  const land = [[-0.95, -0.5], [-0.3, -0.62], [0.5, -0.58], [0.98, -0.45], [0.98, 0.5], [0.4, 0.6], [-0.5, 0.58], [-0.98, 0.42]];
  kit.island(land, { b });
  const river = [[0.7, -0.53], [0.98, -0.45], [0.98, 0.5], [0.76, 0.56], [0.68, 0.2], [0.74, -0.15]];
  kit.patch(river, { b, color: PALETTE.water, y: 0.004 });

  const lote = data.lote ?? {};
  let contour = Array.isArray(lote.contorno) ? lote.contorno.filter((p) => Array.isArray(p) && p.length >= 2 && p.every(Number.isFinite)) : [];
  if (contour.length < 3) contour = [[0, 0], [1, 0], [1, 1], [0, 1]];
  const us = contour.map((p) => p[0]);
  const vs = contour.map((p) => p[1]);
  const du = Math.max(1e-6, Math.max(...us) - Math.min(...us));
  const dv = Math.max(1e-6, Math.max(...vs) - Math.min(...vs));
  const ratio = num(lote.proporcion) > 0 ? Math.min(2, Math.max(0.5, num(lote.proporcion))) : dv / du;
  const lotSize = 0.5;
  const lw = ratio <= 1 ? lotSize : lotSize / ratio;
  const ld = ratio <= 1 ? lotSize * ratio : lotSize;
  const lotCentre = [-0.62, -0.18];
  const lotPoly = contour.map(([u, v]) => [lotCentre[0] + ((u - Math.min(...us)) / du - 0.5) * lw, lotCentre[1] + ((v - Math.min(...vs)) / dv - 0.5) * ld]);
  kit.patch(lotPoly, { b, color: PALETTE.soil, y: 0.003 });
  kit.treeLine(b, [-0.88, -0.5], [-0.35, -0.55], { count: 6, h: 0.17 });
  const rows = kit.cropRows(lotPoly, { crop: kit.cropKind(lote.cultivo), stage: 1, delay: 0.1 });
  if (rows.object3d.material) {
    rows.object3d.material.vertexColors = false;
    rows.object3d.material.color.set(PALETTE.straw);
    rows.object3d.material.needsUpdate = true;
  }

  const gate = lotPoly.reduce((a, p) => (p[0] + p[1] > a[0] + a[1] ? p : a), lotPoly[0]);
  const road = smooth(THREE, [[gate[0] + 0.03, gate[1] + 0.03], [-0.25, 0.28], [0.05, 0.34], [0.38, 0.18], [0.56, -0.05], [0.66, -0.2]], 64);
  const lengths = [0];
  for (let i = 1; i < road.length; i++) lengths.push(lengths[i - 1] + Math.hypot(road[i][0] - road[i - 1][0], road[i][1] - road[i - 1][1]));
  const roadLen = lengths[lengths.length - 1];
  const kmPort = num(puerto.km);
  const kmAcopio = num(acopio.km);
  const kmDirt = num(acopio.km_de_tierra);
  const share = (km, fallback) => (km != null && kmPort ? Math.min(0.92, Math.max(0.08, km / kmPort)) : fallback);
  const cut = (u) => {
    const target = u * roadLen;
    const i = lengths.findIndex((l) => l >= target);
    return Math.max(1, i < 0 ? road.length - 1 : i);
  };
  const dirtEnd = kmDirt != null && kmDirt > 0 ? cut(share(kmDirt, 0.12)) : 0;
  if (dirtEnd > 0) ribbon(THREE, b, road.slice(0, dirtEnd + 1), { width: 0.09, color: PALETTE.soilLight, y: 0.005 });
  const paved = road.slice(dirtEnd);
  ribbon(THREE, b, paved, { width: 0.1, color: PALETTE.road, y: 0.006 });
  dashes(THREE, b, paved, { every: 0.07, length: 0.03, y: 0.008 });
  const curve = groundCurve(THREE, road, { y: 0.008 });

  const uAcopio = share(kmAcopio, 0.3);
  const pa = curve.getPointAt(uAcopio);
  const ta = curve.getTangentAt(uAcopio);
  const ax = pa.x + ta.z * 0.17;
  const az = pa.z - ta.x * 0.17;
  kit.patch([[ax - 0.14, az - 0.1], [ax + 0.14, az - 0.1], [ax + 0.14, az + 0.1], [ax - 0.14, az + 0.1]], { b, color: PALETTE.sand, y: 0.004 });
  kit.silo(b, ax - 0.085, az - 0.03, { r: 0.05, h: 0.3 });
  kit.silo(b, ax + 0.015, az - 0.03, { r: 0.05, h: 0.3 });
  kit.silo(b, ax + 0.1, az - 0.03, { r: 0.045, h: 0.24 });
  kit.shed(b, ax + 0.0, az + 0.06, { w: 0.16, d: 0.07, h: 0.06 });
  const end = curve.getPointAt(1);
  const px = end.x + 0.0;
  const pz = end.z - 0.14;
  kit.patch([[px - 0.14, pz - 0.14], [px + 0.06, pz - 0.14], [px + 0.06, pz + 0.12], [px - 0.14, pz + 0.12]], { b, color: PALETTE.sand, y: 0.004 });
  for (let i = 0; i < 3; i++) kit.silo(b, px - 0.1 + i * 0.075, pz - 0.06, { r: 0.036, h: 0.34, color: PALETTE.white });
  b.add(new THREE.BoxGeometry(0.06, 0.42, 0.07), { color: PALETTE.metal, at: [px + 0.04, 0.21, pz + 0.04] });
  group.add(b.mesh());
  group.add(rows.object3d);
  const boat = ship(THREE, kit, { len: 0.42, beam: 0.09, depth: 0.05, holds: 3 });
  boat.group.position.set(0.86, 0, 0.02);
  boat.group.rotation.y = Math.PI / 2 + 0.12;
  boat.fill(0.7);
  group.add(boat.group);

  const trucks = num(calc.camiones);
  const fleetSize = Math.max(1, Math.min(quality === 'low' ? 4 : 6, Math.round(trucks ?? 5)));
  const fleet = truckFleet(THREE, kit, fleetSize, { len: 0.21 });
  group.add(fleet.mesh);

  const route = kit.path(road.map(([x, z]) => [x, 0.03, z]), { color: accent, radius: 0.006, period: TRIP_S, marker: false, delay: 0.15 });
  group.add(route.object3d);
  const pinGeo = kit.own(new THREE.CylinderGeometry(0.005, 0.005, 1, 5).translate(0, 0.5, 0));
  const pins = [];
  const addPin = (x, z, top, color) => {
    const pin = new THREE.Mesh(pinGeo, kit.light(color, 0.9));
    pin.position.set(x, 0.01, z);
    group.add(pin);
    pins.push({ pin, top });
  };
  const perTon = (v) => `${kit.formatNumber(v, asWritten(v))} ${sym}/t`;
  const sub = (name, km, tarifa) => [name, km != null ? kit.formatUnit(km, 'km', asWritten(km)) : null, tarifa != null ? perTon(tarifa) : null].filter(Boolean).join(' · ');
  const totalAcopio = num(calc.flete_acopio_total_us);
  const tarifaAcopio = num(acopio.flete_us_t);
  if (totalAcopio != null || kmAcopio != null || tarifaAcopio != null) {
    addPin(ax, az, 0.5, accent);
    const main = totalAcopio != null ? null : kmAcopio != null ? kit.formatUnit(kmAcopio, 'km', asWritten(kmAcopio)) : perTon(tarifaAcopio);
    const options = { sub: sub('acopio', totalAcopio != null ? kmAcopio : null, totalAcopio != null || kmAcopio != null ? tarifaAcopio : null), color: accent, at: [ax, 0.52, az], delay: 0.7 };
    group.add(totalAcopio != null ? kit.counter(totalAcopio, { format: (v) => kit.formatMoney(Math.round(v), sym), duration: 1.5, ...options }) : kit.label(main, options));
  }
  const totalPuerto = num(calc.flete_puerto_total_us);
  const tarifaPuerto = num(puerto.flete_us_t);
  if (totalPuerto != null || kmPort != null || tarifaPuerto != null) {
    addPin(px - 0.03, pz - 0.06, 0.66, PALETTE.gold);
    const main = totalPuerto != null ? null : kmPort != null ? kit.formatUnit(kmPort, 'km', asWritten(kmPort)) : perTon(tarifaPuerto);
    const options = { sub: sub('puerto', totalPuerto != null ? kmPort : null, totalPuerto != null || kmPort != null ? tarifaPuerto : null), color: PALETTE.gold, at: [px - 0.03, 0.68, pz - 0.06], delay: 0.9 };
    group.add(totalPuerto != null ? kit.counter(totalPuerto, { format: (v) => kit.formatMoney(Math.round(v), sym), duration: 1.7, ...options }) : kit.label(main, options));
  }
  if (trucks != null) {
    const cap = num(log.camion_t);
    group.add(kit.counter(trucks, {
      format: (v) => `${kit.formatNumber(Math.round(v))} ${Math.round(v) === 1 ? 'camión' : 'camiones'}`,
      sub: cap != null ? `de ${kit.formatUnit(cap, 't')}` : null, color: PALETTE.white, pct: 5.2, at: [0.2, -0.32, 0.72], duration: 3.2, delay: 0.4,
    }));
  }

  const tmp = new THREE.Vector3();
  const tan = new THREE.Vector3();
  return {
    object3d: group,
    update(t, dt, live) {
      for (const { pin, top } of pins) pin.scale.y = Math.max(1e-3, kit.easeOut((live.since - 0.4) / 0.6) * (top - 0.02));
      const go = live.since + TRIP_S * 0.35;
      for (let i = 0; i < fleetSize; i++) {
        const u = (go / TRIP_S + i / fleetSize) % 1;
        curve.getPointAt(u, tmp);
        curve.getTangentAt(u, tan);
        const grow = Math.min(1, u / 0.05, (1 - u) / 0.05) * kit.easeOut((live.since - 0.2 - i * 0.08) / 0.5);
        fleet.place(i, tmp.x, 0.008 + 0.004 * live.voice * Math.sin(t * 20 + i), tmp.z, Math.atan2(-tan.z, tan.x), grow);
      }
      fleet.commit();
      boat.group.position.y = 0.006 * Math.sin(t * 1.3);
      boat.group.rotation.z = 0.02 * Math.sin(t * 0.9);
    },
    dispose() {
    },
  };
}
