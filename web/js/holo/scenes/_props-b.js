export function num(value) {
  if (value == null || value === '' || typeof value === 'boolean') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function text(value) {
  if (value == null) return null;
  const s = String(value).trim();
  return s ? s : null;
}

export function money(kit, data, value, per = '', decimals = null) {
  const symbol = text(data?.simbolo_moneda) ?? 'US$';
  return kit.formatUnit(value, per ? `${symbol}/${per}` : symbol, decimals);
}

export function roundedRect(w, d, r = 0.14, { cx = 0, cz = 0, seg = 3 } = {}) {
  const pts = [];
  const hw = w / 2 - r;
  const hd = d / 2 - r;
  const corners = [[hw, -hd, -90], [hw, hd, 0], [-hw, hd, 90], [-hw, -hd, 180]];
  for (const [x, z, a0] of corners) {
    for (let i = 0; i <= seg; i++) {
      const a = ((a0 + (90 * i) / seg) * Math.PI) / 180;
      pts.push([cx + x + Math.cos(a) * r, cz + z + Math.sin(a) * r]);
    }
  }
  return pts;
}

export function coinGeometry(THREE, kit, { r = 0.034, t = 0.011 } = {}) {
  return kit.own(new THREE.CylinderGeometry(r, r, t, 10, 1));
}

export function billGeometry(THREE, kit, { w = 0.1, d = 0.05, t = 0.006 } = {}) {
  return kit.own(new THREE.BoxGeometry(w, t, d));
}

export function instanced(THREE, kit, geometry, count, { color = '#ffffff', glow = 0, light = false, opacity = 1 } = {}) {
  const material = light
    ? kit.light(color, opacity)
    : kit.own(new THREE.MeshLambertMaterial({ color: new THREE.Color(color), flatShading: true, emissive: new THREE.Color(color), emissiveIntensity: glow }));
  const mesh = new THREE.InstancedMesh(geometry, material, Math.max(1, count));
  mesh.count = count;
  mesh.frustumCulled = false;
  return mesh;
}

export function bank(THREE, kit, b, x, z, { s = 1, color = null } = {}) {
  const { PALETTE } = kit;
  const c = color ?? PALETTE.white;
  b.add(new THREE.BoxGeometry(0.34 * s, 0.03 * s, 0.24 * s), { color: PALETTE.sand, at: [x, 0.015 * s, z] });
  b.add(new THREE.BoxGeometry(0.3 * s, 0.025 * s, 0.2 * s), { color: PALETTE.sand, at: [x, 0.042 * s, z] });
  b.add(new THREE.BoxGeometry(0.26 * s, 0.17 * s, 0.12 * s), { color: PALETTE.metal, at: [x, 0.14 * s, z - 0.03 * s] });
  for (let i = 0; i < 4; i++) {
    b.add(new THREE.CylinderGeometry(0.014 * s, 0.016 * s, 0.17 * s, 6), { color: c, at: [x + (-0.105 + 0.07 * i) * s, 0.14 * s, z + 0.065 * s] });
  }
  b.add(new THREE.BoxGeometry(0.3 * s, 0.025 * s, 0.2 * s), { color: c, at: [x, 0.237 * s, z] });
  const gable = new THREE.Shape([new THREE.Vector2(-0.16 * s, 0), new THREE.Vector2(0.16 * s, 0), new THREE.Vector2(0, 0.075 * s)]);
  const roof = new THREE.ExtrudeGeometry(gable, { depth: 0.2 * s, bevelEnabled: false }).translate(0, 0, -0.1 * s);
  b.add(roof, { color: kit.PALETTE.gold, sides: c, at: [x, 0.25 * s, z] });
}

export function siloBag(THREE, kit, b, x, z, { len = 0.5, r = 0.06, rot = 0 } = {}) {
  const g = new THREE.CapsuleGeometry(r, len - 2 * r, 3, 8);
  b.add(g, { color: kit.PALETTE.white, at: [x, r * 0.8, z], rot: [0, rot, 90], scale: [1, 1, 0.85] });
}

export function sack(THREE, kit, b, x, y, z, { color = null, h = 0.09, rot = 0 } = {}) {
  const c = color ?? kit.PALETTE.sand;
  b.add(new THREE.CylinderGeometry(h * 0.32, h * 0.42, h, 6, 1), { color: c, at: [x, y + h / 2, z], rot: [0, rot, 0], scale: [1, 1, 0.7] });
  b.add(new THREE.ConeGeometry(h * 0.32, h * 0.22, 6, 1), { color: c, at: [x, y + h + h * 0.11, z], rot: [0, rot, 0], scale: [1, 1, 0.7] });
}

export function tagGeometry(THREE, kit, { w = 0.34, h = 0.17, t = 0.024 } = {}) {
  const tip = h * 0.42;
  const shape = new THREE.Shape([
    new THREE.Vector2(-tip * 0.35, 0), new THREE.Vector2(tip * 0.65, h / 2), new THREE.Vector2(w, h / 2),
    new THREE.Vector2(w, -h / 2), new THREE.Vector2(tip * 0.65, -h / 2),
  ]);
  const hole = new THREE.Path();
  hole.absarc(tip * 0.42, 0, h * 0.1, 0, Math.PI * 2, true);
  shape.holes.push(hole);
  return kit.own(new THREE.ExtrudeGeometry(shape, { depth: t, bevelEnabled: false, curveSegments: 6 }).translate(0, 0, -t / 2));
}

export function domeGeometry(THREE, kit, { w = 24, h = 8 } = {}) {
  return kit.own(new THREE.SphereGeometry(1, w, h, 0, Math.PI * 2, 0, Math.PI / 2));
}

export function farmhouse(THREE, kit, b, x, z, { s = 1, rot = 0, color = null } = {}) {
  kit.shed(b, x, z, { w: 0.12 * s, d: 0.09 * s, h: 0.06 * s, rot, color: color ?? kit.PALETTE.red });
}
