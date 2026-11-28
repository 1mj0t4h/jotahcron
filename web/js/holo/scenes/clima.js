import { num, riskLevel, asWritten, season } from './_props-c.js';

export default function create({ THREE, kit, data }) {
  const { PALETTE } = kit;
  const clima = data.clima ?? {};
  const calc = clima.calculos ?? {};
  const group = new THREE.Group();
  const labels = [];

  const island = kit.loteIsland(data, { size: 0.92, centre: [0.42, 0.06], yard: false, ...season(data) });
  group.add(island.object3d);
  const [icx, icz] = island.toWorld(0.5, 0.5);

  const forecast = num(clima.pronostico_7_dias_mm);
  const prob = num(clima.probabilidad_mas_de_20_mm_pct);
  let cloud = null;
  const CLOUD_Y = 0.6;
  if (forecast != null) {
    const drops = Math.round(Math.min(90, Math.max(0, forecast < 10 ? forecast * 2.6 : 16 + forecast * 1.2)));
    cloud = kit.cloud({ w: 0.52, rain: forecast > 0 && drops > 0, drops: Math.max(1, drops) });
    cloud.position.set(icx, CLOUD_Y, icz);
    group.add(cloud);
    labels.push(kit.counter(forecast, {
      unit: 'mm', decimals: asWritten(forecast), sub: `próximos 7 días${prob != null ? ` · ${kit.formatUnit(prob, '%')} > 20 mm` : ''}${kit.exampleMark(data, 'clima.pronostico')}`,
      color: PALETTE.water, pct: 4.8, at: [icx + 0.12, CLOUD_Y + 0.17, icz], delay: 0.9,
    }));
  }

  const months = (Array.isArray(clima.lluvia_mensual_mm) ? clima.lluvia_mensual_mm : [])
    .map((m) => (Array.isArray(m) ? { fell: num(m[1]), normal: num(m[2]) } : { fell: num(m?.cayo ?? m?.mm), normal: num(m?.normal) }))
    .filter((m) => m.fell != null)
    .slice(-8);
  const rain30 = num(clima.lluvia_30_dias_mm);
  const normal30 = num(clima.lluvia_normal_30_dias_mm);
  const anomaly = num(calc.anomalia_lluvia_pct);
  const AT = [-0.5, 0, -0.62];
  const WIDTH = 0.86;
  const HEIGHT = 0.52;
  let ticks = null;
  if (months.length) {
    const max = Math.max(1e-6, ...months.map((m) => Math.max(m.fell, m.normal ?? 0)));
    const colors = months.map((m, i) => (i === months.length - 1 ? PALETTE.cyan : PALETTE.water));
    const width = Math.min(WIDTH, months.length * 0.15);
    const chart = kit.bars(months.map((m) => m.fell), { at: AT, width, height: HEIGHT, depth: 0.1, gap: 0.32, colors, max, delay: 0.3, stagger: 0.08 });
    group.add(chart.object3d);
    const slot = width / months.length;
    const tb = kit.batch();
    months.forEach((m, i) => {
      if (m.normal == null) return;
      tb.add(new THREE.BoxGeometry(slot * 0.9, 0.008, 0.13), { color: PALETTE.white, at: [chart.tops[i][0], AT[1] + (HEIGHT * m.normal) / max, AT[2]] });
    });
    if (tb.size) {
      ticks = new THREE.Mesh(tb.geometry(), kit.light(PALETTE.white, 0));
      group.add(ticks);
    }
  }
  if (rain30 != null) {
    const parts = [normal30 != null ? `normal ${kit.formatUnit(normal30, 'mm')}` : null, anomaly != null ? kit.formatDelta(anomaly, '%') : null].filter(Boolean);
    const span = clima.lluvia_al ? `30 días al ${kit.formatDate(clima.lluvia_al)}` : '30 días';
    let sub = clima.lluvia_al ? span : 'últimos 30 días';
    if (parts.length) sub = `${span} · ${parts.join(' · ')}`;
    labels.push(kit.counter(rain30, {
      unit: 'mm', decimals: asWritten(rain30), sub,
      color: PALETTE.cyan, pct: 4.8, at: [AT[0] - 0.05, HEIGHT + 0.14, AT[2]], delay: 0.7,
    }));
  }

  const moisture = num(clima.humedad_suelo_pct);
  if (moisture != null) {
    const at = [-0.86, 0.15, 0.3];
    group.add(kit.ring(moisture / 100, { at, radius: 0.12, width: 0.04, color: PALETTE.water, delay: 0.5 }).object3d);
    const by = typeof clima.fuente_humedad === 'string' ? clima.fuente_humedad.split(',')[0].replace('satélite', '').trim() : '';
    labels.push(kit.label(kit.formatUnit(moisture, '%'), { sub: by ? `humedad del suelo · ${by}` : 'humedad del suelo', color: PALETTE.water, pct: 4.4, at: [at[0], at[1] + 0.16, at[2]], delay: 0.8 }));
  }

  const risks = [
    { word: calc.riesgo_falta_de_agua, name: 'falta de agua', sign: 'sun', part: 'clima' },
    { word: calc.riesgo_lluvia_fuerte, name: 'lluvia fuerte', sign: 'drop', part: 'clima.pronostico' },
    { word: clima.riesgo_helada ?? calc.riesgo_helada, name: 'helada', sign: 'frost', part: 'clima.pronostico' },
  ].map((r) => ({ ...r, level: riskLevel(r.word) })).filter((r) => r.level > 0);
  const levelColor = [null, PALETTE.high, PALETTE.medium, PALETTE.orange];
  const towers = [];
  const BLOCK = 0.055;
  risks.forEach((r, i) => {
    const x = -0.36 + (i - (risks.length - 1) / 2) * 0.17;
    const z = 0.85;
    const lit = kit.batch();
    const off = kit.batch();
    for (let k = 0; k < 3; k++) {
      (k < r.level ? lit : off).add(new THREE.BoxGeometry(0.09, BLOCK * 0.86, 0.09), { color: levelColor[r.level], at: [0, BLOCK * (k + 0.5), 0] });
    }
    const top = BLOCK * 3 + 0.05;
    if (r.sign === 'sun') {
      lit.add(new THREE.IcosahedronGeometry(0.03, 0), { color: PALETTE.gold, at: [0, top, 0] });
      for (let a = 0; a < 6; a++) lit.add(new THREE.BoxGeometry(0.016, 0.007, 0.007), { color: PALETTE.gold, at: [0.045 * Math.cos(a * Math.PI / 3), top + 0.045 * Math.sin(a * Math.PI / 3), 0], rot: [0, 0, a * 60] });
    } else if (r.sign === 'drop') {
      lit.add(new THREE.IcosahedronGeometry(0.028, 1), { color: PALETTE.water, at: [0, top - 0.005, 0] });
      lit.add(new THREE.ConeGeometry(0.024, 0.04, 8), { color: PALETTE.water, at: [0, top + 0.028, 0] });
    } else {
      for (let a = 0; a < 3; a++) lit.add(new THREE.BoxGeometry(0.075, 0.01, 0.01), { color: PALETTE.white, at: [0, top, 0], rot: [0, 0, a * 60] });
    }
    const tower = new THREE.Group();
    tower.position.set(x, 0, z);
    tower.add(lit.mesh());
    if (off.size) tower.add(new THREE.Mesh(off.geometry(), kit.light(PALETTE.white, 0.22)));
    group.add(tower);
    towers.push(tower);
  });
  const worst = risks.reduce((a, r) => (!a || r.level > a.level ? r : a), null);
  if (worst && labels.length < 4) {
    labels.push(kit.label(`riesgo ${String(worst.word).trim().toLowerCase()}`, { sub: worst.name + kit.exampleMark(data, worst.part), color: levelColor[worst.level], pct: 4.4, at: [-0.36, 0.34, 0.85], delay: 1.1 }));
  }
  labels.forEach((l) => group.add(l));

  return {
    object3d: group,
    update(t, dt, live) {
      if (cloud) {
        const s = kit.easeOut((live.since - 0.35) / 0.6);
        cloud.position.x = icx + 0.07 * Math.sin((2 * Math.PI * t) / 9);
        cloud.scale.setScalar(Math.max(1e-3, s * (1 + 0.08 * live.voice + 0.02 * Math.sin(t * 1.7))));
        cloud.visible = s > 0.01;
      }
      if (ticks) ticks.material.opacity = 0.95 * kit.easeOut((live.since - 1.0) / 0.4);
      towers.forEach((tower, i) => {
        tower.scale.y = Math.max(1e-3, kit.easeOut((live.since - 0.6 - i * 0.12) / 0.5));
        tower.rotation.y = 0.25 * Math.sin(t * 0.8 + i);
      });
    },
    dispose() {},
  };
}
