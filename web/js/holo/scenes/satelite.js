import { globe, latLon, pin, satellite, num, shortPlace } from './_props-c.js';

const DEG = Math.PI / 180;

export default function create({ THREE, kit, data, accent, quality }) {
  const { PALETTE } = kit;
  const lote = data.lote ?? {};
  const mon = data.monitoreo ?? {};
  const calc = mon.calculos ?? {};
  const group = new THREE.Group();

  const R = 0.54;
  const centre = [-0.2, 0.36, 0];
  const lat = num(lote.latitud);
  const lon = num(lote.longitud);
  const hasPlace = lat != null && lon != null && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
  const faceLat = hasPlace ? lat : -20;
  const faceLon = hasPlace ? lon : -60;
  const tilt = new THREE.Group();
  tilt.position.set(...centre);
  tilt.rotation.x = -Math.max(-50, Math.min(50, 10 - faceLat)) * DEG;
  const spin = new THREE.Group();
  tilt.add(spin);
  const world = globe(THREE, kit, { radius: R, quality });
  spin.add(world.object3d);
  group.add(tilt);

  const halo = new THREE.Mesh(kit.own(new THREE.RingGeometry(R * 1.04, R * 1.075, 72)), kit.light(accent, 0.45, { side: THREE.DoubleSide }));
  halo.position.set(...centre);
  halo.rotation.x = -31 * DEG;
  group.add(halo);

  const p = latLon(THREE, faceLat, faceLon);
  let lotPin = null;
  if (hasPlace) {
    const holder = new THREE.Group();
    holder.position.copy(p).multiplyScalar(R);
    holder.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), p);
    lotPin = pin(THREE, kit, { color: accent, height: 0.12, pulse: 0.07, period: 1.4, head: 0.042 });
    holder.add(lotPin.object3d);
    spin.add(holder);
  }

  const up = new THREE.Vector3(0, 1, 0);
  const north = up.clone().addScaledVector(p, -p.y).normalize();
  const east = new THREE.Vector3().crossVectors(up, p).normalize();
  const q = north.clone().multiplyScalar(Math.cos(25 * DEG)).addScaledVector(east, Math.sin(25 * DEG)).normalize();
  const normal = new THREE.Vector3().crossVectors(p, q).normalize();
  const Ro = R * 1.36;
  const orbit = new THREE.Mesh(kit.own(new THREE.TorusGeometry(Ro, 0.0035, 4, 120)), kit.light(PALETTE.white, 0.42));
  orbit.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), normal);
  spin.add(orbit);
  const sat = satellite(THREE, kit, { size: 0.19 });
  const beam = new THREE.Mesh(kit.own(new THREE.ConeGeometry(0.1, 1, 24, 1, true).translate(0, -0.5, 0)), kit.light(accent, 0.3, { side: THREE.DoubleSide, additive: true }));
  beam.scale.y = Ro - R;
  spin.add(sat, beam);
  const satPos = new THREE.Vector3();
  const satDir = new THREE.Vector3();
  const PERIOD = 9;

  if (hasPlace && lotPin) {
    const coords = `${kit.formatNumber(Math.abs(lat), 2)}° ${lat < 0 ? 'S' : 'N'} · ${kit.formatNumber(Math.abs(lon), 2)}° ${lon < 0 ? 'O' : 'E'}`;
    group.add(kit.label(lote.lugar ? shortPlace(lote.lugar, 28) : coords, { sub: lote.lugar ? coords : null, color: accent, at: [-0.55, 1.0, -0.2], delay: 0.6 }));
  }
  const ndvi = num(calc.ndvi_actual);
  if (ndvi != null) {
    const change = num(calc.cambio_ndvi);
    const days = num(calc.dias_entre_imagenes);
    const sub = change != null ? `${kit.formatDelta(change, '', 2)}${days != null ? ` en ${kit.formatNumber(days)} días` : ''}` : null;
    group.add(kit.counter(ndvi, { format: (v) => `NDVI ${kit.formatNumber(v, 2)}`, sub, color: PALETTE.high, pct: 5.4, at: [0.42, 0.5, 0.2], align: 'left', delay: 1.0, duration: 1.6 }));
  }
  const fuente = mon.fuente ? String(mon.fuente) : '';
  const fecha = mon.fecha ? kit.formatDate(mon.fecha) : '';
  if (fuente || fecha) {
    const cut = fuente.indexOf(',');
    const main = fuente ? (cut > 0 ? fuente.slice(0, cut) : fuente) : fecha;
    const rest = [cut > 0 ? fuente.slice(cut + 1).trim() : '', fuente ? fecha : ''].filter(Boolean).join(' · ');
    group.add(kit.label(main, { sub: rest || null, color: PALETTE.muted, pct: 4, at: [0.42, 0.2, 0.2], align: 'left', delay: 1.3 }));
  }
  return {
    object3d: group,
    update(t, dt, live) {
      const into = kit.easeOut(live.since / 1.6);
      spin.rotation.y = -faceLon * DEG - (1 - into) * 1.4 + 0.28 * Math.sin((2 * Math.PI * live.since) / 16) * into;
      if (lotPin) lotPin.update(t, live.voice, kit.easeOut((live.since - 0.7) / 0.6));
      const phi = (2 * Math.PI * (live.since - 2.6)) / PERIOD;
      satPos.copy(p).multiplyScalar(Math.cos(phi) * Ro).addScaledVector(q, Math.sin(phi) * Ro);
      sat.position.copy(satPos);
      satDir.copy(satPos).normalize();
      sat.quaternion.setFromUnitVectors(up, satDir);
      sat.rotateY(Math.PI / 2);
      sat.visible = live.since > 0.5;
      sat.scale.setScalar(kit.easeOut((live.since - 0.5) / 0.5) + 1e-3);
      beam.position.copy(satPos);
      beam.quaternion.setFromUnitVectors(up, satDir);
      const over = Math.cos(phi);
      const on = kit.clamp01((over - 0.82) / 0.12);
      beam.material.opacity = 0.45 * on * (0.85 + 0.15 * Math.sin(t * 20));
      beam.visible = on > 0.01 && live.since > 0.5;
      halo.material.opacity = 0.45 * kit.easeOut((live.since - 0.2) / 0.6);
    },
    dispose() {},
  };
}
