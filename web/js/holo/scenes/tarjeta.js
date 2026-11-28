export default function create({ THREE, kit, data, spec, accent }) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const lote = data.lote ?? {};
  const island = kit.loteIsland(data, { size: 1.0, centre: [0.15, 0.05], yard: true, trees: true });
  group.add(island.object3d);
  group.add(kit.label(spec?.title || 'Agrotech', { color: accent, pct: 5, at: [0, 0.82, -0.3], delay: 0.2 }));
  if (Number.isFinite(Number(lote.hectareas))) {
    group.add(kit.counter(lote.hectareas, { unit: 'ha', decimals: 1, sub: lote.nombre || null, color: accent, at: [0.2, -0.38, 0.78], delay: 0.4 }));
  }
  const tons = Number(lote.calculos?.toneladas);
  if (Number.isFinite(tons)) {
    group.add(kit.counter(tons, { unit: 't', decimals: 0, sub: lote.cultivo || null, color: PALETTE.gold, at: [0.6, 0.42, 0.45], delay: 0.5 }));
  }
  const gem = new THREE.Mesh(kit.own(new THREE.OctahedronGeometry(0.07, 0)), kit.mat(accent, { glow: 0.35 }));
  gem.position.set(0, 0.62, -0.3);
  group.add(gem);
  return {
    object3d: group,
    update(t) {
      gem.rotation.y = t * 0.9;
      gem.position.y = 0.62 + 0.02 * Math.sin(t * 2);
    },
    dispose() {},
  };
}
