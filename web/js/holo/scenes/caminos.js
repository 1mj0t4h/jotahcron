import { smooth, ribbon, dashes, truckFleet } from './_props-a.js';
import { asWritten } from './_props-c.js';

const RAIN_S = 3;

export default function create({ THREE, kit, data, accent }) {
  const { PALETTE } = kit;
  const num = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const log = data.logistica ?? {};
  const clima = data.clima ?? {};
  const km = num(log.acopio?.km_de_tierra);
  const cutMm = num(log.camino_cortado_desde_mm);
  const cutDays = num(log.camino_cortado_dias);
  const forecast = num(clima.pronostico_7_dias_mm);
  const riskFlag = log.calculos?.camino_en_riesgo ?? clima.calculos?.camino_en_riesgo;
  const paved = km === 0;
  const risk = !paved && (typeof riskFlag === 'boolean' ? riskFlag : forecast != null && cutMm != null ? forecast >= cutMm : false);
  const group = new THREE.Group();

  const b = kit.batch();
  kit.island([[-0.95, -0.52], [-0.2, -0.62], [0.78, -0.6], [0.97, -0.3], [0.95, 0.55], [0.2, 0.64], [-0.9, 0.55], [-0.98, 0.05]], { b });
  const lote = data.lote ?? {};
  let contour = Array.isArray(lote.contorno) ? lote.contorno.filter((p) => Array.isArray(p) && p.length >= 2 && p.every(Number.isFinite)) : [];
  if (contour.length < 3) contour = [[0, 0], [1, 0], [1, 1], [0, 1]];
  const us = contour.map((p) => p[0]);
  const vs = contour.map((p) => p[1]);
  const du = Math.max(1e-6, Math.max(...us) - Math.min(...us));
  const dv = Math.max(1e-6, Math.max(...vs) - Math.min(...vs));
  const ratio = num(lote.proporcion) > 0 ? Math.min(2, Math.max(0.5, num(lote.proporcion))) : dv / du;
  const lw = ratio <= 1 ? 0.62 : 0.62 / ratio;
  const ld = ratio <= 1 ? 0.62 * ratio : 0.62;
  const lc = [-0.52, -0.2];
  const lotPoly = contour.map(([u, v]) => [lc[0] + ((u - Math.min(...us)) / du - 0.5) * lw, lc[1] + ((v - Math.min(...vs)) / dv - 0.5) * ld]);
  kit.patch(lotPoly, { b, color: PALETTE.soil, y: 0.003 });
  kit.treeLine(b, [-0.9, -0.5], [-0.3, -0.58], { count: 6, h: 0.17 });
  const rows = kit.cropRows(lotPoly, { crop: kit.cropKind(lote.cultivo), stage: 1, delay: 0.1 });
  if (rows.object3d.material) {
    rows.object3d.material.vertexColors = false;
    rows.object3d.material.color.set(PALETTE.straw);
    rows.object3d.material.needsUpdate = true;
  }
  const ruta = smooth(THREE, [[0.62, -0.6], [0.66, -0.1], [0.62, 0.3], [0.56, 0.62]], 24);
  ribbon(THREE, b, ruta, { width: 0.13, color: PALETTE.road, y: 0.006 });
  dashes(THREE, b, ruta, { every: 0.08, length: 0.035, y: 0.008 });
  group.add(b.mesh(), rows.object3d);

  const gate = lotPoly.reduce((a, p) => (p[0] + p[1] > a[0] + a[1] ? p : a), lotPoly[0]);
  const dirt = smooth(THREE, [[gate[0] - 0.02, gate[1] + 0.04], [-0.2, 0.3], [0.15, 0.22], [0.4, 0.14], [0.58, 0.12]], 40);
  const db = kit.batch();
  ribbon(THREE, db, dirt, { width: 0.12, color: PALETTE.white, y: 0.007 });
  const dirtMat = kit.own(new THREE.MeshLambertMaterial({ color: new THREE.Color(paved ? PALETTE.road : PALETTE.soilLight), flatShading: true, vertexColors: true }));
  const dirtMesh = new THREE.Mesh(db.geometry(), dirtMat);
  group.add(dirtMesh);
  if (paved) {
    const pb = kit.batch();
    dashes(THREE, pb, dirt, { every: 0.08, length: 0.035, y: 0.009 });
    group.add(pb.mesh());
  }
  const dry = new THREE.Color(paved ? PALETTE.road : PALETTE.soilLight);
  const mud = new THREE.Color(PALETTE.earth);
  const dirtCurve = new THREE.CatmullRomCurve3(dirt.map(([x, z]) => new THREE.Vector3(x, 0.009, z)));

  const puddleCount = 6;
  const puddleGeo = kit.own(new THREE.CircleGeometry(1, 12).rotateX(-Math.PI / 2));
  const puddles = new THREE.InstancedMesh(puddleGeo, kit.light(PALETTE.water, 0.9), puddleCount);
  const rippleGeo = kit.own(new THREE.RingGeometry(0.85, 1, 16).rotateX(-Math.PI / 2));
  const ripples = new THREE.InstancedMesh(rippleGeo, kit.light(PALETTE.white, 0.6, { side: THREE.DoubleSide }), puddleCount);
  puddles.frustumCulled = ripples.frustumCulled = false;
  const spots = Array.from({ length: puddleCount }, (_, i) => {
    const p = dirtCurve.getPointAt(0.12 + (0.76 * i) / (puddleCount - 1));
    return { x: p.x + Math.sin(i * 3.1) * 0.02, z: p.z + Math.cos(i * 2.3) * 0.015, r: 0.03 + 0.012 * ((i * 0.618) % 1), phase: (i * 0.37) % 1 };
  });
  if (risk) group.add(puddles, ripples);

  const bar = kit.batch();
  bar.add(new THREE.BoxGeometry(0.02, 0.1, 0.02), { color: PALETTE.white, at: [0, 0.05, -0.08] });
  for (let i = 0; i < 4; i++) bar.add(new THREE.BoxGeometry(0.018, 0.04, 0.042), { color: i % 2 ? PALETTE.white : PALETTE.red, at: [0, 0.085, -0.06 + i * 0.042] });
  const barrier = new THREE.Group();
  barrier.add(bar.mesh());
  const jn = dirtCurve.getPointAt(0.9);
  barrier.position.set(jn.x, 0, jn.z);
  if (risk) group.add(barrier);

  const fleet = truckFleet(THREE, kit, 1, { len: 0.26 });
  const hazards = new THREE.InstancedMesh(kit.own(new THREE.BoxGeometry(0.018, 0.018, 0.018)), kit.light(PALETTE.amber, 1), 2);
  hazards.frustumCulled = false;
  group.add(fleet.mesh, hazards);

  const cloud = kit.cloud({ w: 0.62, rain: true, drops: risk ? 70 : 30 });
  cloud.position.set(0.0, 0.62, 0.18);
  group.add(cloud);

  const maxMm = Math.max(forecast ?? 0, cutMm ?? 0) * 1.2 || 1;
  const gx = -0.72;
  const gz = 0.48;
  const gh = 0.78;
  const tube = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.045, 0.045, gh, 12, 1, true).translate(0, gh / 2, 0)), kit.light(PALETTE.white, 0.22, { side: THREE.DoubleSide }));
  tube.position.set(gx, 0.01, gz);
  const water = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.038, 0.038, 1, 12).translate(0, 0.5, 0)), kit.light(risk ? PALETTE.orange : PALETTE.water, 0.95));
  water.position.set(gx, 0.012, gz);
  water.scale.y = 1e-3;
  const show = forecast != null || cutMm != null;
  if (show) group.add(tube, water);
  let mark = null;
  if (cutMm != null && !paved) {
    mark = new THREE.Mesh(kit.own(new THREE.TorusGeometry(0.06, 0.008, 6, 20).rotateX(Math.PI / 2)), kit.light(PALETTE.red, 1));
    mark.position.set(gx, 0.012 + (gh * cutMm) / maxMm, gz);
    group.add(mark);
  }

  if (km != null) {
    const mid = dirtCurve.getPointAt(0.4);
    const at = [Math.max(0.2, mid.x), -0.32, 0.72];
    group.add(paved
      ? kit.label('todo asfaltado', { sub: 'la lluvia no lo corta', color: accent, at, delay: 0.4 })
      : kit.counter(km, { unit: 'km', decimals: asWritten(km), sub: 'de tierra', color: accent, at, duration: 1.1, delay: 0.4 }));
  }
  if (forecast != null) {
    group.add(kit.counter(forecast, { unit: 'mm', decimals: asWritten(forecast), sub: 'lluvia pronosticada', color: risk ? PALETTE.orange : PALETTE.water, pct: 5, at: [gx, gh + 0.06, gz], duration: RAIN_S, delay: 0.5 }));
  }
  if (cutMm != null && !paved) {
    const days = cutDays != null ? `corta el camino ${kit.formatUnit(cutDays, cutDays === 1 ? 'día' : 'días')}` : 'corta el camino';
    group.add(kit.label(kit.formatUnit(cutMm, 'mm'), { sub: days, color: risk ? PALETTE.red : PALETTE.muted, align: 'right', at: [0.97, 0.44, -0.3], delay: 0.7 }));
  }

  const tmp = new THREE.Vector3();
  const tan = new THREE.Vector3();
  const dummy = new THREE.Object3D();
  const color = new THREE.Color();
  return {
    object3d: group,
    update(t, dt, live) {
      const fill = forecast != null ? kit.easeOut((live.since - 0.5) / RAIN_S) * (forecast / maxMm) : 0;
      water.scale.y = Math.max(1e-3, gh * fill);
      const over = cutMm != null && forecast != null ? fill * maxMm >= cutMm : risk;
      const wet = risk ? kit.clamp01((live.since - (cutMm != null && forecast != null ? 0.5 + RAIN_S * 0.4 : 0.6)) / 2) : 0;
      dirtMat.color.copy(color.copy(dry).lerp(mud, wet));
      if (mark) {
        mark.scale.setScalar(over ? 1.15 + 0.15 * Math.sin(t * 6) : 1);
      }
      if (risk) {
        spots.forEach((p, i) => {
          dummy.position.set(p.x, 0.01, p.z);
          dummy.rotation.set(0, 0, 0);
          dummy.scale.set(p.r * 1.5 * wet, 1, p.r * wet);
          dummy.updateMatrix();
          puddles.setMatrixAt(i, dummy.matrix);
          const k = (t * 0.7 + p.phase) % 1;
          dummy.position.y = 0.012;
          dummy.scale.set(p.r * 1.4 * k * wet + 1e-4, 1, p.r * 0.9 * k * wet + 1e-4);
          dummy.updateMatrix();
          ripples.setMatrixAt(i, dummy.matrix);
        });
        puddles.instanceMatrix.needsUpdate = true;
        ripples.instanceMatrix.needsUpdate = true;
        ripples.material.opacity = 0.6 * wet;
        barrier.scale.set(1, Math.max(1e-3, kit.easeOut((wet - 0.3) / 0.5)), 1);
      }
      const grow = kit.easeOut((live.since - 0.3) / 0.5);
      let u = 0.04;
      if (!risk) {
        const k = (live.since / 10) % 1;
        u = 0.04 + 0.82 * (k < 0.5 ? kit.ease(k * 2.4 - 0.1) : 1 - kit.ease((k - 0.5) * 2.4 - 0.1));
      }
      dirtCurve.getPointAt(u, tmp);
      dirtCurve.getTangentAt(u, tan);
      const yaw = Math.atan2(-tan.z, tan.x);
      fleet.place(0, tmp.x, 0.01, tmp.z, yaw, grow);
      fleet.commit();
      const blink = risk && Math.sin(t * 7) > 0 ? 1 : 1e-4;
      for (let s = 0; s < 2; s++) {
        const lx = -0.17 * 0.26 / 0.36;
        const lz = (s ? 1 : -1) * 0.04 * 0.26 / 0.36;
        dummy.position.set(tmp.x + Math.cos(yaw) * lx + Math.sin(yaw) * lz, 0.07, tmp.z - Math.sin(yaw) * lx + Math.cos(yaw) * lz);
        dummy.rotation.set(0, 0, 0);
        dummy.scale.setScalar(blink * grow * (1 + 0.5 * live.voice));
        dummy.updateMatrix();
        hazards.setMatrixAt(s, dummy.matrix);
      }
      hazards.instanceMatrix.needsUpdate = true;
      cloud.position.x = 0.0 + 0.08 * Math.sin(t * 0.3);
      cloud.position.y = 0.62 + 0.015 * Math.sin(t * 0.8);
    },
    dispose() {
    },
  };
}
