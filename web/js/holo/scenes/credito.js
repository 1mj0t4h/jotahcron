import { num, money, roundedRect, bank, billGeometry, coinGeometry, instanced } from './_props-b.js';

export default function create({ THREE, kit, data, accent, quality }) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const lote = data.lote ?? {};
  const credito = data.finanzas?.credito ?? {};
  const calc = data.finanzas?.calculos ?? {};
  const cc = calc.credito ?? {};
  const amount = num(credito.monto_us);
  const days = num(credito.dias);
  const interest = num(cc.intereses_us);
  const repay = num(cc.devolucion_us) ?? (amount != null && interest != null ? amount + interest : null);
  const share = num(cc.pct_del_ingreso);
  const sold = num(calc.vendido_t);
  const left = num(calc.por_vender_t);

  const b = kit.batch();
  kit.island(roundedRect(1.9, 1.1, 0.16, { cz: 0.03 }), { b });
  const BANK = [-0.66, -0.2];
  bank(THREE, kit, b, BANK[0], BANK[1], { s: 1.3 });
  const plot = [[0.22, -0.46], [0.86, -0.46], [0.86, 0.06], [0.22, 0.06]];
  kit.patch(plot, { b, color: PALETTE.soil });
  kit.silo(b, 0.1, -0.36, { r: 0.05, h: 0.22 });
  kit.tree(b, -0.88, 0.3, { h: 0.16 });
  kit.tree(b, -0.3, -0.42, { h: 0.18 });
  group.add(b.mesh());
  const stage = kit.clamp01((num(data.campana?.calculos?.avance_pct) ?? 50) / 100);
  group.add(kit.cropRows(plot, { crop: kit.cropKind(lote.cultivo), stage, inset: 0.02 }).object3d);
  const LOT = [0.54, -0.2];

  const TL = { x: -0.66, z: 0.24, len: 1.3 };
  let runner = null;
  if (days != null && days > 0) {
    const nodes = Math.max(2, Math.min(9, Math.round(days / 30) + 1));
    group.add(kit.timeline(nodes, { at: [TL.x, 0.03, TL.z], length: TL.len, done: 1, color: accent, delay: 0.4 }).object3d);
    runner = new THREE.Mesh(kit.own(new THREE.OctahedronGeometry(0.045, 0)), kit.mat(accent, { glow: 0.6 }));
    group.add(runner);
  }

  const out = amount != null ? kit.arc([BANK[0] + 0.16, 0.2, BANK[1] + 0.04], [LOT[0], 0.12, LOT[1]], { height: 0.36, color: PALETTE.green, radius: 0.008, marker: false, delay: 0.5 }) : null;
  const back = repay != null ? kit.arc([LOT[0] + 0.06, 0.12, LOT[1] - 0.08], [BANK[0] - 0.02, 0.36, BANK[1] - 0.08], { height: 0.6, color: accent, radius: 0.008, marker: false, delay: 0.7 }) : null;
  if (out) group.add(out.object3d);
  if (back) group.add(back.object3d);
  const NB = quality === 'low' ? 4 : 6;
  const bills = out ? instanced(THREE, kit, billGeometry(THREE, kit), NB, { color: PALETTE.green, glow: 0.3 }) : null;
  const coins = back ? instanced(THREE, kit, coinGeometry(THREE, kit, { r: 0.03 }), NB, { color: PALETTE.gold, glow: 0.35 }) : null;
  if (bills) group.add(bills);
  if (coins) group.add(coins);

  const BAR = { x: -0.62, z: 0.46, len: 1.24, h: 0.06, d: 0.09 };
  let soldBar = null;
  let leftBar = null;
  if (sold != null && left != null && sold + left > 0) {
    const f = sold / (sold + left);
    soldBar = new THREE.Mesh(kit.own(new THREE.BoxGeometry(1, BAR.h, BAR.d).translate(0.5, BAR.h / 2, 0)), kit.mat(PALETTE.gold, { glow: 0.3 }));
    soldBar.position.set(BAR.x, 0.005, BAR.z);
    soldBar.userData.len = BAR.len * f;
    leftBar = new THREE.Mesh(kit.own(new THREE.BoxGeometry(1, BAR.h, BAR.d).translate(0.5, BAR.h / 2, 0)), kit.light(PALETTE.grain, 0.38));
    leftBar.position.set(BAR.x + BAR.len * f + 0.008, 0.005, BAR.z);
    leftBar.userData.len = Math.max(1e-3, BAR.len * (1 - f) - 0.008);
    group.add(soldBar, leftBar);
  }

  if (amount != null) {
    group.add(kit.counter(amount, { format: (v) => money(kit, data, v), sub: days != null ? `hoy · a ${kit.formatNumber(days)} ${days === 1 ? 'día' : 'días'}` : 'crédito hoy', color: PALETTE.green, at: [BANK[0] - 0.06, 0.56, BANK[1] + 0.06], delay: 0.4 }));
  }
  if (repay != null) {
    const sub = interest != null ? `devuelves · ${kit.formatNumber(interest)} de interés` : 'devuelves';
    group.add(kit.counter(repay, { format: (v) => money(kit, data, v), sub, color: accent, at: [(LOT[0] + BANK[0]) / 2 - 0.02, 0.74, BANK[1] - 0.08], delay: 0.9 }));
  }
  if (share != null) {
    group.add(kit.label(kit.formatUnit(share, '%'), { sub: 'del ingreso', color: accent, at: [LOT[0] + 0.12, 0.3, LOT[1] + 0.02], delay: 1.2 }));
  }
  if (soldBar) {
    group.add(kit.counter(left, { unit: 't', decimals: 0, sub: `por vender · ${kit.formatUnit(sold, 't', 0)} vendidas`, color: PALETTE.grain, pct: 5, at: [0.05, -0.6, 0.78], delay: 1.0 }));
  }

  const P = 9;
  const START = 1.1;
  const dummy = new THREE.Object3D();
  const v = new THREE.Vector3();
  const fly = (mesh, curve, from, to, u, spin) => {
    for (let i = 0; i < NB; i++) {
      const k = (u - from - i * 0.18) / (to - from - (NB - 1) * 0.18);
      const s = k > 0 && k < 1 ? Math.sin(Math.PI * Math.min(1, k * 1.2)) ** 0.3 : 0;
      curve.getPointAt(kit.clamp01(k), v);
      dummy.position.copy(v);
      dummy.rotation.set(spin ? Math.PI / 2 : 0.3 * Math.sin(k * 9 + i), spin ? k * 12 : k * 6 + i, 0);
      dummy.scale.setScalar(Math.max(1e-4, s));
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    }
    mesh.instanceMatrix.needsUpdate = true;
  };
  return {
    object3d: group,
    update(t, dt, live) {
      const u = Math.max(0, live.since - START) % P;
      const running = live.since > START;
      if (bills) fly(bills, out.curve, 0, 2.2, running ? u : -1, false);
      if (coins) fly(coins, back.curve, 6.2, 8.6, running ? u : -1, true);
      if (runner) {
        const p = kit.ease((u - 2.0) / 4.2);
        const show = running ? Math.min(1, u / 0.3, (P - u) / 0.4) : 0;
        runner.position.set(TL.x + TL.len * p, 0.1 + 0.015 * Math.sin(t * 5), TL.z);
        runner.rotation.y = t * 2;
        runner.scale.setScalar(Math.max(1e-4, show * (1 + 0.3 * live.voice)));
      }
      if (soldBar) {
        const g = kit.easeOut((live.since - 0.7) / 0.7);
        soldBar.scale.x = Math.max(1e-4, soldBar.userData.len * g);
        leftBar.scale.x = Math.max(1e-4, leftBar.userData.len * kit.easeOut((live.since - 1.0) / 0.7));
        leftBar.material.opacity = 0.3 + 0.12 * Math.sin(t * 2.5);
      }
    },
    dispose() {
    },
  };
}
