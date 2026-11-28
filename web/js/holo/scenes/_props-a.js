const DEG = Math.PI / 180;

export function smooth(THREE, points, n = 48) {
  if (points.length < 3) return points.map((p) => [...p]);
  const curve = new THREE.CatmullRomCurve3(points.map(([x, z]) => new THREE.Vector3(x, 0, z)), false, 'centripetal');
  return curve.getSpacedPoints(n).map((v) => [v.x, v.z]);
}

export function ribbon(THREE, b, points, { width = 0.12, y = 0.006, color = '#cfc6b4' } = {}) {
  const n = points.length;
  if (n < 2) return null;
  const left = [];
  const right = [];
  for (let i = 0; i < n; i++) {
    const a = points[Math.max(0, i - 1)];
    const c = points[Math.min(n - 1, i + 1)];
    let dx = c[0] - a[0];
    let dz = c[1] - a[1];
    const len = Math.hypot(dx, dz) || 1;
    dx /= len;
    dz /= len;
    const h = width / 2;
    left.push([points[i][0] + dz * h, points[i][1] - dx * h]);
    right.push([points[i][0] - dz * h, points[i][1] + dx * h]);
  }
  const pos = [];
  for (let i = 1; i < n; i++) {
    const [l0, r0, l1, r1] = [left[i - 1], right[i - 1], left[i], right[i]];
    pos.push(l0[0], y, l0[1], r0[0], y, r0[1], l1[0], y, l1[1]);
    pos.push(r0[0], y, r0[1], r1[0], y, r1[1], l1[0], y, l1[1]);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.computeVertexNormals();
  if (g.attributes.normal.getY(0) < 0) {
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i += 3) {
      const x = p.getX(i + 1); const yy = p.getY(i + 1); const z = p.getZ(i + 1);
      p.setXYZ(i + 1, p.getX(i + 2), p.getY(i + 2), p.getZ(i + 2));
      p.setXYZ(i + 2, x, yy, z);
    }
    g.computeVertexNormals();
  }
  b.add(g, { color });
  return { left, right };
}

export function dashes(THREE, b, points, { every = 0.09, length = 0.045, y = 0.009, color = '#f4f7fb' } = {}) {
  let carry = 0;
  for (let i = 1; i < points.length; i++) {
    const [ax, az] = points[i - 1];
    const [bx, bz] = points[i];
    const seg = Math.hypot(bx - ax, bz - az);
    const yaw = Math.atan2(-(bz - az), bx - ax) / DEG;
    for (let d = carry; d < seg; d += every) {
      const k = d / seg;
      b.add(new THREE.BoxGeometry(length, 0.003, 0.008), { color, at: [ax + (bx - ax) * k, y, az + (bz - az) * k], rot: [0, yaw, 0] });
    }
    carry = (carry - seg) % every;
    if (carry < 0) carry += every;
  }
}

export function groundCurve(THREE, points, { y = 0, closed = false } = {}) {
  return new THREE.CatmullRomCurve3(points.map(([x, z]) => new THREE.Vector3(x, y, z)), closed, 'centripetal');
}

export function follow(curve, u, obj, { lift = 0, tmp = null, tan = null } = {}) {
  const p = curve.getPointAt(Math.min(1, Math.max(0, u)), tmp ?? undefined);
  const d = curve.getTangentAt(Math.min(1, Math.max(0, u)), tan ?? undefined);
  obj.position.set(p.x, p.y + lift, p.z);
  obj.rotation.set(0, Math.atan2(-d.z, d.x), 0);
  return obj;
}

export function truckFleet(THREE, kit, count, { len = 0.3, grain = true } = {}) {
  const proto = kit.truck({ len, grain }).children[0];
  const mesh = new THREE.InstancedMesh(proto.geometry, proto.material, Math.max(1, count));
  mesh.frustumCulled = false;
  const dummy = new THREE.Object3D();
  return {
    mesh,
    place(i, x, y, z, yaw, scale = 1) {
      dummy.position.set(x, y, z);
      dummy.rotation.set(0, yaw, 0);
      dummy.scale.setScalar(Math.max(1e-4, scale));
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    },
    commit() {
      mesh.instanceMatrix.needsUpdate = true;
    },
  };
}

export function combine(THREE, kit, { len = 0.3, header = 0.2 } = {}) {
  const { PALETTE } = kit;
  const u = len / 0.3;
  const b = kit.batch();
  b.add(new THREE.BoxGeometry(0.17 * u, 0.1 * u, 0.12 * u), { color: PALETTE.white, at: [-0.03 * u, 0.1 * u, 0] });
  b.add(new THREE.BoxGeometry(0.172 * u, 0.014 * u, 0.122 * u), { color: PALETTE.amber, at: [-0.03 * u, 0.075 * u, 0] });
  b.add(new THREE.BoxGeometry(0.1 * u, 0.04 * u, 0.1 * u), { color: PALETTE.white, at: [-0.05 * u, 0.17 * u, 0] });
  b.add(new THREE.BoxGeometry(0.09 * u, 0.01 * u, 0.09 * u), { color: PALETTE.grain, at: [-0.05 * u, 0.191 * u, 0] });
  b.add(new THREE.BoxGeometry(0.06 * u, 0.065 * u, 0.075 * u), { color: PALETTE.cab, at: [0.06 * u, 0.185 * u, 0] });
  b.add(new THREE.BoxGeometry(0.012 * u, 0.045 * u, 0.068 * u), { color: PALETTE.blue, at: [0.091 * u, 0.19 * u, 0] });
  b.add(new THREE.CylinderGeometry(0.006 * u, 0.006 * u, 0.06 * u, 5), { color: PALETTE.steel, at: [-0.1 * u, 0.18 * u, -0.03 * u] });
  b.add(new THREE.BoxGeometry(0.07 * u, 0.04 * u, 0.06 * u), { color: PALETTE.red, at: [0.1 * u, 0.06 * u, 0], rot: [0, 0, -18] });
  b.add(new THREE.BoxGeometry(0.05 * u, 0.035 * u, header), { color: PALETTE.amber, at: [0.15 * u, 0.028 * u, 0] });
  for (let i = -3; i <= 3; i++) {
    b.add(new THREE.ConeGeometry(0.01 * u, 0.04 * u, 4), { color: PALETTE.gold, at: [0.185 * u, 0.02 * u, (i / 3.4) * header * 0.5], rot: [0, 0, -90] });
  }
  for (const s of [-1, 1]) {
    b.add(new THREE.CylinderGeometry(0.05 * u, 0.05 * u, 0.03 * u, 8), { color: PALETTE.steel, at: [0.035 * u, 0.05 * u, s * 0.072 * u], rot: [90, 0, 0] });
    b.add(new THREE.CylinderGeometry(0.03 * u, 0.03 * u, 0.022 * u, 7), { color: PALETTE.steel, at: [-0.095 * u, 0.03 * u, s * 0.066 * u], rot: [90, 0, 0] });
  }
  const group = new THREE.Group();
  group.add(b.mesh());
  const r = kit.batch();
  r.add(new THREE.CylinderGeometry(0.022 * u, 0.022 * u, header * 0.96, 6), { color: PALETTE.red, rot: [90, 0, 0] });
  const reel = r.mesh();
  reel.position.set(0.16 * u, 0.06 * u, 0);
  group.add(reel);
  const a = kit.batch();
  a.add(new THREE.CylinderGeometry(0.008 * u, 0.008 * u, 0.2 * u, 6), { color: PALETTE.white, at: [0, 0, 0.1 * u], rot: [90, 0, 0] });
  a.add(new THREE.CylinderGeometry(0.008 * u, 0.006 * u, 0.03 * u, 6), { color: PALETTE.amber, at: [0, -0.012 * u, 0.2 * u] });
  const auger = new THREE.Group();
  auger.add(a.mesh());
  auger.position.set(-0.06 * u, 0.2 * u, 0);
  group.add(auger);
  return { group, reel, auger, augerLength: 0.2 * u, augerDrop: 0.03 * u };
}

export function grainCart(THREE, kit, { len = 0.26 } = {}) {
  const { PALETTE } = kit;
  const u = len / 0.26;
  const b = kit.batch();
  b.add(new THREE.BoxGeometry(0.07 * u, 0.04 * u, 0.05 * u), { color: PALETTE.green, at: [0.09 * u, 0.05 * u, 0] });
  b.add(new THREE.BoxGeometry(0.04 * u, 0.045 * u, 0.045 * u), { color: PALETTE.cab, at: [0.07 * u, 0.09 * u, 0] });
  for (const s of [-1, 1]) {
    b.add(new THREE.CylinderGeometry(0.032 * u, 0.032 * u, 0.02 * u, 8), { color: PALETTE.steel, at: [0.07 * u, 0.032 * u, s * 0.035 * u], rot: [90, 0, 0] });
    b.add(new THREE.CylinderGeometry(0.018 * u, 0.018 * u, 0.014 * u, 7), { color: PALETTE.steel, at: [0.12 * u, 0.018 * u, s * 0.03 * u], rot: [90, 0, 0] });
  }
  b.add(new THREE.CylinderGeometry(0.06 * u, 0.04 * u, 0.06 * u, 4, 1), { color: PALETTE.red, at: [-0.05 * u, 0.07 * u, 0], rot: [0, 45, 0], scale: [1.25, 1, 0.85] });
  b.add(new THREE.BoxGeometry(0.09 * u, 0.012 * u, 0.065 * u), { color: PALETTE.grain, at: [-0.05 * u, 0.1 * u, 0] });
  b.add(new THREE.BoxGeometry(0.05 * u, 0.008 * u, 0.008 * u), { color: PALETTE.steel, at: [0.025 * u, 0.04 * u, 0] });
  for (const s of [-1, 1]) {
    b.add(new THREE.CylinderGeometry(0.03 * u, 0.03 * u, 0.018 * u, 8), { color: PALETTE.steel, at: [-0.05 * u, 0.03 * u, s * 0.045 * u], rot: [90, 0, 0] });
  }
  const group = new THREE.Group();
  group.add(b.mesh());
  return group;
}

export function siloBags(THREE, kit, count, { r = 0.05 } = {}) {
  const g = kit.own(new THREE.CapsuleGeometry(r, 1, 3, 10).rotateZ(Math.PI / 2).translate(0.5, 0, 0).scale(1, 0.78, 1));
  g.translate(0, r * 0.7, 0);
  const mesh = new THREE.InstancedMesh(g, kit.mat(kit.PALETTE.white), Math.max(1, count));
  mesh.frustumCulled = false;
  const dummy = new THREE.Object3D();
  return {
    mesh,
    place(i, x, z, length, yaw = 0) {
      const l = Math.max(0, length);
      const body = Math.max(1e-4, l - 2 * r);
      const s = Math.min(1, l / (2 * r + 1e-6));
      dummy.position.set(x + (l > 2 * r ? r : l / 2), 0, z);
      dummy.rotation.set(0, yaw, 0);
      dummy.scale.set(body, Math.max(1e-4, s), Math.max(1e-4, s));
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    },
    commit() {
      mesh.instanceMatrix.needsUpdate = true;
    },
  };
}

export function bagger(THREE, kit, { size = 0.13 } = {}) {
  const { PALETTE } = kit;
  const u = size / 0.13;
  const b = kit.batch();
  b.add(new THREE.BoxGeometry(0.05 * u, 0.09 * u, 0.12 * u), { color: PALETTE.red, at: [0, 0.06 * u, 0] });
  b.add(new THREE.CylinderGeometry(0.055 * u, 0.025 * u, 0.06 * u, 4), { color: PALETTE.amber, at: [-0.02 * u, 0.13 * u, 0], rot: [0, 45, 0] });
  b.add(new THREE.BoxGeometry(0.008 * u, 0.1 * u, 0.13 * u), { color: PALETTE.white, at: [0.03 * u, 0.065 * u, 0] });
  for (const s of [-1, 1]) {
    b.add(new THREE.CylinderGeometry(0.022 * u, 0.022 * u, 0.014 * u, 7), { color: PALETTE.steel, at: [-0.01 * u, 0.022 * u, s * 0.068 * u], rot: [90, 0, 0] });
  }
  const group = new THREE.Group();
  group.add(b.mesh());
  return group;
}

export function ship(THREE, kit, { len = 0.9, beam = 0.17, depth = 0.09, holds = 4 } = {}) {
  const { PALETTE } = kit;
  const b = kit.batch();
  const half = len / 2;
  const bow = len * 0.16;
  const outline = [[-half, -beam / 2], [half - bow, -beam / 2], [half, 0], [half - bow, beam / 2], [-half, beam / 2]];
  const shape = new THREE.Shape(outline.map(([x, z]) => new THREE.Vector2(x, -z)));
  const lower = depth * 0.9;
  const upper = depth * 0.55;
  b.add(new THREE.ExtrudeGeometry(shape, { depth: lower, bevelEnabled: false }), { color: PALETTE.red, sides: PALETTE.red, rot: [-90, 0, 0], at: [0, -depth, 0] });
  b.add(new THREE.ExtrudeGeometry(shape, { depth: upper, bevelEnabled: false }), { color: PALETTE.sand, sides: PALETTE.white, rot: [-90, 0, 0], at: [0, -depth + lower, 0] });
  const deckY = -depth + lower + upper;
  b.add(new THREE.BoxGeometry(0.09 * (len / 0.9), 0.11, beam * 0.9), { color: PALETTE.white, at: [-half + 0.06 * (len / 0.9), deckY + 0.055, 0] });
  b.add(new THREE.BoxGeometry(0.092 * (len / 0.9), 0.02, beam * 0.92), { color: PALETTE.blue, at: [-half + 0.06 * (len / 0.9), deckY + 0.085, 0] });
  b.add(new THREE.CylinderGeometry(0.018, 0.022, 0.06, 6), { color: PALETTE.amber, at: [-half + 0.03 * (len / 0.9), deckY + 0.14, 0] });
  const holdLen = (len - 0.22 * (len / 0.9) - bow) / holds;
  const holdX = [];
  for (let i = 0; i < holds; i++) {
    const x = -half + 0.14 * (len / 0.9) + holdLen * (i + 0.5);
    holdX.push(x);
    b.add(new THREE.BoxGeometry(holdLen * 0.8, 0.018, beam * 0.66), { color: PALETTE.steel, at: [x, deckY + 0.009, 0] });
  }
  const group = new THREE.Group();
  group.add(b.mesh());
  const g = kit.own(new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0));
  const grain = new THREE.InstancedMesh(g, kit.mat(PALETTE.grain, { glow: 0.15 }), holds);
  grain.frustumCulled = false;
  group.add(grain);
  const dummy = new THREE.Object3D();
  const fill = (f) => {
    holdX.forEach((x, i) => {
      const k = Math.min(1, Math.max(0, f * holds - (holds - 1 - i)));
      dummy.position.set(x, deckY - 0.02, 0);
      dummy.scale.set(holdLen * 0.74, Math.max(1e-4, 0.038 * k), beam * 0.6);
      dummy.updateMatrix();
      grain.setMatrixAt(i, dummy.matrix);
    });
    grain.instanceMatrix.needsUpdate = true;
  };
  fill(0);
  return { group, fill, deckY, holdX, holdLen };
}

export function terminal(THREE, kit, b, x, z, { cols = 4, rows = 2, r = 0.055, h = 0.42, towardX = 0.5, galleryZ = 0.3 } = {}) {
  const { PALETTE } = kit;
  for (let i = 0; i < cols; i++) {
    for (let j = 0; j < rows; j++) {
      const sx = x + (i - (cols - 1) / 2) * r * 2.05;
      const sz = z + (j - (rows - 1) / 2) * r * 2.05;
      b.add(new THREE.CylinderGeometry(r, r, h, 10, 1), { color: j ? PALETTE.metal : PALETTE.white, at: [sx, h / 2, sz] });
    }
  }
  b.add(new THREE.BoxGeometry(cols * r * 2.05, 0.03, 0.05), { color: PALETTE.steel, at: [x, h + 0.015, z] });
  const tx = x + (cols / 2) * r * 2.05 + 0.06;
  const th = h + 0.16;
  b.add(new THREE.BoxGeometry(0.09, th, 0.1), { color: PALETTE.white, at: [tx, th / 2, z] });
  b.add(new THREE.BoxGeometry(0.092, 0.03, 0.102), { color: PALETTE.amber, at: [tx, th - 0.04, z] });
  b.add(new THREE.BoxGeometry(0.06, 0.04, 0.07), { color: PALETTE.metal, at: [tx, th + 0.02, z] });
  const end = [x + towardX, h * 0.82, z + galleryZ];
  const dx = end[0] - tx;
  const dz = end[2] - z;
  const dy = end[1] - (th - 0.06);
  const run = Math.hypot(dx, dz);
  const length = Math.hypot(run, dy);
  const yaw = Math.atan2(-dz, dx) / DEG;
  const pitch = Math.atan2(dy, run) / DEG;
  const gallery = new THREE.BoxGeometry(length, 0.035, 0.04).rotateZ(pitch * DEG).rotateY(yaw * DEG);
  b.add(gallery, { color: PALETTE.steel, at: [(tx + end[0]) / 2, (th - 0.06 + end[1]) / 2, (z + end[2]) / 2] });
  b.add(new THREE.BoxGeometry(0.03, end[1], 0.03), { color: PALETTE.metal, at: [end[0], end[1] / 2, end[2] - 0.08] });
  return { tower: [tx, th, z], galleryEnd: end };
}

export function grainStream(THREE, kit, { count = 24, size = 0.012, color = null, speed = 1.3, spread = 0.008, arc = 0 } = {}) {
  const g = kit.own(new THREE.BoxGeometry(size, size, size));
  const mesh = new THREE.InstancedMesh(g, kit.light(color ?? kit.PALETTE.grain, 1), count);
  mesh.frustumCulled = false;
  const dummy = new THREE.Object3D();
  const from = new THREE.Vector3();
  const to = new THREE.Vector3();
  return {
    mesh,
    update(t, on, a, b2) {
      from.set(...a);
      to.set(...b2);
      for (let i = 0; i < count; i++) {
        const k = (t * speed + i / count) % 1;
        const shown = (i / count) < on;
        dummy.position.lerpVectors(from, to, k);
        dummy.position.y += arc * 4 * k * (1 - k);
        dummy.position.x += Math.sin(i * 12.9) * spread;
        dummy.position.z += Math.cos(i * 7.3) * spread;
        dummy.rotation.set(i, i * 2, 0);
        dummy.scale.setScalar(shown ? 1 : 1e-4);
        dummy.updateMatrix();
        mesh.setMatrixAt(i, dummy.matrix);
      }
      mesh.instanceMatrix.needsUpdate = true;
    },
  };
}
