// 穿模体检：找出场景里互相穿插的物件。只在调试时用，页面平时不加载。
// 用法：打开页面后在控制台执行
//   const { audit } = await import('./audit.js'); console.table(audit(__twin));
// 原理：在每个物件表面取样点，用射线奇偶法判断点是否落在别的物件内部，再量它陷进去多深。
import * as THREE from 'three';

const DIRS = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1],
  [1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0], [0, 1, 1], [0, 1, -1], [0, -1, 1], [0, -1, -1],
  [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1]].map((d) => new THREE.Vector3(...d).normalize());
const PARITY = [new THREE.Vector3(0.3713, 0.8231, 0.4297).normalize(), new THREE.Vector3(-0.6127, 0.3391, -0.7139).normalize()];
const both = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
const ray = new THREE.Raycaster();

// 不算实体的：平面（墙面、地面、面单）、半透明的（视锥、高亮带）、隐藏的
function solid(o) {
  if (!o.isMesh || o.name === 'room-shell') return false;     // 房间外壳是容器，里面的东西当然都在它里面
  for (let p = o; p; p = p.parent) if (!p.visible || p.userData.noAudit) return false;   // 人形示意、接点击用的隐形球不算
  const t = o.geometry.type;
  if (t === 'PlaneGeometry' || t === 'ShapeGeometry' || t === 'BufferGeometry') return false;
  const m = Array.isArray(o.material) ? o.material[0] : o.material;
  return !(m.transparent && m.opacity < 0.9);
}
// 物件归属：env 下的每个子节点、货架的骨架、货架上的每个包裹（含叠在上面的小件），各算一个物件
function rootOf(o, twin) {
  let p = o;
  while (p.parent && p.parent !== twin.env && p.parent !== twin.world && p.parent.name !== 'structure' && p.parent.name !== 'parcels') p = p.parent;
  if (p.parent?.name === 'structure') return p.parent;
  return p;
}
function label(r) {
  if (r.userData?.code) return `包裹 ${r.userData.code}`;
  if (r.parent?.name === 'parcels') return '叠放的小件';
  if (r.name === 'structure') return `${r.parent.name} 骨架`;
  return r.name || r.geometry?.type || r.type;
}
// 楼梯、栏杆、平台是一个整体（立柱本来就埋在踏步里），它们之间不算穿模
const STRUCT = /^(flight|rail|landing)/;
// 表面取样：顶点，加上按边长细分的三角形内部点（细长的管子只靠顶点取不到中段）
function samples(mesh, step) {
  const g = mesh.geometry, pos = g.attributes.position, idx = g.index;
  const n = idx ? idx.count : pos.count, out = [];
  const v = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
  for (let i = 0; i < n; i += 3) {
    for (let k = 0; k < 3; k++) v[k].fromBufferAttribute(pos, idx ? idx.getX(i + k) : i + k).applyMatrix4(mesh.matrixWorld);
    const edge = Math.max(v[0].distanceTo(v[1]), v[1].distanceTo(v[2]), v[2].distanceTo(v[0]));
    const m = Math.min(30, Math.max(1, Math.ceil(edge / step)));
    for (let a = 0; a <= m; a++) for (let b = 0; b <= m - a; b++) {
      const c = m - a - b;
      out.push(new THREE.Vector3().addScaledVector(v[0], a / m).addScaledVector(v[1], b / m).addScaledVector(v[2], c / m));
    }
  }
  return out;
}
function hits(mesh, origin, dir) {
  ray.set(origin, dir);
  const keep = mesh.material;
  mesh.material = both;
  const list = ray.intersectObject(mesh, false);
  mesh.material = keep;
  const d = [];
  for (const h of list) if (!d.length || h.distance - d[d.length - 1] > 1e-5) d.push(h.distance);
  return d;
}
const inside = (mesh, p) => PARITY.every((dir) => hits(mesh, p, dir).length % 2 === 1);
// 陷进去多深：往各个方向量到表面的最近距离
function depth(mesh, p) {
  let best = Infinity;
  for (const dir of DIRS) { const d = hits(mesh, p, dir); if (d.length) best = Math.min(best, d[0]); }
  return best;
}

export function audit(twin, { tol = 0.006, step = 0.04 } = {}) {
  twin.world.updateMatrixWorld(true);
  const K = twin.world.scale.x;
  const parts = [];
  twin.world.traverse((o) => {
    if (!solid(o)) return;
    const root = rootOf(o, twin);
    parts.push({ mesh: o, root, box: new THREE.Box3().setFromObject(o), pts: null });
  });
  const found = new Map();
  const note = (a, b, d, p) => {
    const key = [label(a), label(b)].sort().join(' ↔ ');
    const cur = found.get(key);
    if (!cur || d > cur.depth) found.set(key, { 物件: key, 深度cm: +(d / K * 100).toFixed(1), depth: d, 位置: [p.x / K, p.y / K, p.z / K].map((n) => +n.toFixed(2)).join(', ') });
  };
  for (const A of parts) for (const B of parts) {
    if (A.root === B.root || !A.box.intersectsBox(B.box) || (STRUCT.test(A.root.name) && STRUCT.test(B.root.name))) continue;
    A.pts ??= samples(A.mesh, step * K);
    for (const p of A.pts) {
      if (!B.box.containsPoint(p) || !inside(B.mesh, p)) continue;
      const d = depth(B.mesh, p);
      if (d > tol * K) note(A.root, B.root, d, p);
    }
  }
  // 地面、右墙、后墙是单面的平面，按房间尺寸直接判断（左墙和斜顶是楼梯的实体，上面已经查过）
  const room = twin.config.room;
  if (room) for (const A of parts) {
    if (STRUCT.test(A.root.name) || A.root.name === 'window') continue;     // 窗本来就嵌在墙里
    A.pts ??= samples(A.mesh, step * K);
    for (const q of A.pts) {
      const p = q.clone().divideScalar(K);
      if (p.z > room.z1 || p.z < room.z0 - 0.5) continue;
      if (room.underStair && p.x < room.x0 - room.underStair.flightWidth + 1e-4) continue;     // 楼外的广场比室内低，不归室内地面管
      const walls = { 地面: -p.y, 右墙: p.x - room.x1, 后墙: p.x >= room.x0 && p.y < (room.underStair?.soffitY ?? room.height) ? room.z0 - p.z : -1,
        左墙: room.underStair ? -1 : room.x0 - p.x };       // 楼梯间那间的左墙是楼梯实体，上面已经查过
      for (const [name, over] of Object.entries(walls)) if (over > tol) note(A.root, { name }, over * K, q);
    }
  }
  return [...found.values()].sort((a, b) => b.depth - a.depth).map(({ depth: _, ...row }) => row);
}
