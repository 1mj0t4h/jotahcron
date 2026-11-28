import { num, money, roundedRect, coinGeometry, instanced } from './_props-b.js';
import { asWritten } from './_props-c.js';

const COST_COLORS = ['#6f9dff', '#a98bff', '#5fc8ff', '#8f7dff', '#7fb4ff', '#c19bff', '#69d9e8', '#9aa8ff', '#b7c4ff'];

export default function create({ THREE, kit, data, accent, quality }) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const lote = data.lote ?? {};
  const calc = data.finanzas?.calculos ?? {};

  const income = num(calc.ingreso_us_ha);
  const costs = Object.entries(calc.costos_us_ha && typeof calc.costos_us_ha === 'object' ? calc.costos_us_ha : {})
    .map(([name, v]) => [name, num(v)])
    .filter(([, v]) => v != null && v > 0);
  const costSum = costs.reduce((s, [, v]) => s + v, 0);
  const costTotal = num(calc.costo_total_us_ha) ?? (costs.length ? costSum : null);
  const margin = num(calc.margen_us_ha) ?? (income != null && costTotal != null ? income - costTotal : null);
  const marginTotal = num(calc.margen_total_us);
  const breakEven = num(calc.rinde_de_indiferencia_t_ha);
  const expected = num(lote.rinde_esperado_t_ha);

  const b = kit.batch();
  kit.island(roundedRect(1.9, 1.3, 0.16, { cz: 0.04 }), { b });
  const plot = [[-0.86, -0.48], [-0.42, -0.48], [-0.42, -0.02], [-0.86, -0.02]];
  kit.patch(plot, { b, color: PALETTE.soil });
  kit.treeLine(b, [-0.86, -0.54], [0.84, -0.54], { count: 12, h: 0.16 });
  group.add(b.mesh());
  const stage = kit.clamp01((num(data.campana?.calculos?.avance_pct) ?? 50) / 100);
  group.add(kit.cropRows(plot, { crop: kit.cropKind(lote.cultivo), stage, angle: 0, inset: 0.02 }).object3d);

  const Z = -0.12;
  const W = 0.24;
  const X_IN = -0.12;
  const X_COST = 0.2;
  const stackTop = (costTotal ?? 0) + Math.max(0, margin ?? 0);
  const top = Math.max(income ?? 0, stackTop, costSum);
  const H = 0.64;
  const yOf = (v) => (top > 0 ? (v / top) * H : 0);
  const segments = [];
  if (income != null && income > 0) segments.push([X_IN, 0, yOf(income), PALETTE.green, 0.15]);
  let y = 0;
  const costList = costs.length ? costs : costTotal != null ? [['costos', costTotal]] : [];
  const scale = costs.length && costTotal != null && costSum > 0 ? costTotal / costSum : 1;
  costList.forEach(([, v], i) => {
    const h = yOf(v * scale);
    segments.push([X_COST, y, y + h, COST_COLORS[i % COST_COLORS.length], 0.35 + i * 0.07]);
    y += h;
  });
  const costEnd = y;
  const columns = instanced(THREE, kit, kit.own(new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0)), segments.length, { color: PALETTE.white });
  segments.forEach(([, , , c], i) => columns.setColorAt(i, new THREE.Color(c)));
  group.add(columns);

  let marginBlock = null;
  let marginFrom = 0;
  let marginTo = 0;
  const loss = margin != null && margin < 0;
  if (margin != null && margin !== 0) {
    marginFrom = loss ? yOf(income ?? 0) : costEnd;
    marginTo = loss ? costEnd : costEnd + yOf(margin);
    const c = loss ? PALETTE.red : accent;
    const material = kit.own(new THREE.MeshLambertMaterial({ color: new THREE.Color(c), emissive: new THREE.Color(c), emissiveIntensity: 0.45, flatShading: true }));
    marginBlock = new THREE.Mesh(kit.own(new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0)), material);
    marginBlock.position.set(X_COST, marginFrom, Z);
    group.add(marginBlock);
  }
  const marginDelay = 0.4 + costList.length * 0.07 + 0.15;

  const COINS = quality === 'low' ? 4 : 7;
  const coins = !loss && marginBlock ? instanced(THREE, kit, coinGeometry(THREE, kit), COINS, { color: PALETTE.gold, glow: 0.35 }) : null;
  if (coins) group.add(coins);

  const RZ = 0.56;
  const RX0 = -0.8;
  const RX1 = 0.8;
  const yields = [breakEven, expected].filter((v) => v != null && v > 0);
  const rMax = yields.length ? Math.max(...yields) * 1.2 : 0;
  const rx = (v) => RX0 + (RX1 - RX0) * (v / rMax);
  const ruler = new THREE.Group();
  let needle = null;
  let needleMat = null;
  if (yields.length) {
    ruler.add(new THREE.Mesh(kit.own(new THREE.BoxGeometry(RX1 - RX0, 0.014, 0.05).translate((RX0 + RX1) / 2, 0.012, RZ)), kit.light(PALETTE.white, 0.35)));
    const ticks = kit.batch();
    for (let v = 0; v <= rMax + 1e-6; v += 1) {
      ticks.add(new THREE.BoxGeometry(0.006, 0.004, v % 5 === 0 ? 0.1 : 0.06), { color: PALETTE.muted, at: [rx(v), 0.022, RZ] });
    }
    ruler.add(new THREE.Mesh(ticks.geometry(), kit.light(PALETTE.white, 0.6)));
    const post = (v, c, h) => {
      const m = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.008, 0.008, h, 6).translate(0, h / 2, 0)), kit.light(c));
      m.position.set(rx(v), 0.02, RZ);
      ruler.add(m);
    };
    if (breakEven != null) post(breakEven, PALETTE.orange, 0.2);
    if (expected != null) post(expected, PALETTE.green, 0.12);
    if (breakEven != null && expected != null) {
      const a = rx(Math.min(breakEven, expected));
      const w = Math.abs(rx(expected) - rx(breakEven));
      ruler.add(new THREE.Mesh(kit.own(new THREE.BoxGeometry(w, 0.02, 0.06).translate(a + w / 2, 0.016, RZ)), kit.light(expected >= breakEven ? PALETTE.green : PALETTE.red, 0.55)));
    }
    needleMat = kit.light(PALETTE.orange);
    needle = new THREE.Mesh(kit.own(new THREE.ConeGeometry(0.03, 0.07, 4).rotateX(Math.PI)), needleMat);
    needle.position.set(RX0, 0.08, RZ);
    ruler.add(needle);
    group.add(ruler);
  }

  const colTop = Math.max(yOf(income ?? 0), marginTo, costEnd);
  if (income != null) {
    group.add(kit.counter(income, { format: (v) => money(kit, data, v, 'ha'), sub: 'ingreso', color: PALETTE.green, align: 'right', at: [X_IN - W / 2 - 0.04, yOf(income) - 0.04, Z], delay: 0.35 }));
  }
  const marginAt = [X_COST + W / 2 + 0.05, Math.max(marginTo, marginFrom, colTop * 0.6) - 0.04, Z];
  if (margin != null) {
    const total = marginTotal != null ? ` · ${money(kit, data, marginTotal)} en total` : '';
    group.add(kit.counter(margin, { format: (v) => money(kit, data, v, 'ha'), sub: `${loss ? 'pérdida' : 'margen'} por ha${total}`, color: loss ? PALETTE.red : accent, align: 'left', at: marginAt, delay: marginDelay, pct: 5 }));
  } else if (marginTotal != null) {
    group.add(kit.counter(marginTotal, { format: (v) => money(kit, data, v), sub: 'margen total', color: accent, align: 'left', at: marginAt, delay: marginDelay, duration: 1.8 }));
  }
  if (breakEven != null) {
    const sub = expected != null ? `indiferencia · esperado ${kit.formatNumber(expected, asWritten(expected))}` : 'rinde de indiferencia';
    group.add(kit.label(kit.formatUnit(breakEven, 't/ha'), { sub, color: PALETTE.orange, at: [rx(breakEven), -0.6, RZ + 0.2], delay: 0.9 }));
  }

  const dummy = new THREE.Object3D();
  const NEEDLE_S = 7;
  return {
    object3d: group,
    update(t, dt, live) {
      segments.forEach(([x, from, to, , delay], i) => {
        const p = kit.easeOut((live.since - delay) / 0.55);
        dummy.position.set(x, from, Z);
        dummy.rotation.set(0, 0, 0);
        dummy.scale.set(W, Math.max(1e-4, (to - from - 0.006) * p), W);
        dummy.updateMatrix();
        columns.setMatrixAt(i, dummy.matrix);
      });
      columns.instanceMatrix.needsUpdate = true;
      if (marginBlock) {
        const p = kit.easeOut((live.since - marginDelay) / 0.6);
        const breathe = 1 + 0.03 * Math.sin(t * 2.4) + 0.05 * live.voice;
        marginBlock.scale.set(W * breathe, Math.max(1e-4, (marginTo - marginFrom) * p), W * breathe);
        marginBlock.material.emissiveIntensity = 0.35 + 0.15 * Math.sin(t * 2.4) + 0.4 * live.voice;
      }
      if (coins) {
        const on = kit.clamp01((live.since - marginDelay - 0.6) / 0.4);
        for (let i = 0; i < COINS; i++) {
          const k = (t * 0.45 + i / COINS) % 1;
          const s = on * Math.sin(Math.PI * k);
          dummy.position.set(X_COST + 0.07 * Math.sin(i * 2.3), marginTo + 0.02 + k * 0.3, Z + 0.06 * Math.cos(i * 1.7));
          dummy.rotation.set(Math.PI / 2 * 0.6, t * 2 + i, 0);
          dummy.scale.setScalar(Math.max(1e-4, s));
          dummy.updateMatrix();
          coins.setMatrixAt(i, dummy.matrix);
        }
        coins.instanceMatrix.needsUpdate = true;
      }
      if (needle) {
        const target = expected ?? breakEven;
        const u = Math.max(0, live.since - 1) % NEEDLE_S;
        const p = kit.ease(u / 3);
        const v = target * p;
        needle.position.x = rx(v);
        needle.position.y = 0.08 + 0.015 * Math.sin(t * 5);
        const fade = u > NEEDLE_S - 0.5 ? (NEEDLE_S - u) / 0.5 : Math.min(1, u / 0.3);
        needle.scale.setScalar(Math.max(1e-4, fade * kit.clamp01((live.since - 0.9) / 0.3)));
        needleMat.color.set(breakEven != null && v < breakEven ? PALETTE.orange : PALETTE.green);
      }
    },
    dispose() {
    },
  };
}
