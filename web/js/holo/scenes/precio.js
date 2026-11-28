import { num, text, money, roundedRect, siloBag } from './_props-b.js';
import { asWritten } from './_props-c.js';

function series(raw) {
  if (!Array.isArray(raw)) return [];
  return raw.map((p) => {
    if (Array.isArray(p)) return [text(p[0]), num(p[1])];
    if (p && typeof p === 'object') return [text(p.mes), num(p.us_t ?? p.precio_us_t ?? p.precio)];
    return [null, num(p)];
  }).filter(([, v]) => v != null && v > 0);
}

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const fin = data.finanzas ?? {};
  const vog = fin.calculos?.vender_o_guardar ?? {};
  const futuros = Array.isArray(fin.futuros) ? fin.futuros.filter((f) => f && typeof f === 'object') : [];

  const past = series(fin.serie_precio_us_t);
  const today = num(fin.precio_us_t) ?? past.at(-1)?.[1] ?? null;
  const harvest = num(vog.precio_us_t) ?? num(futuros[0]?.us_t);
  const harvestWhen = text(vog.vender_en) ?? text(futuros[0]?.mes);
  const later = num(vog.precio_despues_us_t) ?? num(futuros[1]?.us_t);
  const laterWhen = text(vog.guardar_hasta) ?? text(futuros[1]?.mes);
  const keepCost = num(vog.costo_de_guardar_us_t);
  const diff = num(vog.diferencia_us_t) ?? (harvest != null && later != null && keepCost != null ? later - keepCost - harvest : null);
  const keep = typeof vog.conviene_guardar === 'boolean' ? vog.conviene_guardar : diff != null ? diff > 0 : null;

  const Z = -0.16;
  const X0 = -0.88;
  const XH = -0.22;
  const XA = 0.26;
  const XJ = 0.74;
  const values = [...past.map(([, v]) => v), today, harvest, later, later != null && keepCost != null ? later - keepCost : null].filter((v) => v != null);
  const lo0 = values.length ? Math.min(...values) : 0;
  const hi0 = values.length ? Math.max(...values) : 1;
  const span = Math.max(hi0 - lo0, Math.abs(hi0) * 0.02, 1);
  const lo = lo0 - span * 0.35;
  const hi = hi0 + span * 0.05;
  const Y0 = 0.14;
  const Y1 = 0.8;
  const yOf = (v) => Y0 + ((v - lo) / (hi - lo)) * (Y1 - Y0);

  const b = kit.batch();
  kit.island(roundedRect(1.9, 1.0, 0.16, { cz: 0.06 }), { b });
  kit.patch([[-0.9, 0.36], [0.9, 0.36], [0.9, 0.46], [-0.9, 0.46]], { b, color: PALETTE.road });
  kit.treeLine(b, [-0.86, -0.38], [0.86, -0.38], { count: 11, h: 0.15 });
  if (later != null) siloBag(THREE, kit, b, XJ, Z + 0.3, { len: 0.4, r: 0.06 });
  group.add(b.mesh());
  let truck = null;
  if (harvest != null) {
    truck = kit.truck({ len: 0.36 });
    truck.position.set(XA - 0.02, 0, Z + 0.3);
    group.add(truck);
  }

  let hoyPoint = null;
  const strokes = [];
  let strokeMesh = null;
  if (past.length) {
    const n = past.length;
    const pts = past.map(([, v], i) => [n > 1 ? X0 + ((XH - X0) * i) / (n - 1) : XH, yOf(v), Z]);
    if (today != null && Math.abs(past.at(-1)[1] - today) > 1e-6) pts[pts.length - 1] = [XH, yOf(today), Z];
    if (n > 1) {
      const chart = kit.line(pts, { color: accent, radius: 0.012, delay: 0.15, duration: 1 });
      group.add(chart.object3d);
      const N = Math.round((pts.at(-1)[0] - pts[0][0]) / 0.03);
      const tmp = new THREE.Vector3();
      for (let i = 0; i <= N; i++) {
        chart.curve.getPoint(i / N, tmp);
        strokes.push([tmp.x, tmp.y - 0.02, i / N]);
      }
      strokeMesh = new THREE.InstancedMesh(kit.own(new THREE.BoxGeometry(0.005, 1, 0.005).translate(0, 0.5, 0)), kit.light(accent, 0.7), strokes.length);
      strokeMesh.frustumCulled = false;
      group.add(strokeMesh);
    }
    const dots = kit.batch();
    pts.forEach((p) => dots.add(new THREE.OctahedronGeometry(0.018, 0), { color: PALETTE.white, at: p }));
    group.add(new THREE.Mesh(dots.geometry(), kit.light(PALETTE.white, 0.9)));
    hoyPoint = pts.at(-1);
  } else if (today != null) {
    hoyPoint = [XH, yOf(today), Z];
  }

  let pin = null;
  let pulse = null;
  if (hoyPoint) {
    const h = hoyPoint[1];
    pin = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.006, 0.006, 1, 5).translate(0, 0.5, 0)), kit.light(accent, 0.9));
    pin.position.set(hoyPoint[0], 0.01, Z);
    pin.userData.h = h - 0.01;
    const knob = new THREE.Mesh(kit.own(new THREE.IcosahedronGeometry(0.03, 1)), kit.mat(accent, { glow: 0.6 }));
    knob.position.set(...hoyPoint);
    pulse = new THREE.Mesh(kit.own(new THREE.RingGeometry(0.045, 0.06, 32)), kit.light(accent, 0.8, { side: THREE.DoubleSide }));
    pulse.rotation.x = -Math.PI / 2;
    pulse.position.set(hoyPoint[0], 0.02, Z);
    group.add(pin, knob, pulse);
  }

  const branches = [];
  const drop = (x, y, c) => {
    const m = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.005, 0.005, Math.max(0.01, y - 0.01), 5).translate(0, (y - 0.01) / 2, 0)), kit.light(c, 0.5));
    m.position.set(x, 0.01, Z);
    group.add(m);
    const node = new THREE.Mesh(kit.own(new THREE.OctahedronGeometry(0.03, 0)), kit.light(c));
    node.position.set(x, y, Z);
    group.add(node);
    branches.push(node);
  };
  const from = hoyPoint ?? [XH, yOf(today ?? lo0), Z];
  if (harvest != null) {
    const to = [XA, yOf(harvest), Z];
    const mid = [(from[0] + to[0]) / 2, Math.max(from[1], to[1]) + 0.04, Z];
    group.add(kit.path([from, mid, to], { color: PALETTE.white, radius: 0.008, period: 3.2, delay: 1.0, markerColor: PALETTE.white }).object3d);
    drop(XA, to[1], PALETTE.white);
  }
  if (later != null) {
    const to = [XJ, yOf(later), Z];
    const mid = [(from[0] + to[0]) / 2, Math.max(from[1], to[1]) + 0.1, Z];
    group.add(kit.path([from, mid, to], { color: PALETTE.green, radius: 0.008, period: 3.8, delay: 1.15, markerColor: PALETTE.green }).object3d);
    drop(XJ, to[1], PALETTE.green);
  }

  const pieces = [];
  if (later != null && keepCost != null && keepCost > 0) {
    const yTop = yOf(later);
    const yNet = yOf(later - keepCost);
    const cost = new THREE.Mesh(kit.own(new THREE.BoxGeometry(0.07, 1, 0.07).translate(0, -0.5, 0)), kit.light(PALETTE.red, 0.75));
    cost.position.set(XJ, yTop, Z);
    cost.userData.h = yTop - yNet;
    pieces.push(cost);
    group.add(cost);
    if (harvest != null) {
      const yA = yOf(harvest);
      const gain = new THREE.Mesh(kit.own(new THREE.BoxGeometry(0.07, 1, 0.07).translate(0, 0.5, 0)), kit.light(keep === false || yNet < yA ? PALETTE.red : accent, 0.9));
      gain.position.set(XJ, Math.min(yA, yNet), Z);
      gain.userData.h = Math.abs(yNet - yA);
      gain.userData.glow = true;
      pieces.push(gain);
      group.add(gain);
      group.add(new THREE.Mesh(kit.own(new THREE.BoxGeometry(XJ - XA + 0.08, 0.005, 0.005).translate((XA + XJ + 0.08) / 2, yA, Z)), kit.light(PALETTE.white, 0.4)));
    }
  }

  if (today != null) {
    group.add(kit.counter(today, { format: (v) => money(kit, data, v, 't', asWritten(today)), sub: 'hoy', color: accent, at: [from[0] - 0.12, from[1] + 0.08, Z], delay: 0.6, duration: 1 }));
  }
  if (harvest != null) {
    group.add(kit.label(money(kit, data, harvest, 't', asWritten(harvest)), { sub: harvestWhen ? `vender en ${harvestWhen}` : 'a cosecha', color: PALETTE.white, at: [XA, yOf(harvest) - 0.24, Z], delay: 1.3 }));
  }
  if (later != null) {
    group.add(kit.label(money(kit, data, later, 't', asWritten(later)), { sub: laterWhen ? `guardar hasta ${laterWhen}` : 'guardando', color: PALETTE.green, at: [XJ + 0.04, yOf(later) + 0.07, Z], delay: 1.5 }));
  }
  if (diff != null || keep != null) {
    const answer = keep === true ? 'conviene guardar' : keep === false ? 'conviene vender' : null;
    const sub = [answer, keepCost != null ? `guardar cuesta ${kit.formatNumber(keepCost)}` : null].filter(Boolean).join(' · ');
    const main = diff != null ? kit.formatDelta(diff, `${text(data.simbolo_moneda) ?? 'US$'}/t`) : answer;
    group.add(kit.label(main, { sub: diff != null ? sub || null : null, color: keep === false ? PALETTE.orange : accent, pct: 5, at: [0.15, -0.6, 0.74], delay: 1.9 }));
  }

  const dummy = new THREE.Object3D();
  return {
    object3d: group,
    update(t, dt, live) {
      if (strokeMesh) {
        const draw = kit.easeOut((live.since - 0.15) / 1);
        strokes.forEach(([x, h, f], i) => {
          const p = kit.clamp01((draw - f) * 8 + 1);
          dummy.position.set(x, 0.01, Z);
          dummy.scale.set(1, Math.max(1e-4, (h - 0.01) * p * (1 + 0.04 * Math.sin(t * 2 - f * 9))), 1);
          dummy.updateMatrix();
          strokeMesh.setMatrixAt(i, dummy.matrix);
        });
        strokeMesh.instanceMatrix.needsUpdate = true;
      }
      if (pin) {
        pin.scale.y = Math.max(1e-3, kit.easeOut((live.since - 0.9) / 0.5) * pin.userData.h);
        const k = (t % 1.6) / 1.6;
        pulse.scale.setScalar(1 + k * 1.2 + live.voice);
        pulse.material.opacity = (1 - k) * 0.8 * kit.clamp01((live.since - 0.9) / 0.3);
      }
      branches.forEach((node, i) => {
        const p = kit.easeOut((live.since - 1.6 - i * 0.15) / 0.4);
        node.scale.setScalar(Math.max(1e-4, p * (1 + 0.15 * Math.sin(t * 3 + i))));
        node.rotation.y = t * 1.2;
      });
      pieces.forEach((m, i) => {
        const p = kit.easeOut((live.since - 1.8 - i * 0.25) / 0.6);
        m.scale.y = Math.max(1e-4, m.userData.h * p);
        if (m.userData.glow) {
          const s = 1 + 0.25 * (0.5 + 0.5 * Math.sin(t * 3)) + 0.4 * live.voice;
          m.scale.x = s;
          m.scale.z = s;
        }
      });
      if (truck) {
        truck.position.y = 0.004 * Math.abs(Math.sin(t * 9));
        truck.rotation.z = 0.02 * Math.sin(t * 2.2);
      }
    },
    dispose() {
    },
  };
}
