import { asWritten, short, shortPlace, season, innerPoint } from './_props-c.js';

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const lote = data.lote ?? {};
  const campana = data.campana?.calculos ?? {};
  const group = new THREE.Group();

  const island = kit.loteIsland(data, season(data));
  group.add(island.object3d);

  const outline = island.polygon.map(([x, z]) => [x, 0.035, z]);
  const trace = kit.path(outline, { color: accent, radius: 0.009, closed: true, sharp: true, period: 7, delay: 0.1 });
  group.add(trace.object3d);

  const [cx, cz] = innerPoint(kit, island.polygon);
  const pinTop = 0.5;
  const pin = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.006, 0.006, 1, 5).translate(0, 0.5, 0)), kit.light(accent, 0.9));
  pin.position.set(cx, 0.03, cz);
  const pulseGeo = kit.own(new THREE.RingGeometry(0.06, 0.075, 40));
  const pulse = new THREE.Mesh(pulseGeo, kit.light(accent, 0.8, { side: THREE.DoubleSide }));
  pulse.rotation.x = -Math.PI / 2;
  pulse.position.set(cx, 0.04, cz);
  group.add(pin, pulse);
  group.add(kit.counter(lote.hectareas, { unit: 'ha', decimals: asWritten(lote.hectareas), color: accent, at: [cx, pinTop + 0.03, cz], delay: 0.5 }));

  group.add(kit.label(lote.nombre ? short(lote.nombre, 26) : 'Tu lote', { sub: lote.lugar ? shortPlace(lote.lugar, 40) : null, color: accent, at: [cx - 0.25, 0.72, -0.75], delay: 0.3 }));

  const tons = lote.calculos?.toneladas;
  if (Number.isFinite(Number(tons))) {
    const crop = lote.cultivo ? String(lote.cultivo) : null;
    const rinde = Number(lote.rinde_esperado_t_ha);
    const sub = [crop, Number.isFinite(rinde) ? `${kit.formatUnit(rinde, 't/ha', asWritten(rinde))}` : null].filter(Boolean).join(' · ')
      + kit.exampleMark(data, 'lote.rinde_esperado_t_ha');
    group.add(kit.counter(tons, { unit: 't', decimals: 0, sub: sub || null, color: PALETTE.gold, at: [cx + 0.2, -0.38, 0.78], duration: 1.8, delay: 0.7 }));
  }

  const avance = Number(campana.avance_pct);
  if (Number.isFinite(avance)) {
    const ringAt = [island.yard.x + 0.02, island.yard.z < 0 ? 0.46 : 0.56, island.yard.z - 0.05];
    const gauge = kit.ring(avance / 100, { at: ringAt, radius: 0.13, width: 0.035, color: PALETTE.green, delay: 0.6 });
    group.add(gauge.object3d);
    const before = Number(campana.dias_desde_siembra) < 0;
    const stageName = campana.etapa_actual ? String(campana.etapa_actual) : before ? 'antes de la siembra' : 'campaña';
    group.add(kit.label(kit.formatUnit(avance, '%'), { sub: stageName, color: PALETTE.green, pct: 4, at: [ringAt[0], ringAt[1] + 0.17, ringAt[2]], delay: 0.8 }));
  }

  return {
    object3d: group,
    update(t, dt, live) {
      const rise = kit.easeOut((live.since - 0.35) / 0.6);
      pin.scale.y = Math.max(1e-3, rise * (pinTop - 0.03));
      const k = (t % 1.6) / 1.6;
      pulse.scale.setScalar(1 + k * 2.2 + live.voice * 1.2);
      pulse.material.opacity = (1 - k) * 0.8 * rise;
    },
    dispose() {
    },
  };
}
