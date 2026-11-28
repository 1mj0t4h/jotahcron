import { num, text, money, domeGeometry, instanced } from './_props-b.js';
import { short, season } from './_props-c.js';

export default function create({ THREE, kit, data, accent, quality }) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const seguro = data.finanzas?.seguro ?? {};
  const calc = data.finanzas?.calculos?.seguro ?? {};
  const cubre = text(seguro.cubre);
  const primaHa = num(calc.prima_us_ha);
  const primaTotal = num(calc.prima_total_us);
  const suma = num(calc.suma_total_us);

  const island = kit.loteIsland(data, { size: 1.12, centre: [0.02, 0.12], ...season(data) });
  group.add(island.object3d);

  const poly = island.polygon;
  const xs = poly.map((p) => p[0]);
  const zs = poly.map((p) => p[1]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
  const cz = (Math.min(...zs) + Math.max(...zs)) / 2;
  const a = Math.max(0.1, (Math.max(...xs) - Math.min(...xs)) / 2);
  const c = Math.max(0.1, (Math.max(...zs) - Math.min(...zs)) / 2);
  const k = Math.max(1, ...poly.map(([x, z]) => Math.hypot((x - cx) / a, (z - cz) / c)));
  const RX = Math.min(a * k * 1.04, a + 0.07);
  const RZ = Math.min(c * k * 1.04, c + 0.07);
  const RY = 0.36;
  const shield = new THREE.Group();
  shield.position.set(cx, 0.005, cz);
  const geo = domeGeometry(THREE, kit, { w: 28, h: 9 });
  const shellMat = kit.light(accent, 0.16, { side: THREE.DoubleSide });
  const shell = new THREE.Mesh(geo, shellMat);
  const latticeMat = kit.light(accent, 0.55);
  latticeMat.wireframe = true;
  const lattice = new THREE.Mesh(kit.own(new THREE.SphereGeometry(1.004, 14, 5, 0, Math.PI * 2, 0, Math.PI / 2)), latticeMat);
  const rim = new THREE.Mesh(kit.own(new THREE.TorusGeometry(1, 0.012, 4, 48).rotateX(Math.PI / 2)), kit.light(accent, 0.9));
  shell.renderOrder = 2;
  lattice.renderOrder = 3;
  shield.add(shell, lattice, rim);
  shield.scale.set(RX, 1e-3, RZ);
  rim.scale.set(1, 1, 1);
  group.add(shield);
  const domeY = (x, z) => {
    const q = Math.hypot((x - cx) / RX, (z - cz) / RZ);
    return q >= 1 ? 0 : RY * Math.sqrt(1 - q * q);
  };

  const CLOUD_Y = 0.86;
  const cloud = kit.cloud({ w: 0.72, rain: false, color: PALETTE.metal });
  cloud.position.set(cx, CLOUD_Y, cz - 0.05);
  group.add(cloud);
  const N = { low: 22, medium: 38, high: 56 }[quality] ?? 38;
  const stones = instanced(THREE, kit, kit.own(new THREE.IcosahedronGeometry(0.016, 0)), N, { color: PALETTE.white, glow: 0.35 });
  const ripples = instanced(THREE, kit, kit.own(new THREE.RingGeometry(0.02, 0.032, 16)), N, { light: true, color: PALETTE.white, opacity: 0.85 });
  ripples.material.side = THREE.DoubleSide;
  group.add(stones, ripples);
  const seeds = Array.from({ length: N }, (_, i) => {
    const ang = i * 2.39996;
    const r = 0.85 * Math.sqrt(((i * 0.618034) % 1) * 0.9 + 0.05);
    const x = cx + Math.cos(ang) * r * Math.min(RX, 0.42);
    const z = cz + Math.sin(ang) * r * Math.min(RZ, 0.36);
    const y = domeY(x, z);
    const n = new THREE.Vector3((x - cx) / (RX * RX), y / (RY * RY), (z - cz) / (RZ * RZ)).normalize();
    return { x, z, y, n, phase: (i * 0.377) % 1, period: 1.25 + ((i * 0.53) % 1) * 0.5 };
  });
  const HIT = 0.6;

  if (cubre) {
    const one = `cubre ${cubre}`.length <= 16;
    group.add(kit.label(one ? `cubre ${cubre}` : 'cubre', { sub: one ? null : short(cubre, 34), color: accent, pct: 5, align: 'right', at: [cx - 0.38, CLOUD_Y + 0.02, cz - 0.15], delay: 0.6 }));
  }
  if (primaHa != null || primaTotal != null) {
    const sub = primaHa != null && primaTotal != null ? `prima · ${money(kit, data, primaTotal)} en total` : 'prima';
    group.add(kit.counter(primaHa ?? primaTotal, { format: (v) => (primaHa != null ? money(kit, data, v, 'ha') : money(kit, data, v)), sub, color: PALETTE.white, align: 'left', at: [cx + Math.max(RX * 0.55, 0.34), RY + 0.12, cz + 0.05], delay: 1.0 }));
  }
  if (suma != null) {
    group.add(kit.counter(suma, { format: (v) => money(kit, data, v), sub: 'suma asegurada', color: accent, pct: 5, at: [cx, -0.6, 0.86], delay: 1.2, duration: 1.8 }));
  }

  const dummy = new THREE.Object3D();
  const up = new THREE.Vector3(0, 0, 1);
  const q = new THREE.Quaternion();
  return {
    object3d: group,
    update(t, dt, live) {
      const rise = kit.easeOut((live.since - 0.5) / 0.8);
      shield.scale.y = Math.max(1e-3, rise * RY);
      shellMat.opacity = (0.13 + 0.04 * Math.sin(t * 2.2) + 0.12 * live.voice) * rise;
      latticeMat.opacity = (0.4 + 0.15 * Math.sin(t * 2.2 + 1) + 0.3 * live.voice) * rise;
      lattice.rotation.y = t * 0.05;
      cloud.position.x = cx + 0.04 * Math.sin(t * 0.35);
      const on = kit.clamp01((live.since - 1.1) / 0.5);
      seeds.forEach((s, i) => {
        const u = ((t / s.period) + s.phase) % 1;
        if (u < HIT) {
          const f = u / HIT;
          dummy.position.set(s.x, CLOUD_Y - 0.06 + (s.y - CLOUD_Y + 0.06) * f * f, s.z);
          dummy.scale.setScalar(Math.max(1e-4, on * Math.min(1, f * 6)));
        } else {
          const b = (u - HIT) / (1 - HIT);
          const v = 0.32 * b;
          dummy.position.set(s.x + s.n.x * v, s.y + s.n.y * v * 0.6 + 0.2 * b - 0.55 * b * b, s.z + s.n.z * v);
          dummy.scale.setScalar(Math.max(1e-4, on * (1 - b)));
        }
        dummy.rotation.set(t * 3 + i, t * 2, 0);
        dummy.updateMatrix();
        stones.setMatrixAt(i, dummy.matrix);
        const r = u < HIT ? 0 : (u - HIT) / (1 - HIT);
        q.setFromUnitVectors(up, s.n);
        dummy.position.set(s.x + s.n.x * 0.004, s.y + s.n.y * 0.004, s.z + s.n.z * 0.004);
        dummy.quaternion.copy(q);
        dummy.scale.setScalar(Math.max(1e-4, on * rise * Math.sin(Math.PI * Math.min(1, r * 1.6)) * (0.6 + 1.4 * r)));
        dummy.updateMatrix();
        ripples.setMatrixAt(i, dummy.matrix);
        dummy.quaternion.identity();
      });
      stones.instanceMatrix.needsUpdate = true;
      ripples.instanceMatrix.needsUpdate = true;
    },
    dispose() {
    },
  };
}
