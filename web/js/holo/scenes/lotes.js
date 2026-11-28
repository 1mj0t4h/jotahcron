import { asWritten, short, season, innerPoint } from './_props-c.js';

const SLOTS = {
  1: [[0, 0]],
  2: [[-0.42, 0.05], [0.42, -0.05]],
  3: [[-0.74, 0.16], [0, -0.16], [0.74, 0.16]],
  4: [[-0.66, -0.22], [0.66, -0.22], [-0.33, 0.38], [0.33, 0.38]],
};

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const lots = (Array.isArray(data.lotes) && data.lotes.length ? data.lotes : [{ nombre: data.lote?.nombre, data }])
    .filter((l) => l && l.data && l.data.lote)
    .slice(0, 4);
  const slots = SLOTS[lots.length] ?? SLOTS[4];
  const size = lots.length <= 1 ? 1.2 : lots.length === 2 ? 0.66 : 0.42;
  const focus = data.foco ?? null;
  const pulses = [];

  lots.forEach((lot, i) => {
    const centre = slots[i];
    const lote = lot.data.lote;
    const island = kit.loteIsland(lot.data, { ...season(lot.data), size, centre, yard: false, trees: lots.length <= 2 });
    group.add(island.object3d);
    const chosen = focus != null && lot.nombre === focus;
    const color = chosen ? accent : PALETTE.white;
    const outline = island.polygon.map(([x, z]) => [x, 0.035, z]);
    group.add(kit.path(outline, { color, radius: chosen ? 0.009 : 0.006, closed: true, sharp: true, marker: chosen, period: 6, delay: 0.15 + i * 0.15 }).object3d);
    const [cx, cz] = innerPoint(kit, island.polygon);
    const ha = Number(lote.hectareas);
    const sub = [Number.isFinite(ha) ? kit.formatUnit(ha, 'ha', asWritten(ha)) : null, lote.cultivo ? String(lote.cultivo) : null]
      .filter(Boolean).join(' · ');
    group.add(kit.label(short(lot.nombre ?? lote.nombre ?? `Lote ${i + 1}`, 18), {
      sub: sub || null, color, pct: lots.length > 2 ? 3.6 : 4.2, at: [cx, 0.42, cz - 0.05], delay: 0.35 + i * 0.2,
    }));
    if (chosen) {
      const ring = new THREE.Mesh(kit.own(new THREE.RingGeometry(0.05, 0.064, 40)), kit.light(accent, 0.8, { side: THREE.DoubleSide }));
      ring.rotation.x = -Math.PI / 2;
      ring.position.set(cx, 0.04, cz);
      group.add(ring);
      pulses.push(ring);
    }
  });

  group.add(kit.label(lots.length > 1 ? `Tus ${lots.length} lotes` : 'Tu lote', {
    sub: focus ? `elegido: ${short(focus, 20)}` : '¿Cuál?', color: accent, at: [0, 0.78, -0.7], delay: 0.2,
  }));

  return {
    object3d: group,
    update(t, dt, live) {
      const k = (t % 1.6) / 1.6;
      for (const ring of pulses) {
        ring.scale.setScalar(1 + k * 2 + live.voice);
        ring.material.opacity = (1 - k) * 0.8;
      }
    },
    dispose() {},
  };
}
