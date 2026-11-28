const DEG = Math.PI / 180;

export function plain(text) {
  return String(text ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
}

export function num(value) {
  if (value == null || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function asWritten(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  for (let d = 0; d < 2; d++) if (Math.abs(n * 10 ** d - Math.round(n * 10 ** d)) < 1e-6) return d;
  return 2;
}

export function short(text, max = 40) {
  const s = String(text ?? '').replace(/\s+/g, ' ').trim();
  if (s.length <= max) return s;
  const comma = s.lastIndexOf(',', max);
  if (comma >= max * 0.5) return s.slice(0, comma);
  const space = s.lastIndexOf(' ', max - 1);
  return `${s.slice(0, space >= max * 0.5 ? space : max - 1).replace(/[\s,;:.·-]+$/, '')}…`;
}

export function shortPlace(text, max = 40) {
  const s = String(text ?? '').replace(/\s+/g, ' ').trim();
  const parts = s.split(',').map((p) => p.trim()).filter(Boolean);
  if (s.length > max && parts.length >= 3) return short(`${parts[0]}, ${parts[parts.length - 1]}`, max);
  return short(s, max);
}

export function season(data) {
  const calc = data?.campana?.calculos ?? {};
  const days = num(calc.dias_desde_siembra);
  if (days != null && days < 0) return { crop: false };
  const etapas = Array.isArray(data?.campana?.etapas) ? data.campana.etapas : [];
  const harvest = etapas.find((e) => plain(e?.nombre) === 'cosecha');
  const after = harvest ? daysBetween(harvest.fecha, calc.hoy) : null;
  if (after != null && after > 0) return { crop: false };
  const avance = num(calc.avance_pct);
  return avance != null ? { stage: Math.min(1, Math.max(0, avance / 100)) } : {};
}

export function innerPoint(kit, polygon) {
  const xs = polygon.map((p) => p[0]);
  const zs = polygon.map((p) => p[1]);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const z0 = Math.min(...zs);
  const z1 = Math.max(...zs);
  const mid = [(x0 + x1) / 2, (z0 + z1) / 2];
  const room = Math.min(x1 - x0, z1 - z0) * 0.2;
  if (kit.insidePolygon(mid[0], mid[1], polygon) && kit.edgeDistance(mid[0], mid[1], polygon) >= room) return mid;
  let best = mid;
  let far = -Infinity;
  const N = 16;
  for (let i = 0; i <= N; i++) {
    for (let j = 0; j <= N; j++) {
      const x = x0 + ((x1 - x0) * i) / N;
      const z = z0 + ((z1 - z0) * j) / N;
      if (!kit.insidePolygon(x, z, polygon)) continue;
      const d = kit.edgeDistance(x, z, polygon) - 0.05 * Math.hypot(x - mid[0], z - mid[1]);
      if (d > far) { far = d; best = [x, z]; }
    }
  }
  return best;
}

export function daysBetween(a, b) {
  const pa = Date.parse(String(a ?? '').slice(0, 10));
  const pb = Date.parse(String(b ?? '').slice(0, 10));
  return Number.isFinite(pa) && Number.isFinite(pb) ? Math.round((pb - pa) / 86400000) : null;
}

export function riskLevel(word) {
  const s = plain(word);
  if (!s) return 0;
  if (s.includes('alto') || s.includes('extremo') || s.includes('severo')) return 3;
  if (s.includes('medio') || s.includes('moderado')) return 2;
  if (s.includes('bajo') || s.includes('nulo') || s.includes('ninguno')) return 1;
  return 0;
}

export function dimmed(THREE, kit, c, k = 0.55) {
  return new THREE.Color(c).lerp(new THREE.Color(kit.PALETTE.steel), k);
}

export function pin(THREE, kit, { color, height = 0.42, at = [0, 0, 0], pulse = 0.07, period = 1.6, head: headSize = 0.028 } = {}) {
  const group = new THREE.Group();
  group.position.set(...at);
  const stem = new THREE.Mesh(kit.own(new THREE.CylinderGeometry(0.006, 0.006, 1, 5).translate(0, 0.5, 0)), kit.light(color, 0.9));
  const head = new THREE.Mesh(kit.own(new THREE.OctahedronGeometry(headSize, 0)), kit.light(color));
  const ring = new THREE.Mesh(kit.own(new THREE.RingGeometry(pulse * 0.82, pulse, 40)), kit.light(color, 0.8, { side: THREE.DoubleSide }));
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = 0.012;
  group.add(stem, head, ring);
  return {
    object3d: group,
    top: [at[0], at[1] + height + 0.05, at[2]],
    update(t, voice = 0, rise = 1) {
      const r = Math.max(1e-3, rise);
      stem.scale.y = r * height;
      head.position.y = r * height;
      head.scale.setScalar(Math.max(1e-3, Math.min(1, rise * 1.5)) * (1 + 0.25 * voice));
      head.rotation.y = t * 1.4;
      const k = (t % period) / period;
      ring.scale.setScalar(1 + k * 2.2 + voice * 1.2);
      ring.material.opacity = (1 - k) * 0.85 * Math.min(1, rise * 2);
    },
  };
}

export function checkGeometry(THREE, kit, size = 0.07) {
  const b = kit.batch();
  const s = size;
  const t = s * 0.2;
  b.add(new THREE.BoxGeometry(s * 0.42, t, t), { at: [-s * 0.26, -s * 0.06, 0], rot: [0, 0, -45] });
  b.add(new THREE.BoxGeometry(s * 0.82, t, t), { at: [s * 0.1, s * 0.08, 0], rot: [0, 0, 50] });
  return b.geometry();
}

export function arcRibbon(THREE, kit, r, w, a0, a1, { y = 0.02, segments = 96 } = {}) {
  const pos = [];
  const idx = [];
  for (let i = 0; i <= segments; i++) {
    const a = (a0 + ((a1 - a0) * i) / segments) * DEG;
    const s = Math.sin(a);
    const c = -Math.cos(a);
    pos.push((r - w / 2) * s, y, (r - w / 2) * c, (r + w / 2) * s, y, (r + w / 2) * c);
    if (i) idx.push(2 * i - 2, 2 * i - 1, 2 * i, 2 * i - 1, 2 * i + 1, 2 * i);
  }
  const g = kit.own(new THREE.BufferGeometry());
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  return g;
}

export function onCircle(r, a, y = 0) {
  return [r * Math.sin(a * DEG), y, -r * Math.cos(a * DEG)];
}

const LAND = [
  [[-77, 8], [-72, 12], [-63, 10.5], [-60, 8], [-52, 5], [-50, 0], [-44, -2], [-35, -5], [-35, -9], [-39, -15], [-40, -22],
    [-48, -26], [-53, -34], [-58, -38], [-62, -39], [-65, -42], [-67, -46], [-66, -50], [-69, -52], [-68, -55], [-72, -53],
    [-74, -48], [-73, -40], [-71, -30], [-70, -18], [-76, -14], [-81, -6], [-80, -1], [-78, 2]],
  [[-168, 66], [-156, 71], [-125, 70], [-95, 72], [-80, 73], [-62, 60], [-55, 50], [-66, 44], [-70, 41], [-76, 35], [-81, 31],
    [-80, 25], [-82, 28], [-84, 30], [-90, 29], [-97, 26], [-97, 20], [-92, 18], [-87, 21], [-88, 15], [-83, 9], [-78, 8],
    [-80, 7], [-86, 12], [-92, 15], [-105, 20], [-110, 24], [-117, 32], [-124, 40], [-124, 48], [-135, 58], [-150, 60], [-165, 62]],
  [[-45, 60], [-20, 70], [-20, 82], [-60, 82], [-73, 77], [-55, 68]],
  [[-17, 15], [-17, 21], [-10, 30], [-6, 36], [10, 37], [20, 32], [32, 31], [35, 28], [43, 12], [51, 12], [42, -2], [40, -10],
    [35, -24], [32, -28], [20, -35], [18, -30], [12, -18], [13, -6], [9, 4], [-5, 5], [-12, 8]],
  [[-10, 36], [-9, 43], [-2, 44], [-5, 48], [5, 53], [8, 57], [5, 62], [15, 69], [28, 71], [40, 67], [45, 45], [40, 41],
    [28, 41], [26, 38], [20, 40], [15, 38], [12, 44], [8, 44], [3, 43]],
];

function onLand(lon, lat) {
  if (lat < -70) return true;
  for (const poly of LAND) {
    let hit = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [xi, yi] = poly[i];
      const [xj, yj] = poly[j];
      if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) hit = !hit;
    }
    if (hit) return true;
  }
  return false;
}

export function latLon(THREE, lat, lon) {
  const a = lat * DEG;
  const o = lon * DEG;
  return new THREE.Vector3(Math.cos(a) * Math.sin(o), Math.sin(a), Math.cos(a) * Math.cos(o));
}

export function globe(THREE, kit, { radius = 0.45, quality = 'medium' } = {}) {
  const { PALETTE } = kit;
  const group = new THREE.Group();
  const ocean = new THREE.Mesh(kit.own(new THREE.IcosahedronGeometry(radius, 3)), kit.mat(PALETTE.water, { glow: 0.28 }));
  group.add(ocean);
  const count = { low: 900, medium: 1500, high: 2200 }[quality] ?? 1500;
  const spots = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i++) {
    const y = 1 - (2 * (i + 0.5)) / count;
    const lat = Math.asin(y) / DEG;
    const lon = ((((i * golden) / DEG) % 360) + 540) % 360 - 180;
    if (onLand(lon, lat)) spots.push([lat, lon]);
  }
  const tile = (Math.sqrt((4 * Math.PI) / count) * radius) * 0.5;
  const g = kit.own(new THREE.CylinderGeometry(tile, tile, 0.016, 6, 1).translate(0, 0.004, 0));
  const mesh = new THREE.InstancedMesh(g, kit.mat(PALETTE.white), Math.max(1, spots.length));
  mesh.count = spots.length;
  const up = new THREE.Vector3(0, 1, 0);
  const dummy = new THREE.Object3D();
  const c = new THREE.Color();
  spots.forEach(([lat, lon], i) => {
    const n = latLon(THREE, lat, lon);
    dummy.position.copy(n).multiplyScalar(radius);
    dummy.quaternion.setFromUnitVectors(up, n);
    dummy.updateMatrix();
    mesh.setMatrixAt(i, dummy.matrix);
    const a = Math.abs(lat);
    const shade = a > 66 ? PALETTE.white : a > 15 && a < 32 && lon > -20 ? PALETTE.sand : a < 12 ? PALETTE.leafLight : (i % 3 ? PALETTE.grass : PALETTE.grassLight);
    mesh.setColorAt(i, c.set(shade));
  });
  group.add(mesh);
  return { object3d: group, radius };
}

export function satellite(THREE, kit, { size = 0.2 } = {}) {
  const { PALETTE } = kit;
  const u = size / 0.2;
  const b = kit.batch();
  b.add(new THREE.BoxGeometry(0.045 * u, 0.045 * u, 0.06 * u), { color: PALETTE.gold });
  for (const s of [-1, 1]) {
    b.add(new THREE.BoxGeometry(0.075 * u, 0.004 * u, 0.04 * u), { color: PALETTE.blue, at: [s * 0.065 * u, 0, 0] });
    b.add(new THREE.BoxGeometry(0.02 * u, 0.006 * u, 0.006 * u), { color: PALETTE.metal, at: [s * 0.03 * u, 0, 0] });
  }
  b.add(new THREE.ConeGeometry(0.016 * u, 0.014 * u, 8, 1, true), { color: PALETTE.white, at: [0, -0.03 * u, 0], rot: [0, 0, 0] });
  const group = new THREE.Group();
  group.add(b.mesh());
  return group;
}

export function stepKind(name) {
  const s = plain(name);
  if (s.includes('siembra') || s.includes('sembr')) return 'siembra';
  if (s.includes('fertiliz') || s.includes('insumo') || s.includes('aplicacion') || s.includes('pulveriz')) return 'fertilizacion';
  if (s.includes('monitoreo') || s.includes('satel') || s.includes('control')) return 'monitoreo';
  if (s.includes('cosecha') || s.includes('trilla')) return 'cosecha';
  if (s.includes('transporte') || s.includes('flete') || s.includes('camion') || s.includes('porte')) return 'transporte';
  if (s.includes('acopio') || s.includes('silo') || s.includes('planta') || s.includes('cooperativa')) return 'acopio';
  if (s.includes('puerto') || s.includes('export') || s.includes('buque') || s.includes('terminal')) return 'puerto';
  return 'otro';
}

export function station(THREE, kit, kind, { dim = false, r = 0.13 } = {}) {
  const b = kit.batch();
  const x = 0;
  const z = 0;
  const P = kit.PALETTE;
  const k = (c) => (dim ? dimmed(THREE, kit, c) : c);
  const hex = Array.from({ length: 6 }, (_, i) => [x + r * Math.cos((i * 60 + 30) * DEG), z + r * Math.sin((i * 60 + 30) * DEG)]);
  const logistics = ['transporte', 'acopio', 'puerto'].includes(kind);
  kit.island(hex, { b, thickness: 0.07, top: k(logistics ? P.sand : P.grass), sides: k(P.earth) });
  const add = (geometry, color, at, opts = {}) => b.add(geometry, { color: k(color), at: [x + at[0], at[1], z + at[2]], ...opts });
  switch (kind) {
    case 'siembra':
      add(new THREE.BoxGeometry(0.17, 0.006, 0.15), P.soil, [0, 0.004, 0]);
      for (let i = 0; i < 3; i++) {
        for (let j = 0; j < 3; j++) {
          add(new THREE.ConeGeometry(0.012, 0.045, 4), j % 2 ? P.cropLight : P.crop, [-0.05 + j * 0.05, 0.03, -0.045 + i * 0.045]);
        }
      }
      break;
    case 'fertilizacion':
      add(new THREE.BoxGeometry(0.075, 0.095, 0.05), P.white, [-0.02, 0.048, 0], { rot: [0, 20, 0] });
      add(new THREE.BoxGeometry(0.077, 0.022, 0.052), P.green, [-0.02, 0.06, 0], { rot: [0, 20, 0] });
      for (const [dx, dz] of [[0.06, 0.03], [0.05, -0.04], [0.08, -0.005]]) add(new THREE.IcosahedronGeometry(0.013, 0), P.water, [dx, 0.016, dz]);
      break;
    case 'monitoreo':
      for (let i = 0; i < 3; i++) {
        for (let j = 0; j < 3; j++) {
          const c = [P.high, P.high, P.medium, P.high, P.medium, P.low, P.medium, P.high, P.high][i * 3 + j];
          add(new THREE.BoxGeometry(0.044, 0.008, 0.044), c, [-0.05 + j * 0.05, 0.005, -0.03 + i * 0.05]);
        }
      }
      add(new THREE.CylinderGeometry(0.005, 0.005, 0.13, 4), P.metal, [0.06, 0.065, -0.07]);
      add(new THREE.ConeGeometry(0.03, 0.02, 8, 1, true), P.white, [0.06, 0.135, -0.07], { rot: [35, 0, 0] });
      break;
    case 'cosecha':
      add(new THREE.BoxGeometry(0.1, 0.06, 0.07), P.red, [0, 0.05, 0]);
      add(new THREE.BoxGeometry(0.04, 0.04, 0.05), P.cab, [0.03, 0.1, 0]);
      add(new THREE.BoxGeometry(0.02, 0.025, 0.045), P.blue, [0.052, 0.104, 0]);
      add(new THREE.BoxGeometry(0.03, 0.025, 0.15), P.gold, [0.075, 0.02, 0]);
      add(new THREE.CylinderGeometry(0.008, 0.008, 0.09, 5), P.metal, [-0.03, 0.1, -0.05], { rot: [60, 0, 0] });
      for (const s of [-1, 1]) add(new THREE.CylinderGeometry(0.022, 0.022, 0.012, 7), P.steel, [0.02, 0.022, s * 0.04], { rot: [90, 0, 0] });
      break;
    case 'transporte':
      add(new THREE.BoxGeometry(0.17, 0.004, 0.06), P.road, [0, 0.003, 0], { rot: [0, -20, 0] });
      add(new THREE.BoxGeometry(0.04, 0.04, 0.04), P.cab, [0.06, 0.03, -0.02], { rot: [0, -20, 0] });
      add(new THREE.BoxGeometry(0.1, 0.035, 0.045), P.white, [-0.02, 0.03, 0.01], { rot: [0, -20, 0] });
      add(new THREE.BoxGeometry(0.095, 0.012, 0.04), P.grain, [-0.02, 0.052, 0.01], { rot: [0, -20, 0] });
      add(new THREE.BoxGeometry(0.1, 0.008, 0.002), P.red, [-0.012, 0.022, 0.034], { rot: [0, -20, 0] });
      break;
    case 'acopio':
      for (const [dx, dz] of [[-0.05, -0.02], [0.0, -0.04], [0.05, -0.02]]) kit.silo(b, x + dx, z + dz, { r: 0.026, h: 0.13, color: k(P.metal) });
      add(new THREE.BoxGeometry(0.09, 0.04, 0.04), P.red, [0.0, 0.02, 0.05]);
      break;
    case 'puerto':
      add(new THREE.BoxGeometry(0.2, 0.006, 0.09), P.water, [0, 0.004, 0.04]);
      add(new THREE.BoxGeometry(0.15, 0.03, 0.05), P.red, [0, 0.022, 0.045]);
      add(new THREE.BoxGeometry(0.11, 0.01, 0.036), P.grain, [-0.01, 0.042, 0.045]);
      add(new THREE.BoxGeometry(0.028, 0.03, 0.04), P.white, [0.055, 0.05, 0.045]);
      add(new THREE.BoxGeometry(0.012, 0.15, 0.012), P.amber, [-0.05, 0.075, -0.05]);
      add(new THREE.BoxGeometry(0.11, 0.012, 0.012), P.amber, [-0.02, 0.145, -0.05], { rot: [0, -25, 0] });
      break;
    default:
      add(new THREE.BoxGeometry(0.07, 0.07, 0.07), P.white, [0, 0.035, 0]);
  }
  return b.mesh();
}
