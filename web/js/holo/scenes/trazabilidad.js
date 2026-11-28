import { station, stepKind, checkGeometry, num, plain, short } from './_props-c.js';

const ROUTE = [[-0.82, -0.62], [-0.15, -0.74], [0.55, -0.6], [0.78, -0.28], [0.35, -0.08], [-0.4, 0.0], [-0.78, 0.28],
  [-0.5, 0.62], [0.2, 0.7], [0.82, 0.55]];

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const traz = data.trazabilidad ?? {};
  const calc = traz.calculos ?? {};
  const pasos = (Array.isArray(traz.pasos) ? traz.pasos : []).filter((p) => p && typeof p === 'object').slice(0, 9);
  const group = new THREE.Group();
  const n = pasos.length;
  const route = new THREE.CatmullRomCurve3(ROUTE.map(([x, z]) => new THREE.Vector3(x, 0.03, z)), false, 'centripetal');

  const at = (i) => (n > 1 ? i / (n - 1) : 0.5);
  const stations = pasos.map((p, i) => {
    const v = route.getPointAt(at(i));
    return { x: v.x, z: v.z, f: at(i), done: p.hecho === true, name: p.nombre != null ? String(p.nombre) : '', detail: p.detalle != null ? short(p.detalle, 34) : null };
  });
  let run = 0;
  while (run < n && stations[run].done) run++;
  const proximoName = plain(calc.proximo);
  const nextIdx = stations.findIndex((s) => !s.done && (!proximoName || plain(s.name) === proximoName));

  const SIZE = 1.3;
  stations.forEach((s) => {
    s.mesh = station(THREE, kit, stepKind(s.name), { dim: !s.done });
    s.mesh.position.set(s.x, 0, s.z);
    group.add(s.mesh);
  });

  const fDone = run > 0 ? stations[run - 1].f : 0;
  const sub = (f0, f1, count = 48) => new THREE.CatmullRomCurve3(Array.from({ length: count + 1 }, (_, k) => route.getPointAt(f0 + ((f1 - f0) * k) / count)));
  let doneTube = null;
  if (n > 1) {
    if (fDone > 0) {
      doneTube = kit.own(new THREE.TubeGeometry(sub(0, fDone), 64, 0.012, 5, false));
      group.add(new THREE.Mesh(doneTube, kit.light(accent, 0.95)));
    }
    if (fDone < 1) group.add(new THREE.Mesh(kit.own(new THREE.TubeGeometry(sub(fDone, 1), 96, 0.007, 4, false)), kit.light(PALETTE.white, 0.3)));
  }

  const doneList = stations.filter((s) => s.done);
  let checks = null;
  if (doneList.length) {
    checks = new THREE.InstancedMesh(checkGeometry(THREE, kit, 0.1), kit.light(PALETTE.green), doneList.length);
    group.add(checks);
  }
  const dummy = new THREE.Object3D();

  let nextRing = null;
  if (nextIdx >= 0) {
    nextRing = new THREE.Mesh(kit.own(new THREE.RingGeometry(0.19, 0.215, 6, 1, Math.PI / 6)), kit.light(PALETTE.amber, 0.9, { side: THREE.DoubleSide }));
    nextRing.rotation.x = -Math.PI / 2;
    nextRing.position.set(stations[nextIdx].x, 0.012, stations[nextIdx].z);
    group.add(nextRing);
  }

  const token = new THREE.Group();
  const coin = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.065, 0.065, 0.02, 6).rotateX(Math.PI / 2)), kit.mat(PALETTE.gold, { glow: 0.55 }));
  const halo = new THREE.Mesh(kit.own(new THREE.SphereGeometry(0.1, 12, 8)), kit.light(PALETTE.gold, 0.25, { additive: true }));
  token.add(coin, halo);
  if (run > 1) group.add(token);
  const doneCurve = run > 1 ? sub(0, fDone) : null;
  const pos = new THREE.Vector3();

  const hechos = num(calc.hechos) ?? (n ? doneList.length : null);
  const total = num(calc.total) > 0 ? num(calc.total) : n || null;
  const early = run <= 1;
  if (hechos != null && total != null) {
    group.add(kit.counter(hechos, { format: (v) => `${kit.formatNumber(Math.round(v))} de ${kit.formatNumber(total)}`, sub: 'pasos verificados', color: PALETTE.green, pct: 5.2, at: early ? [0.55, 0.66, -0.6] : [-0.62, 0.62, -0.62], delay: 0.6 }));
  }
  if (run > 0) {
    const s = stations[run - 1];
    group.add(kit.label(short(s.name, 22), { sub: s.detail, color: accent, at: [s.x, 0.48, s.z], delay: 1.0 }));
  }
  if (nextIdx >= 0) {
    const s = stations[nextIdx];
    const where = early ? { at: [s.x, 0.36, s.z] } : { at: [s.x - 0.24, 0.04, s.z], align: 'right' };
    group.add(kit.label(short(s.name, 22), { sub: s.detail ? `próximo · ${s.detail}` : 'próximo paso', color: PALETTE.amber, ...where, delay: 1.2 }));
  }

  const LAP = 4.2;
  return {
    object3d: group,
    update(t, dt, live) {
      stations.forEach((s, i) => {
        const p = kit.easeOut((live.since - 0.1 - i * 0.09) / 0.45);
        const bob = i === nextIdx ? 0.018 * (0.5 + 0.5 * Math.sin(t * 3)) + 0.02 * live.voice : 0;
        s.mesh.scale.setScalar(Math.max(1e-3, p * SIZE));
        s.mesh.position.y = bob;
      });
      if (checks) {
        doneList.forEach((s, i) => {
          const p = kit.easeOut((live.since - 0.4 - i * 0.18) / 0.35);
          dummy.position.set(s.x, 0.36 + 0.015 * Math.sin(t * 2 + i), s.z);
          dummy.rotation.set(0, 0.5 * Math.sin(t * 0.9 + i), 0);
          dummy.scale.setScalar(Math.max(1e-3, p));
          dummy.updateMatrix();
          checks.setMatrixAt(i, dummy.matrix);
        });
        checks.instanceMatrix.needsUpdate = true;
      }
      if (nextRing) {
        const k = (t % 1.5) / 1.5;
        nextRing.scale.setScalar(1 + 0.25 * k + 0.3 * live.voice);
        nextRing.material.opacity = 0.9 * (1 - k) * kit.easeOut((live.since - 0.8) / 0.4);
      }
      if (doneCurve) {
        const s = Math.max(0, live.since - 0.9);
        const k = (s % LAP) / LAP;
        const travel = kit.ease(Math.min(1, k / 0.7));
        doneCurve.getPointAt(travel, pos);
        token.position.set(pos.x, 0.16 + 0.02 * Math.sin(t * 3), pos.z);
        const fade = k < 0.08 ? k / 0.08 : k > 0.9 ? (1 - k) / 0.1 : 1;
        token.scale.setScalar(live.since > 0.9 ? Math.max(1e-3, fade * (1 + 0.15 * live.voice)) : 1e-3);
        coin.rotation.y = t * 2.2;
      }
    },
    dispose() {},
  };
}
