import { arcRibbon, onCircle, num, plain, daysBetween, short, season } from './_props-c.js';

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const campana = data.campana ?? {};
  const calc = campana.calculos ?? {};
  const group = new THREE.Group();
  const labels = [];

  const etapas = (Array.isArray(campana.etapas) ? campana.etapas : []).filter((e) => e && typeof e === 'object' && e.nombre != null);
  const first = etapas[0]?.fecha;
  const last = etapas[etapas.length - 1]?.fecha;
  const span = daysBetween(first, last);
  const frac = (e, i) => {
    const d = span > 0 ? daysBetween(first, e.fecha) : null;
    return d != null ? kit.clamp01(d / span) : etapas.length > 1 ? i / (etapas.length - 1) : 0;
  };
  const avance = num(calc.avance_pct);
  const share = avance != null ? kit.clamp01(avance / 100) : null;
  const sinceFirst = span > 0 ? daysBetween(first, calc.hoy) : null;
  const today = sinceFirst != null ? kit.clamp01(sinceFirst / span) : share;

  const R = 0.8;
  const SWEEP = 300;
  const a0 = 62 - (today ?? 0.4) * SWEEP;
  const angle = (f) => a0 + f * SWEEP;

  const island = kit.loteIsland(data, { size: 0.86, centre: [0, -0.02], yard: false, ...season(data) });
  group.add(island.object3d);

  const SEG = 120;
  const whole = new THREE.Mesh(arcRibbon(THREE, kit, R, 0.035, a0, a0 + SWEEP, { y: 0.0, segments: SEG }), kit.light(PALETTE.white, 0.28, { side: THREE.DoubleSide }));
  group.add(whole);
  let pastGeo = null;
  const pastSeg = Math.max(1, Math.round(SEG * (today ?? 0)));
  if (today != null && today > 0) {
    pastGeo = arcRibbon(THREE, kit, R, 0.05, a0, angle(today), { y: 0.004, segments: pastSeg });
    group.add(new THREE.Mesh(pastGeo, kit.light(accent, 1, { side: THREE.DoubleSide })));
  }

  const nextName = plain(calc.proxima_etapa);
  const named = etapas.findIndex((e) => plain(e.nombre) === 'cosecha');
  const harvestIdx = etapas.length > 1 ? (named >= 0 ? named : etapas.length - 1) : -1;
  const marks = [];
  const markGeo = kit.own(new THREE.OctahedronGeometry(0.04, 0));
  etapas.forEach((e, i) => {
    const f = frac(e, i);
    const isLast = i === harvestIdx;
    const done = today != null ? f <= today + 1e-6 : false;
    const next = !done && nextName && plain(e.nombre) === nextName;
    const c = isLast ? PALETTE.gold : done ? PALETTE.green : next ? PALETTE.amber : PALETTE.white;
    const m = new THREE.Mesh(markGeo, kit.light(c, done || next || isLast ? 1 : 0.55));
    m.position.set(...onCircle(R, angle(f), 0.06));
    group.add(m);
    marks.push({ mesh: m, f, next, isLast, i });
  });

  const beam = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.007, 0.007, 1, 5).translate(0, 0.5, 0)), kit.light(accent, 0.9));
  const head = new THREE.Mesh(kit.own(new THREE.IcosahedronGeometry(0.035, 0)), kit.light(PALETTE.white));
  const BEAM_H = 0.3;
  if (today != null) group.add(beam, head);

  const nextMark = marks.find((m) => m.next) ?? marks.find((m) => today != null && m.f > today);
  const spark = new THREE.Mesh(kit.own(new THREE.IcosahedronGeometry(0.022, 0)), kit.light(PALETTE.amber));
  if (nextMark && today != null) group.add(spark);

  const days = num(calc.dias_desde_siembra);
  const stage = calc.etapa_actual ? String(calc.etapa_actual) : null;
  const chipY = (p) => (p[2] < -0.45 ? 0.42 : 0.08);
  const pct = share ?? today;
  if (pct != null) {
    const when = days != null && days < 0 ? 'antes de la siembra' : days != null ? `día ${kit.formatNumber(days)}` : null;
    const sub = [stage, when].filter(Boolean).join(' · ');
    labels.push(kit.counter(pct * 100, { unit: '%', decimals: 0, sub: sub || null, color: accent, pct: 5.2, at: [0.02, 0.5, -0.05], delay: 0.6 }));
  }
  const guess = (stage) => (stage?.estimada === true ? ' · estimada' : '');
  const toNext = num(calc.dias_a_proxima_etapa);
  const toHarvest = num(calc.dias_a_cosecha);
  const harvest = marks.find((m) => m.isLast);
  if (toNext != null && nextMark && !(nextMark.isLast && toHarvest != null)) {
    const p = onCircle(R, angle(nextMark.f), 0);
    labels.push(kit.counter(toNext, { unit: toNext === 1 ? 'día' : 'días', decimals: 0, sub: calc.proxima_etapa ? `hasta ${String(calc.proxima_etapa)}${guess(etapas[nextMark.i])}` : null, color: PALETTE.amber, at: [p[0] + 0.1, chipY(p), p[2]], align: 'left', delay: 0.9 }));
  }
  if (toHarvest != null) {
    const p = harvest ? onCircle(R, angle(harvest.f), 0) : [-0.7, 0, -0.5];
    const name = harvest ? String(etapas[harvest.i].nombre) : 'cosecha';
    const right = p[0] > 0.25;
    const at = [p[0] + (right ? 0.1 : -0.1), chipY(p), p[2]];
    const align = right ? 'left' : 'right';
    const date = harvest ? etapas[harvest.i].fecha : null;
    if (toHarvest <= 0 && date) {
      labels.push(kit.label(kit.formatDate(date), { sub: name, color: PALETTE.gold, at, align, delay: 1.1 }));
    } else {
      labels.push(kit.counter(toHarvest, { unit: toHarvest === 1 ? 'día' : 'días', decimals: 0, sub: `hasta ${name}${harvest ? guess(etapas[harvest.i]) : ''}`, color: PALETTE.gold, at, align, delay: 1.1 }));
    }
  }
  const task = calc.proxima_tarea;
  const taskMark = kit.exampleMark(data, 'campana.tareas');
  if (task && typeof task === 'object' && task.tarea && labels.length < 4) {
    labels.push(kit.label(task.fecha ? kit.formatDate(task.fecha) : 'próxima tarea', { sub: short(task.tarea, taskMark ? 38 : 44) + taskMark, color: PALETTE.lime, pct: 4.2, at: [0.25, 0.86, -0.72], delay: 1.3 }));
  }
  labels.forEach((l) => group.add(l));

  return {
    object3d: group,
    update(t, dt, live) {
      const run = kit.ease((live.since - 0.25) / 1.3);
      if (pastGeo) pastGeo.setDrawRange(0, Math.round(pastSeg * run) * 6);
      if (today != null) {
        const p = onCircle(R, angle(today * run), 0);
        const h = BEAM_H * (1 + 0.25 * live.voice) * kit.easeOut((live.since - 0.2) / 0.5) + 1e-3;
        beam.position.set(p[0], 0.0, p[2]);
        beam.scale.y = h;
        head.position.set(p[0], h, p[2]);
        head.rotation.y = t * 1.5;
      }
      marks.forEach((m) => {
        const appear = kit.easeOut((live.since - 0.3 - m.f * 0.9) / 0.35);
        const pulse = m.next ? 1.3 + 0.3 * Math.sin(t * 4) : m.isLast ? 1.35 : 1;
        m.mesh.scale.setScalar(Math.max(1e-3, appear * pulse));
        m.mesh.rotation.y = t * 0.9;
      });
      if (nextMark && today != null) {
        const k = (Math.max(0, live.since - 1.8) % 2.4) / 2.4;
        const f = today + (nextMark.f - today) * kit.ease(k);
        const p = onCircle(R, angle(f), 0.05);
        spark.position.set(p[0], p[1], p[2]);
        spark.visible = live.since > 1.8;
        spark.scale.setScalar(Math.max(1e-3, Math.sin(Math.PI * k)));
      }
    },
    dispose() {},
  };
}
