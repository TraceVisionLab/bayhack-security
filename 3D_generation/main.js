import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { scene as S, api as apiCfg } from './config.js';
const { room, shelfSpec, shelves, cameras } = S;
// 监控场景的长度是按 tileBase 大小的地砖算的；现场量到的地砖边长填在 tile，整个场景等比缩放
const K = S.tile && S.tileBase ? S.tile / S.tileBase : 1;
import { loadData, newestEventId, findParcel, query } from './data.js';
import { WALK, WAIT_AT, STEP_ASIDE, groupPeople, spansOf, shelfVerdict, autoOffset, clockFrom, timesOf, stateAt, blindProgress, gapStats, legsOf, timesOfLegs, legState, lateDepart, outAndBack } from './journey.js';
import * as tex from './textures.js';
// 数据来源：地址栏 ?source=api 只用后端，?source=replay 只用自带的回放；不写就先试后端，连不上或者还没有事件再用回放。
// ?event=事件号 直接定位到后端的一条事件。数据的结构见 data.js
let wantSource = ['api', 'replay'].includes(query.get('source')) ? query.get('source') : null;
let data = await loadData({ source: wantSource, eventId: query.get('event') });
let { sessions, feeds, presences, switches } = data;

const view = document.getElementById('view');
function createRenderer() {
  try {
    return new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  } catch (error) {
    if (window.self !== window.top) window.parent.postMessage({ type: 'twin:error', reason: 'webgl' }, location.origin);
    throw error;
  }
}
const renderer = createRenderer();
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
renderer.localClippingEnabled = true;
view.append(renderer.domElement);

const labelRenderer = new CSS2DRenderer();
labelRenderer.domElement.className = 'labels';
view.append(labelRenderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color('#eef1f5');
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.55;
const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 80);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.49;
// 场景里的东西都挂在 world 下面，缩放只改这一处
const world = new THREE.Group();
world.scale.setScalar(K);
scene.add(world);
const scaled = (p) => p.map((n) => n * K);

// 随机数固定种子，每次打开包裹位置一致
let seed = 7;
const rand = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
const pick = (list) => list[Math.floor(rand() * list.length)];
const between = ([a, b]) => a + rand() * (b - a);
const deg = THREE.MathUtils.degToRad;

// ---------- 白模 / 精模材质切换 ----------
// 每个网格记住自己的精模材质；白模用统一的浅灰陶土材质，保留镂空、透明等属性
const swappable = [];
const clayCache = new Map();
function clayFor(m) {
  if (!clayCache.has(m.uuid)) {
    clayCache.set(m.uuid, new THREE.MeshStandardMaterial({
      color: '#eceae6', roughness: 0.92, metalness: 0,
      alphaMap: m.alphaMap ?? null, alphaTest: m.alphaTest ?? 0, side: m.side,
      transparent: m.transparent, opacity: m.transparent ? Math.max(m.opacity, 0.85) : 1,
    }));
  }
  return clayCache.get(m.uuid);
}
function register(root) {
  root.traverse((o) => {
    if (!o.isMesh || o.userData.keep) return;
    o.castShadow = o.userData.noShadow ? false : true;
    o.receiveShadow = true;
    o.userData.fine = o.material;
    swappable.push(o);
  });
  return root;
}
function applyLook(look) {
  const swap = (m) => (look === 'clay' && m.visible !== false ? clayFor(m) : m);
  for (const o of swappable) {
    const f = o.userData.fine;
    o.material = Array.isArray(f) ? f.map(swap) : swap(f);
  }
}

// ---------- 灯光 ----------
scene.add(new THREE.HemisphereLight('#ffffff', '#b8b1a6', 0.9));
// 窗外来的光：从左墙斜射
const sun = new THREE.DirectionalLight('#fff3e2', 2.0);
sun.position.set(-5, 5.5, 2.5);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, { left: -4, right: 4, top: 4, bottom: -4, near: 0.5, far: 20 });
sun.shadow.bias = -0.0004;
sun.shadow.normalBias = 0.02;
scene.add(sun);
// 顶灯
const ceilingLight = new THREE.PointLight('#fff8ee', 6, 6, 1.6);
ceilingLight.position.set(...(room.lightAt ?? [-0.2, room.height - 0.15, -0.2]));
world.add(ceilingLight);

// ---------- 房间 ----------
const env = new THREE.Group();
world.add(env);
const W = room.x1 - room.x0, D = room.z1 - room.z0;
const hidden = new THREE.MeshBasicMaterial({ visible: false });

// 双跑楼梯间：第一跑在房间左边，从门厅往里直上；到里面的平台拐回来，第二跑压在房间上方往门厅那头上。
// 房间的顶棚就是第二跑的底板（后墙处最低，往门厅升高）；左墙是第一跑下面的墙，墙顶跟着踏步走。
// 楼门不在正面，在楼梯间的左外墙上、第一跑起步前面那一段。
const stair = room.underStair && (() => {
  const u = room.underStair, n = u.risers;
  const rise = u.landingY / n, going2 = rise / u.slope;   // 第二跑的坡度就是顶棚的坡度
  const upperY = u.landingY * 2;
  return {
    ...u, rise, going2, upperY, ceilY: upperY - u.slab,
    xL: room.x0 - u.flightWidth,             // 楼梯间左外墙
    xW: room.x0 + u.well,                    // 第二跑靠梯井的边
    zB: room.z0 - u.landingDepth,            // 平台后面的墙
    zF: room.z0 + (n - 1) * u.going1,        // 第一跑第一级
    zT: room.z0 + (n - 1) * going2,          // 第二跑最上一级
  };
})();
// 房间里某处的顶棚高度
const soffitAt = (z) => (!stair ? room.height : z <= stair.zT ? stair.soffitY + (z - room.z0) * stair.slope : stair.ceilY);
const V = (x, y, z) => new THREE.Vector3(x, y, z);
// 门外：平台和室内地面一样高，台阶沿平台朝外的三边一级级下到广场
const porch = stair && room.outside?.steps ? (() => {
  const { platform: pf, steps: st } = room.outside;
  // 这一点在平台边沿之外多远，平台上是负数
  const beyond = (x, z) => Math.max(stair.xL - pf.depth - x, pf.z0 - z, z - pf.z1);
  return { ...pf, ...st, drop: st.risers * st.rise, beyond };
})() : null;
// 人走到这里时脚的高度：沿踏步边连成的斜线，上下台阶不一顿一顿。地上画的路线也贴着这条线，不会埋进踏步里
const walkAt = (x, z) => (!porch || x >= stair.xL ? 0 : -porch.rise * Math.min(porch.risers, Math.max(0, porch.beyond(x, z) / porch.going)));

// 竖直墙面，只有朝里的一面可见，从外面看总览时不挡视线。
// pts 是沿墙的 (h, y) 轮廓，用世界坐标：朝 ±z 的墙 h 取 x，朝 ±x 的墙 h 取 z
function wallFace(pts, at, facing, mat) {
  const flip = facing === '-z' || facing === '+x';
  const shape = new THREE.Shape(pts.map(([h, y]) => new THREE.Vector2(flip ? -h : h, y)));
  const m = new THREE.Mesh(new THREE.ShapeGeometry(shape), mat);
  m.rotation.y = { '+z': 0, '-z': Math.PI, '+x': Math.PI / 2, '-x': -Math.PI / 2 }[facing];
  if (facing.endsWith('z')) m.position.z = at; else m.position.x = at;
  m.userData.noShadow = true;
  return m;
}
// 侧面轮廓（z–y 平面）沿 x 拉出宽度：xr 是靠右的边，往左拉 width。材质 0 是两个侧面，材质 1 是踏面、踢面和底面
function extrudeSide(pts, xr, width, mats) {
  const shape = new THREE.Shape(pts.map(([z, y]) => new THREE.Vector2(z, y)));
  const m = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: width, bevelEnabled: false }), mats);
  m.rotation.y = -Math.PI / 2;
  m.position.x = xr;
  return m;
}
function tube(a, b, radius, mat) {
  const d = new THREE.Vector3().subVectors(b, a);
  const m = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, d.length(), 10), mat);
  m.position.addVectors(a, b).multiplyScalar(0.5);
  m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize());
  return m;
}
// 不锈钢栏杆：踏步前缘线上方 0.9 m 一根扶手，下面三根平行横杆，隔几级一根立柱
function flightRail(x, zA, yA, zB, yB, drop) {
  const g = new THREE.Group(), rail = steelRail();
  g.add(tube(V(x, yA + 0.9, zA), V(x, yB + 0.9, zB), 0.025, rail));
  for (const dy of [0.2, 0.43, 0.66]) g.add(tube(V(x, yA + dy, zA), V(x, yB + dy, zB), 0.011, rail));
  for (let i = 0; i < 5; i++) {
    const t = i / 4, z = zA + (zB - zA) * t, y = yA + (yB - yA) * t;
    g.add(tube(V(x, y - drop, z), V(x, y + 0.9, z), 0.016, rail));
  }
  return g;
}

function buildUnderStair() {
  const { landingY: LY, soffitY: sB, risers: n, rise: r, going1: g1, going2: g2, upperY, ceilY, xL, xW, zB, zF, zT } = stair;
  const { x0, x1, z0, z1 } = room;
  const T = S.tileBase ?? 0.6;
  const paint = new THREE.MeshStandardMaterial({ map: tex.wallTexture([1, 1]), roughness: 0.95 });
  const ceilPaint = new THREE.MeshStandardMaterial({ color: '#d9d7d2', roughness: 0.95 });
  const stepMat = new THREE.MeshStandardMaterial({ map: tex.floorTexture([1.5, 1.5]), color: '#d6d1c8', roughness: 0.7 });
  const frac = (v) => ((v % 1) + 1) % 1;

  // 地面：楼梯间和门厅通铺地砖，砖缝按视频里量到的位置对齐
  const fw = x1 - xL, fd = z1 - z0;
  const tile = tex.tileTexture([fw / T, fd / T]);
  const [jx, jz] = S.tileJoint ?? [xL, z1];
  tile.offset.set(frac(-(jx - xL) / T), frac(-(z1 - jz) / T));
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(fw, fd), new THREE.MeshStandardMaterial({ map: tile, roughness: 0.35 }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.set((xL + x1) / 2, 0, (z0 + z1) / 2);
  floor.userData.noShadow = true;
  env.add(floor);

  // 房间后墙：上沿是第二跑的底板；梯井那一条一直到平台边
  env.add(wallFace([[x0, 0], [x1, 0], [x1, sB], [xW, sB], [xW, LY], [x0, LY]], z0, '+z', paint));
  // 右墙：下半截在房间和门厅里，上沿跟着斜顶；上半截在第二跑上方
  const sT = soffitAt(zT);
  env.add(wallFace([[z0, 0], [z1, 0], [z1, ceilY], [zT, ceilY], [zT, sT], [z0, sB]], x1, '-x', paint));
  env.add(wallFace([[zB, LY], [z0, LY], [zT, upperY - r], [zT, upperY], [zB, upperY]], x1, '-x', paint));
  // 楼梯间左外墙（楼门开在它靠前的一段上，第一跑起步的前面）、平台后面的墙、门厅正面的墙（实墙）
  const e = stair.entrance;
  env.add(wallFace([[zB, 0], [e.z0, 0], [e.z0, e.height], [e.z1, e.height], [e.z1, 0], [z1, 0], [z1, upperY], [zB, upperY]], xL, '+x', paint));
  env.add(wallFace([[xL, 0], [x1, 0], [x1, upperY], [xL, upperY]], zB, '+z', paint));
  env.add(wallFace([[xL, 0], [x1, 0], [x1, ceilY], [xL, ceilY]], z1, '-z', paint));
  // 门厅上方是二层楼板，只画底面
  const ceil = new THREE.Mesh(new THREE.PlaneGeometry(fw, z1 - zT), ceilPaint);
  ceil.rotation.x = Math.PI / 2;
  ceil.position.set((xL + x1) / 2, ceilY, (zT + z1) / 2);
  ceil.userData.noShadow = true;
  env.add(ceil);

  // 第一跑：实心，靠房间的侧面就是房间的左墙
  const p1 = [[zF, 0]];
  for (let k = 0; k < n; k++) {
    p1.push([zF - k * g1, (k + 1) * r]);
    if (k < n - 1) p1.push([zF - (k + 1) * g1, (k + 1) * r]);
  }
  p1.push([z0, 0]);
  const flight1 = extrudeSide(p1, x0, stair.flightWidth, [paint, stepMat]);
  flight1.name = 'flight1';
  env.add(flight1);
  // 第二跑：从平台往门厅那头上，底面就是房间的斜顶
  const p2 = [[z0, sB], [z0, LY]];
  for (let k = 0; k < n; k++) {
    p2.push([z0 + k * g2, LY + (k + 1) * r]);
    if (k < n - 1) p2.push([z0 + (k + 1) * g2, LY + (k + 1) * r]);
  }
  p2.push([zT, sT]);
  const flight2 = extrudeSide(p2, x1, x1 - xW, [paint, stepMat]);
  flight2.name = 'flight2';
  env.add(flight2);
  // 斜顶刷白：贴在第二跑底面下面一点，只朝下可见
  const soffit = new THREE.Mesh(new THREE.PlaneGeometry(x1 - xW, Math.hypot(zT - z0, sT - sB)), ceilPaint);
  soffit.rotation.x = Math.PI / 2 - Math.atan(stair.slope);
  soffit.position.set((xW + x1) / 2, (sB + sT) / 2 - 0.004, (z0 + zT) / 2);
  soffit.userData.noShadow = true;
  env.add(soffit);

  // 拐角平台：两跑在这里接上
  const landing = new THREE.Mesh(new THREE.BoxGeometry(x1 - xL, stair.slab, z0 - zB), stepMat);
  landing.position.set((xL + x1) / 2, LY - stair.slab / 2, (zB + z0) / 2);
  const landingGroup = new THREE.Group();
  landingGroup.name = 'landing';
  landingGroup.add(landing);
  env.add(landingGroup);
  // 平台的红色踢脚和梯井处的红色板边，平台后墙上的窗
  const redMat = new THREE.MeshStandardMaterial({ color: '#8f2f2a', roughness: 0.6 });
  const skirt = new THREE.Mesh(new THREE.BoxGeometry(x1 - xL, 0.09, 0.02), redMat);
  skirt.position.set((xL + x1) / 2, LY + 0.045, zB + 0.012);
  const edge = new THREE.Mesh(new THREE.BoxGeometry(stair.well, 0.09, 0.016), redMat);
  edge.position.set((x0 + xW) / 2, LY - 0.045, z0 + 0.009);
  const win = new THREE.Mesh(new THREE.PlaneGeometry(1.7, 1.25), new THREE.MeshStandardMaterial({ color: '#eef4fb', emissive: '#dce9f8', emissiveIntensity: 0.9, roughness: 0.2 }));
  win.position.set((xL + x1) / 2, LY + 1.55, zB + 0.012);
  win.userData.noShadow = true;
  const frameMat = new THREE.MeshStandardMaterial({ color: '#4a4f55', roughness: 0.4, metalness: 0.5 });
  const winBar = new THREE.Mesh(new THREE.BoxGeometry(0.04, 1.25, 0.03), frameMat);
  winBar.position.set((xL + x1) / 2, LY + 1.55, zB + 0.02);
  landingGroup.add(skirt, edge, win, winBar);

  // 左墙靠里的小白门（通到第一跑下面）
  const c = stair.closet;
  if (c) {
    const leaf = new THREE.Mesh(new THREE.BoxGeometry(0.03, c.height, c.z1 - c.z0), new THREE.MeshStandardMaterial({ color: '#f2f1ed', roughness: 0.55 }));
    leaf.position.set(x0 + 0.015, c.height / 2, (c.z0 + c.z1) / 2);
    const knob = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.1, 0.02), frameMat);
    knob.position.set(x0 + 0.04, c.height * 0.55, c.z1 - 0.06);
    const closet = new THREE.Group();
    closet.name = 'closet';
    closet.add(leaf, knob);
    env.add(closet);
  }

  // 栏杆：第一跑立在靠房间的边上，到平台拐个弯接第二跑
  const rx1 = x0 - 0.06, rx2 = xW + 0.06, top = LY + 0.9, rail = steelRail();
  const rail1 = flightRail(rx1, zF, r, z0, LY, r), rail2 = flightRail(rx2, z0, LY + r, zT, upperY, r);
  rail1.name = 'rail1';
  rail2.name = 'rail2';
  env.add(rail1, rail2);
  const railTurn = new THREE.Group();
  railTurn.name = 'rail-turn';
  railTurn.add(tube(V(rx1, top, z0), V(rx1, top, z0 - 0.14), 0.025, rail), tube(V(rx1, top, z0 - 0.14), V(rx2, top, z0 - 0.14), 0.025, rail), tube(V(rx2, top, z0 - 0.14), V(rx2, top + r, z0), 0.025, rail));
  env.add(railTurn);

  // 楼门：门洞四周一圈门框，做成有厚度的，从外面看总览时靠它认出门在哪
  const fwd = 0.07, entrance = new THREE.Group();
  entrance.name = 'entrance';
  for (const z of [e.z0 - fwd / 2, e.z1 + fwd / 2]) {
    const jamb = new THREE.Mesh(new THREE.BoxGeometry(0.12, e.height + fwd, fwd), frameMat);
    jamb.position.set(xL, (e.height + fwd) / 2, z);
    entrance.add(jamb);
  }
  const lintel = new THREE.Mesh(new THREE.BoxGeometry(0.12, fwd, e.z1 - e.z0), frameMat);
  lintel.position.set(xL, e.height + fwd / 2, (e.z0 + e.z1) / 2);
  entrance.add(lintel);
  env.add(entrance);
  // 门外是楼左侧的广场，比室内低三级台阶：门口一块平台，台阶沿平台朝外的三边下到广场。门口摄像头装在门边，贴着墙斜着朝外拍
  if (porch) {
    const o = room.outside, { drop, rise, going, risers } = porch;
    const [gz0, gz1] = o.z, gd = o.depth;
    const out = new THREE.Mesh(new THREE.PlaneGeometry(gd, gz1 - gz0), new THREE.MeshStandardMaterial({ map: tex.floorTexture([gd / 1.5, (gz1 - gz0) / 1.5]), roughness: 0.85 }));
    out.rotation.x = -Math.PI / 2;
    out.position.set(xL - gd / 2, -drop, (gz0 + gz1) / 2);
    out.userData.noShadow = true;
    // 楼的墙脚：广场比室内低，外墙下面露出来的那一截
    const base = new THREE.Mesh(new THREE.PlaneGeometry(z1 - zB, drop), new THREE.MeshStandardMaterial({ color: '#b5b0a6', roughness: 0.9 }));
    base.rotation.y = -Math.PI / 2;
    base.position.set(xL, -drop / 2, (zB + z1) / 2);
    base.userData.noShadow = true;
    // 雨棚只画底面，从上面看不挡视线
    const cp = o.canopy;
    const canopy = new THREE.Mesh(new THREE.PlaneGeometry(cp.out, cp.z[1] - cp.z[0]), ceilPaint);
    canopy.rotation.x = Math.PI / 2;
    canopy.position.set(xL - cp.out / 2, cp.height, (cp.z[0] + cp.z[1]) / 2);
    canopy.userData.noShadow = true;
    env.add(out, base, canopy);
    // 平台和台阶：一层层往下叠，每往下一层，朝外的三边各多出一个踏面
    const steps = new THREE.Group();
    steps.name = 'porch';
    const stone = new THREE.MeshStandardMaterial({ color: '#cbc6bc', roughness: 0.85 });
    const yellow = new THREE.MeshStandardMaterial({ color: '#e8b923', roughness: 0.7 });
    for (let i = 0; i < risers; i++) {
      const w = porch.depth + i * going, len = porch.z1 - porch.z0 + 2 * i * going;
      const slab = new THREE.Mesh(new THREE.BoxGeometry(w, rise, len), stone);
      slab.position.set(xL - w / 2, -(i + 0.5) * rise, (porch.z0 + porch.z1) / 2);
      steps.add(slab);
      // 下面两级的踏步边刷了黄漆
      if (i && porch.paint) {
        const [p0, p1] = porch.paint;
        const line = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.004, p1 - p0), yellow);
        line.position.set(xL - w + 0.04, -i * rise + 0.002, (p0 + p1) / 2);
        line.userData.noShadow = true;
        steps.add(line);
      }
    }
    env.add(steps);
    const coneMat = new THREE.MeshStandardMaterial({ color: '#f0562a', roughness: 0.6 });
    const bandMat = new THREE.MeshStandardMaterial({ color: '#f4f4f0', roughness: 0.5 });
    for (const [dx, z] of o.cones ?? []) {
      const cone = new THREE.Mesh(new THREE.ConeGeometry(0.12, 0.5, 16), coneMat);
      cone.position.set(xL - dx, 0.25 - drop, z);
      const band = new THREE.Mesh(new THREE.CylinderGeometry(0.042, 0.058, 0.07, 16, 1, true), bandMat);
      band.position.set(xL - dx, 0.3 - drop, z);
      const marker = new THREE.Group();
      marker.name = 'cone';
      marker.add(cone, band);
      env.add(marker);
    }
  }
}
function steelRail() {
  return new THREE.MeshStandardMaterial({ color: '#d5d8d9', roughness: 0.25, metalness: 0.9 });
}
if (room.underStair) buildUnderStair();

// ---------- 货架 ----------
const steel = new THREE.MeshStandardMaterial({ color: '#c6cbc9', roughness: 0.45, metalness: 0.45 });
const perforated = steel.clone();
perforated.alphaMap = tex.slotAlpha(shelfSpec.height);
perforated.alphaTest = 0.5;
perforated.side = THREE.DoubleSide;
const stainless = new THREE.MeshStandardMaterial({ color: '#d9dcdc', roughness: 0.28, metalness: 0.85 });
const panelMat = new THREE.MeshStandardMaterial({ color: '#d0d4d2', roughness: 0.5, metalness: 0.3 });
const ribMat = new THREE.MeshStandardMaterial({ color: '#b9bebc', roughness: 0.4, metalness: 0.45 });
const noticeMat = new THREE.MeshStandardMaterial({ map: tex.noticeTexture(), roughness: 0.9 });
const tapeMat = new THREE.MeshStandardMaterial({ color: '#ffffff', transparent: true, opacity: 0.35, roughness: 0.2 });

const pickables = [];
const layerBands = new Map();
const parcels = [];

function buildShelf(cfg) {
  const { length: L, depth: Dp, height: Hs, levels, upright: u, beam: b } = shelfSpec;
  const g = new THREE.Group();
  g.name = `shelf-${cfg.id}`;
  const structure = new THREE.Group();
  structure.name = 'structure';
  g.add(structure);
  const tube = shelfSpec.style === 'tube';
  // 不锈钢方管立柱，带调节脚
  if (tube) for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    const post = new THREE.Mesh(new THREE.BoxGeometry(u, Hs, u), stainless);
    post.position.set(sx * (L / 2 - u / 2), Hs / 2 + 0.03, sz * (Dp / 2 - u / 2));
    const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.018, 0.03, 12), ribMat);
    foot.position.set(post.position.x, 0.015, post.position.z);
    structure.add(post, foot);
  }
  // 角钢立柱：两片薄板拼成 L 形，带冲孔；底部垫脚
  if (!tube) for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    const post = new THREE.Group();
    const a = new THREE.Mesh(new THREE.BoxGeometry(u, Hs, 0.0025), perforated);
    a.position.set(0, Hs / 2, 0);
    const c = new THREE.Mesh(new THREE.BoxGeometry(0.0025, Hs, u), perforated);
    c.position.set(-sx * u / 2, Hs / 2, -sz * u / 2);
    const foot = new THREE.Mesh(new THREE.BoxGeometry(u + 0.01, 0.006, u + 0.01), ribMat);
    foot.position.set(-sx * 0.005, 0.003, -sz * u / 2);     // 垫脚垫在 L 形立柱的正下方，不往货架外面多伸
    post.add(a, c, foot);
    post.position.set(sx * (L / 2 - u / 2), 0, sz * (Dp / 2));
    structure.add(post);
  }
  levels.forEach((top, i) => {
    if (tube) {
      // 方管框 + 纵向条形层板（监控画面里能看到一根根亮条）
      for (const sz of [-1, 1]) {
        const rail = new THREE.Mesh(new THREE.BoxGeometry(L, b, u), stainless);
        rail.position.set(0, top - b / 2, sz * (Dp / 2 - u / 2));
        structure.add(rail);
      }
      for (const sx of [-1, 1]) {
        const end = new THREE.Mesh(new THREE.BoxGeometry(u, b, Dp), stainless);
        end.position.set(sx * (L / 2 - u / 2), top - b / 2, 0);
        structure.add(end);
      }
      const slats = Math.round((Dp - 2 * u) / 0.045);
      for (let k = 0; k < slats; k++) {
        const slat = new THREE.Mesh(new THREE.BoxGeometry(L - 2 * u, 0.012, 0.03), stainless);
        slat.position.set(0, top - 0.006, -Dp / 2 + u + 0.0225 + k * ((Dp - 2 * u - 0.045) / Math.max(1, slats - 1)));
        structure.add(slat);
      }
    } else {
    for (const sz of [-1, 1]) {
      const beam = new THREE.Mesh(new THREE.BoxGeometry(L, b, 0.028), steel);
      beam.position.set(0, top - b / 2, sz * (Dp / 2 - 0.014));
      structure.add(beam);
      // 横梁正面三道压筋（照片里的横纹）
      for (const dy of [-0.014, 0, 0.014]) {
        const rib = new THREE.Mesh(new THREE.BoxGeometry(L - 0.03, 0.006, 0.005), ribMat);
        rib.position.set(0, top - b / 2 + dy, sz * (Dp / 2 + 0.001));
        structure.add(rib);
      }
      // 横梁端部挂片
      for (const sx of [-1, 1]) {
        const plate = new THREE.Mesh(new THREE.BoxGeometry(0.004, 0.09, 0.05), steel);
        plate.position.set(sx * (L / 2 - u - 0.003), top - 0.04, sz * (Dp / 2 - 0.03));
        structure.add(plate);
      }
    }
    const panel = new THREE.Mesh(new THREE.BoxGeometry(L - 0.02, 0.008, Dp - 0.03), panelMat);
    panel.position.y = top - 0.004;
    structure.add(panel);
    // 层板下的加强筋
    for (const dz of [-0.15, 0.15]) {
      const r = new THREE.Mesh(new THREE.BoxGeometry(L - 0.06, 0.025, 0.012), ribMat);
      r.position.set(0, top - 0.02, dz);
      structure.add(r);
    }
    }

    // 层的高亮带（默认隐藏，不参与白模/精模切换）
    const nextTop = levels[i + 1] ?? Math.min(top + 0.45, Hs + 0.4);
    const bandH = Math.max(0.12, nextTop - top - b);
    const band = new THREE.Mesh(
      new THREE.BoxGeometry(L + 0.02, bandH, Dp + 0.02),
      new THREE.MeshBasicMaterial({ color: '#2f6fed', transparent: true, opacity: 0.16, depthWrite: false }),
    );
    band.position.y = top + bandH / 2;
    band.visible = false;
    band.userData.keep = true;
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(band.geometry), new THREE.LineBasicMaterial({ color: '#f97316' }));
    edges.userData.keep = true;
    band.add(edges);
    g.add(band);
    layerBands.set(`${cfg.id}-${i + 1}`, band);

    fillLevel(g, cfg.id, i + 1, top, i === levels.length - 1 ? 0.46 : Math.min(bandH - 0.04, 0.42));
  });
  // 最上层前梁贴的告示纸，用透明胶带固定（角钢货架才有）
  if (!tube) {
  const notice = new THREE.Mesh(new THREE.PlaneGeometry(0.72, 0.09), noticeMat);
  notice.position.set(-L / 2 + 0.42, levels.at(-1) - b / 2, Dp / 2 + 0.005);
  structure.add(notice);
  for (const dx of [-0.38, 0.38]) {
    const t = new THREE.Mesh(new THREE.PlaneGeometry(0.06, 0.1), tapeMat);
    t.position.set(-L / 2 + 0.42 + dx, levels.at(-1) - b / 2, Dp / 2 + 0.006);
    structure.add(t);
  }
  }

  g.position.set(cfg.x, 0, cfg.z);
  g.rotation.y = deg(cfg.rotation);
  world.add(g);
  register(structure);
  return g;
}

// ---------- 包裹 ----------
const kraftMats = Array.from({ length: 8 }, (_, i) => new THREE.MeshStandardMaterial({ map: tex.kraftTexture(i), roughness: 0.88 }));
// 现场的纸箱没有印字胶带，只用素面和透明胶带两种
const plainKraft = [1, 2, 4, 5, 7];
const labelMats = Array.from({ length: 10 }, (_, i) => new THREE.MeshStandardMaterial({ map: tex.labelTexture(i), roughness: 0.8 }));
const wrinkle = tex.wrinkleRoughness();
const kinds = {
  box: { w: [0.18, 0.42], d: [0.15, 0.36], h: [0.08, 0.3] },
  black: { w: [0.28, 0.5], d: [0.22, 0.38], h: [0.08, 0.2], soft: true, color: '#1a1b1e', rough: 0.35, clear: 0.5 },
  white: { w: [0.2, 0.4], d: [0.18, 0.32], h: [0.04, 0.1], soft: true, color: '#ecebe6', rough: 0.55, clear: 0.2 },
  grey: { w: [0.22, 0.4], d: [0.18, 0.3], h: [0.05, 0.12], soft: true, color: '#b9bbbd', rough: 0.5, clear: 0.2 },
  pink: { w: [0.2, 0.34], d: [0.16, 0.26], h: [0.06, 0.14], soft: true, color: '#e8517c', rough: 0.45, clear: 0.3 },
  blue: { w: [0.22, 0.36], d: [0.16, 0.26], h: [0.06, 0.12], soft: true, color: '#8fb8de', rough: 0.45, clear: 0.3 },
  green: { w: [0.12, 0.2], d: [0.22, 0.3], h: [0.08, 0.12], color: '#2f9a58', rough: 0.6 },
  envelope: { w: [0.2, 0.32], d: [0.16, 0.26], h: [0.015, 0.035], soft: true, color: '#e6e6e2', rough: 0.6, clear: 0.1 },
  yellow: { w: [0.14, 0.22], d: [0.1, 0.16], h: [0.04, 0.07], color: '#f0b323', rough: 0.5 },
  led: { w: [0.3, 0.4], d: [0.2, 0.28], h: [0.18, 0.24], color: '#b5875a', rough: 0.85 },
  bigbox: { w: [0.3, 0.38], d: [0.3, 0.38], h: [0.27, 0.34] },
  whitebox: { w: [0.28, 0.32], d: [0.26, 0.3], h: [0.36, 0.4], color: '#f1f0ec', rough: 0.8 },
  bluebox: { w: [0.26, 0.32], d: [0.2, 0.26], h: [0.05, 0.07], color: '#2f5fb0', rough: 0.6 },
};
// 每层的品类比例，照各自的视频画面定（config.js）
const levelMix = S.levelMix;

function softGeometry(w, h, d) {
  const geo = new THREE.BoxGeometry(w, h, d, 8, 4, 8);
  const p = geo.attributes.position;
  const ph = rand() * 10;
  const amp = Math.min(0.012, h * 0.3);            // 褶皱深浅跟着厚度走：薄信封的褶皱不能比它自己还厚，否则顶面会翻到底面下面
  for (let i = 0; i < p.count; i++) {
    let x = p.getX(i), y = p.getY(i), z = p.getZ(i);
    const ny = y / (h / 2);
    const bulge = 1 - 0.22 * ny * ny;              // 袋子中间鼓、上下收
    x *= 0.9 + 0.1 * bulge; z *= 0.9 + 0.1 * bulge;
    const n = Math.sin(x * 23 + ph) * Math.cos(z * 19 - ph) * amp;  // 褶皱
    y += (y > 0 ? n * 1.4 : 0) - (y > 0 ? 0.25 * h * (Math.abs(x) / w + Math.abs(z) / d) * 0.5 : 0);
    p.setXYZ(i, x + n * 0.5, y, z + n * 0.5);
  }
  geo.computeVertexNormals();
  return geo;
}

function makeParcel(kindName, maxH, size) {
  const k = kinds[kindName];
  const w = size?.[0] ?? between(k.w), d = size?.[2] ?? between(k.d), h = size?.[1] ?? Math.min(between(k.h), maxH);
  let mesh;
  if (k.soft) {
    const mat = new THREE.MeshPhysicalMaterial({ color: k.color, roughness: k.rough, roughnessMap: wrinkle, clearcoat: k.clear, clearcoatRoughness: 0.4 });
    mesh = new THREE.Mesh(softGeometry(w, h, d), mat);
  } else if (k.color) {
    mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color: k.color, roughness: k.rough }));
  } else {
    // 纸箱：普通件和大件都用牛皮纸贴图
    mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), kraftMats[plainKraft[Math.floor(rand() * plainKraft.length)]].clone());
  }
  // 面单贴在顶面，略随机偏转
  if (rand() < (kindName === 'envelope' ? 0.7 : 0.9)) {
    const lw = Math.min(w * 0.6, 0.1), ld = Math.min(d * 0.55, 0.15);
    const label = new THREE.Mesh(new THREE.PlaneGeometry(lw, ld), labelMats[Math.floor(rand() * labelMats.length)]);
    label.rotation.x = -Math.PI / 2;
    label.rotation.z = (rand() - 0.5) * 0.4;
    label.position.set((rand() - 0.5) * (w - lw) * 0.6, h / 2 + 0.002 - (k.soft ? h * 0.08 : 0), (rand() - 0.5) * (d - ld) * 0.6);
    mesh.add(label);
  }
  return { mesh, w, d, h };
}

// 包裹顶面的实际高度（相对包裹中心）：软包有褶皱，最高处比名义高度高一点
function topOf(mesh) {
  mesh.geometry.computeBoundingBox();
  return mesh.geometry.boundingBox.max.y;
}
let serial = 0;
function fillLevel(group, shelfId, level, top, maxH) {
  const L = shelfSpec.length - 0.1;
  let x = -L / 2;
  let slot = 0;
  const parcelsGroup = new THREE.Group();
  parcelsGroup.name = 'parcels';
  group.add(parcelsGroup);
  const add = (p) => {
    slot += 1;
    serial += 1;
    const code = `${shelfId}-${level}-${String(slot).padStart(2, '0')}`;
    Object.assign(p.mesh.userData, {
      code, shelfId, level,
      tracking: `${pick(['SF', 'YT', 'ZTO', 'JD', 'YD'])}${String(1e11 + Math.floor(rand() * 9e11)).slice(0, 12)}`,
      pickup: `${shelfId}${level}-${String(1000 + serial * 37 % 9000)}`,
      size: `${Math.round(p.w * K * 100)}×${Math.round(p.d * K * 100)}×${Math.round(p.h * K * 100)} cm`,
    });
    parcelsGroup.add(p.mesh);
    pickables.push(p.mesh);
    parcels.push(p.mesh);
  };
  // 这一层在配置里逐件写了位置：照着摆，不再随机填
  const placed = S.placed?.[level];
  if (placed) {
    const cfg = shelves.find((s) => s.id === shelfId), th = deg(cfg.rotation), c = Math.cos(th), sn = Math.sin(th);
    for (const it of placed) {
      const p = makeParcel(it.kind, maxH, it.size);
      const dx = it.at[0] - cfg.x, dz = it.at[1] - cfg.z;     // 场景坐标换成货架自己的坐标
      p.mesh.position.set(c * dx - sn * dz, top + p.h / 2, sn * dx + c * dz);
      p.mesh.rotation.y = deg(it.rot ?? 0) - th;
      add(p);
    }
    register(parcelsGroup);
    return;
  }
  while (x < L / 2 - 0.12) {
    if (rand() < 0.1) { x += 0.1 + rand() * 0.18; continue; }
    const p = makeParcel(pick(levelMix[level]), maxH);
    if (x + p.w > L / 2) break;
    p.mesh.position.set(x + p.w / 2, top + p.h / 2, (rand() - 0.5) * (shelfSpec.depth - p.d - 0.06));
    p.mesh.rotation.y = (rand() - 0.5) * 0.3;
    add(p);
    // 小件偶尔叠一个
    if (p.h < 0.12 && rand() < 0.6 && level < 4) {
      const q = makeParcel(pick(['envelope', 'envelope', 'yellow']), 0.1);
      let ry = rand() * 0.6;
      const fits = (r) => {
        const hx = (q.w * Math.cos(r) + q.d * Math.sin(r)) / 2, hz = (q.w * Math.sin(r) + q.d * Math.cos(r)) / 2;
        return hx <= p.w / 2 + 0.012 && Math.abs(p.mesh.position.z) + hz <= shelfSpec.depth / 2 - 0.01;
      };
      if (!fits(ry)) ry = 0;
      if (fits(ry)) {
        q.mesh.position.set(p.mesh.position.x, top + p.h / 2 + topOf(p.mesh) + q.h / 2 + 0.002, p.mesh.position.z);
        q.mesh.rotation.y = ry;
        parcelsGroup.add(q.mesh);
      }
    }
    x += p.w + 0.015 + rand() * 0.05;
  }
  register(parcelsGroup);
}

const shelfGroups = shelves.map(buildShelf);

// 监控画面里的杂物：按现场视频逐件摆放
// 贴墙的物件离墙面多远：有踢脚线的房间让出踢脚线的厚度，楼梯间这间没有踢脚线，直接贴墙
const wallGap = room.underStair ? 0.001 : 0.012;
const backZ = room.z0 + wallGap;
const rightX = room.x1 - wallGap;
const plastic = (color, rough = 0.5) => new THREE.MeshStandardMaterial({ color, roughness: rough });
const steelMat = new THREE.MeshStandardMaterial({ color: '#c9cdce', roughness: 0.3, metalness: 0.85 });
// 贴在右墙上：组内 x 朝墙外法线反方向（-x），z 沿墙
function onRightWall(g, z) {
  g.rotation.y = -Math.PI / 2;
  g.position.set(rightX, 0, z);
}
function buildItem(it) {
  const g = new THREE.Group();
  g.name = it.type;
  if (it.type === 'door') {
    // 组内坐标：x 沿墙、+z 朝房间
    // 门是平贴在墙上的：门框出墙 2 mm、门扇 3 mm，货架背面离墙 5 mm，互不相碰
    const [mL, mR] = it.frame ?? [0.04, 0.04];     // 门框两侧露出的宽度；一侧紧挨柱子时写 0
    const frame = new THREE.Mesh(new THREE.BoxGeometry(it.width + mL + mR, it.height + 0.04, 0.002), plastic('#8d9295', 0.45));
    frame.position.set((mR - mL) / 2, (it.height + 0.04) / 2, 0.001);
    const leaf = new THREE.Mesh(new THREE.BoxGeometry(it.width, it.height, 0.003), new THREE.MeshStandardMaterial({ color: '#9ea4a8', roughness: 0.4, metalness: 0.55 }));
    leaf.position.set(0, it.height / 2, 0.0015);
    // 门顶靠里的黑盒（闭门器）
    const slot = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.09, 0.04), plastic('#1c1c1c'));
    slot.position.set(-it.width / 2 + 0.185, it.height * 0.945, 0.023);
    const handle = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.14, 0.03), plastic('#3a3d40', 0.3));
    handle.position.set(-it.width / 2 + 0.08, 1.0, 0.018);
    g.add(frame, leaf, slot, handle);
    onRightWall(g, it.z);
  } else if (it.type === 'sign') {
    const sign = new THREE.Mesh(new THREE.PlaneGeometry(0.22, 0.3), new THREE.MeshStandardMaterial({ map: tex.signTexture(it.text, it.icon), roughness: 0.6 }));
    sign.position.set(0, it.y, (it.off ?? 0) + 0.006);
    sign.userData.noShadow = true;
    g.add(sign);
    onRightWall(g, it.z);
  } else if (it.type === 'column') {
    // 右墙上的灰色柱子，从地面到斜顶
    const h = soffitAt(it.z - it.width / 2);
    const col = new THREE.Mesh(new THREE.BoxGeometry(it.width, h, 0.03), plastic('#8b9299', 0.8));
    col.position.set(0, h / 2, 0.015);
    g.add(col);
    onRightWall(g, it.z);
  } else if (it.type === 'socket') {
    const plate = new THREE.Mesh(new THREE.BoxGeometry(0.086, 0.086, 0.012), plastic('#f4f4f0', 0.4));
    plate.position.set(0, it.y, 0.006);
    g.add(plate);
    onRightWall(g, it.z);
  } else if (it.type === 'ledbox') {
    // 货架里端后面的纸箱，正面印着 LED
    const box = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.3, 0.3), kraftMats[2]);
    box.position.y = 0.15;
    const text = new THREE.Mesh(new THREE.PlaneGeometry(0.2, 0.0875), new THREE.MeshStandardMaterial({ map: tex.textTexture('LED'), transparent: true, roughness: 0.9 }));
    text.position.set(0, 0.11, 0.1515);
    text.userData.noShadow = true;
    g.add(box, text);
    g.position.set(it.x, 0, it.z);
  } else if (it.type === 'lamp') {
    // 圆形吸顶灯，吸在斜顶上紧挨后墙；电线顺着后墙垂下来
    const lamp = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.16, 0.06, 28), new THREE.MeshStandardMaterial({ color: '#d8dadb', roughness: 0.35, emissive: '#fff6e0', emissiveIntensity: 0.35 }));
    lamp.rotation.x = -Math.atan(stair?.slope ?? 0);
    lamp.position.set(it.x, soffitAt(it.z) - 0.035, it.z);
    const wire = new THREE.Mesh(new THREE.CylinderGeometry(0.004, 0.004, 0.75, 6), plastic('#8a8f93'));
    wire.position.set(it.x + 0.05, soffitAt(room.z0) - 0.4, backZ + 0.01);
    g.add(lamp, wire);
  } else if (it.type === 'dustpan') {
    const pan = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.3, 0.05), plastic('#2f8a4a', 0.5));
    pan.position.set(it.x, it.y, backZ + 0.03);
    const hanger = new THREE.Mesh(new THREE.TorusGeometry(0.06, 0.006, 6, 20), plastic('#5b5bd6', 0.4));
    hanger.position.set(it.x + 0.2, it.y + 0.02, backZ + 0.02);
    g.add(pan, hanger);
  } else if (it.type === 'tool') {
    const t = new THREE.Mesh(new THREE.BoxGeometry(0.025, 0.4, 0.015), plastic('#2a2a2a', 0.4));
    t.position.set(it.x, it.y, backZ + 0.01);
    g.add(t);
  } else if (it.type === 'panel') {
    const panel = new THREE.Mesh(new THREE.BoxGeometry(it.width, it.height, 0.02), new THREE.MeshStandardMaterial({ color: '#b3b8ba', roughness: 0.35, metalness: 0.7 }));
    panel.position.set(0, it.y + it.height / 2, 0.01);
    const board = new THREE.Mesh(new THREE.BoxGeometry(0.4, 0.3, 0.015), plastic('#f4f4f1', 0.6));
    board.position.set(0.12, it.y + it.height * 0.68, 0.03);
    const holder = new THREE.Mesh(new THREE.BoxGeometry(it.width * 0.75, 0.07, 0.07), plastic('#46a565', 0.5));
    holder.position.set(0, it.y + it.height * 0.88, 0.05);
    const mop = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 1.1, 8), plastic('#d9c99a', 0.4));
    mop.position.set(0.02, it.y + 0.55, 0.08);
    g.add(panel, board, holder, mop);
    g.position.set(it.x, 0, backZ);
  } else if (it.type === 'bin' || it.type === 'bucket') {
    const r = it.r, h = it.h;
    const body = new THREE.Mesh(new THREE.CylinderGeometry(r, r * 0.84, h, 28), it.type === 'bucket' ? plastic('#f2f2ef', 0.35) : plastic('#eeeeea', 0.45));
    body.position.y = h / 2;
    g.add(body);
    if (it.type === 'bin') {
      // 黑色垃圾袋套在白桶上，袋口翻出
      const bag = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.04, r * 1.02, h * 0.42, 28, 1, true), plastic('#141518', 0.3));
      bag.material.side = THREE.DoubleSide;
      bag.position.y = h - h * 0.2;
      g.add(bag);
    } else {
      const lid = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.06, r * 1.06, 0.03, 28), plastic('#e9e9e5', 0.3));
      lid.position.y = h + 0.015;
      const label = new THREE.Mesh(new THREE.PlaneGeometry(0.08, 0.1), plastic('#2c2c2c'));
      label.position.set(0, h * 0.62, r * 0.93);
      g.add(lid, label);
      // 绿盆平放在地上，塞在大桶和垃圾桶后面的空当里（位置相对大桶），和两只桶都不挨着
      if (it.basin) {
        const br = it.basin.r, bh = br * 0.6;
        const basin = new THREE.Group(), green = plastic('#8fc79b', 0.4);
        green.side = THREE.DoubleSide;
        const wall = new THREE.Mesh(new THREE.CylinderGeometry(br, br * 0.7, bh, 24, 1, true), green);
        wall.position.y = bh / 2;
        const base = new THREE.Mesh(new THREE.CircleGeometry(br * 0.7, 24), green);
        base.rotation.x = -Math.PI / 2;
        base.position.y = 0.003;
        basin.add(wall, base);
        basin.position.set(it.basin.at[0], 0, it.basin.at[1]);
        g.add(basin);
      }
    }
    g.position.set(it.x, 0, it.z);
  } else if (it.type === 'broom') {
    const stick = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.011, 1.15, 8), plastic('#cf3b30', 0.5));
    stick.position.set(0, 0.65, 0.05);
    stick.rotation.x = -0.12;
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.16, 0.06), plastic('#c8352d', 0.7));
    head.position.set(0, 0.08, 0.12);
    g.add(stick, head);
    g.position.set(it.x, 0, it.z);
  } else if (it.type === 'rack') {
    // 后角的不锈钢小推架，上面放黄色收纳筐
    for (const y of [0.1, 0.55]) {
      const shelf = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.015, 0.3), steelMat);
      shelf.position.y = y;
      g.add(shelf);
    }
    for (const sx of [-0.17, 0.17]) for (const sz of [-0.14, 0.14]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.6, 0.02), steelMat);
      leg.position.set(sx, 0.3, sz);
      g.add(leg);
    }
    const basket = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.14, 0.22), plastic('#f2c230', 0.5));
    basket.position.y = 0.63;
    g.add(basket);
    g.position.set(it.x, 0, it.z);
  } else if (it.type === 'strip') {
    // 左侧地上的长条金属板，略微斜着放
    const [ax, az] = it.from, [bx, bz] = it.to, th = it.thick ?? 0.02;
    const strip = new THREE.Mesh(new THREE.BoxGeometry(it.width, th, Math.hypot(bx - ax, bz - az)), new THREE.MeshStandardMaterial({ color: '#7b7f82', roughness: 0.45, metalness: 0.6 }));
    strip.position.set((ax + bx) / 2, th / 2, (az + bz) / 2);
    strip.rotation.y = Math.atan2(bx - ax, bz - az);
    g.add(strip);
  } else if (it.type === 'sheet') {
    // 平铺在地上的一张压扁的纸板
    const sheet = new THREE.Mesh(new THREE.BoxGeometry(it.w, 0.008, it.d), kraftMats[4]);
    sheet.position.y = 0.004;
    g.add(sheet);
    g.position.set(it.x, 0, it.z);
    g.rotation.y = deg(it.rotation ?? 0);
  } else if (it.type === 'bundle') {
    // 靠左墙躺着的长条包裹（编织袋裹着）
    const br = it.r ?? 0.13;
    const b = new THREE.Mesh(new THREE.CylinderGeometry(br, br, it.len ?? 1.15, 20), new THREE.MeshStandardMaterial({ map: tex.wovenTexture('#d8cfb4'), roughness: 0.8 }));
    b.rotation.x = Math.PI / 2;
    b.position.set(0, br, 0);
    g.add(b);
    g.position.set(it.x, 0, it.z);
  } else if (it.type === 'roll') {
    // 一捆：木条卷（打包带捆扎）加一块扁纸箱。底端一点着地，整捆往左墙斜，顶端靠在楼梯栏杆的立柱上。
    // foot 是着地的那一点（靠墙一侧），lean 是往墙那边斜的角度
    const R = it.r ?? 0.11, L = it.len ?? 1.05, th = deg(it.lean ?? 0), Ro = R + 0.011;
    const pivot = new THREE.Group();
    const core = new THREE.Mesh(new THREE.CylinderGeometry(R, R, L, 28), new THREE.MeshStandardMaterial({ map: tex.kraftTexture(5), roughness: 0.8 }));
    core.position.y = L / 2;
    pivot.add(core);
    // 木条：沿圆周一圈细长条，第 6 根的平面正对左墙
    for (let k = 0; k < 12; k++) {
      const a = (k / 12) * Math.PI * 2;
      const slat = new THREE.Mesh(new THREE.BoxGeometry(0.05, L, 0.012), plastic(k % 2 ? '#b7874f' : '#c39459', 0.75));
      slat.position.set(Math.cos(a) * (R + 0.005), L / 2, Math.sin(a) * (R + 0.005));
      slat.rotation.y = -a + Math.PI / 2;
      pivot.add(slat);
    }
    const strap = plastic('#26211c', 0.4), bands = [0.15, L / 2, L - 0.15];
    for (const y of bands) {
      const band = new THREE.Mesh(new THREE.TorusGeometry(R + 0.015, 0.006, 6, 36), strap);
      band.rotation.x = Math.PI / 2;
      band.position.y = y;
      pivot.add(band);
    }
    // 扁纸板贴在木条卷的一侧，和它捆在一起；下沿离地，上沿不超过木条卷。
    // side 是贴在哪一面（0 朝房间，90 朝门厅，绝不朝墙），shift 是沿板宽方向挪多少
    const b = it.board;
    if (b) {
      const a = deg(b.side ?? 70), off = R + 0.023 + b.t / 2;    // 贴着打包带外沿
      const board = new THREE.Group();
      board.add(new THREE.Mesh(new THREE.BoxGeometry(b.w, b.len, b.t), kraftMats[1]));
      for (const y of bands) if (y > b.from + 0.04 && y < b.from + b.len - 0.04) {
        const tape = new THREE.Mesh(new THREE.BoxGeometry(b.w + 0.004, 0.012, 0.002), strap);
        tape.position.set(0, y - b.from - b.len / 2, b.t / 2 + 0.001);
        board.add(tape);
      }
      const sh = b.shift ?? 0;
      board.position.set(Math.cos(a) * off + Math.sin(a) * sh, b.from + b.len / 2, Math.sin(a) * off - Math.cos(a) * sh);
      board.rotation.y = -a + Math.PI / 2;
      pivot.add(board);
    }
    pivot.rotation.z = th;
    pivot.position.set(Ro * Math.cos(th), Ro * Math.sin(th), 0);
    g.add(pivot);
    g.position.set(it.foot[0], 0, it.foot[1]);
  } else if (it.type === 'sacks' || it.type === 'woven') {
    const big = it.type === 'sacks';
    const mat = new THREE.MeshStandardMaterial({ map: tex.wovenTexture(big ? '#efeee9' : '#8c8a68'), roughness: 0.8 });
    const strap = plastic('#3a3a3a', 0.5);
    const count = big ? 2 : 1;
    const w = it.w ?? (big ? 0.56 : 0.45), h = it.h ?? (big ? 0.26 : 0.12), d = it.d ?? (big ? 0.72 : 0.6);
    for (let i = 0; i < count; i++) {
      const sack = new THREE.Mesh(softGeometry(w, h, d), mat);
      sack.position.set(i * 0.02, h / 2 + i * (h - 0.03), i * -0.03);
      sack.rotation.y = i * 0.06;
      g.add(sack);
      if (big) for (const dz of [-0.2, 0.0, 0.2]) {
        // 打包带：单位圆环按袋子截面拉伸，下沿贴着袋底，不往下探
        const sy = h / 2 * 1.06;
        const band = new THREE.Mesh(new THREE.TorusGeometry(1, 0.012, 6, 40), strap);
        band.scale.set(w / 2 * 1.02, sy, 1);
        band.position.set(sack.position.x, sack.position.y - h / 2 + sy * 1.012 + 0.002, sack.position.z + dz);
        band.rotation.y = sack.rotation.y;
        g.add(band);
      }
    }
    if (!big) {
      const [tx, tz] = it.tag ?? [w / 2 - 0.025, d / 2 - 0.02];
      const tag = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.1, 0.01), plastic('#d8322a', 0.5));
      tag.position.set(tx, h, tz);
      tag.rotation.x = -0.4;
      g.add(tag);
    }
    g.position.set(it.x, 0, it.z);
    g.rotation.y = deg(it.rotation ?? 0);
  }
  env.add(g);
}

if (S.items) for (const it of S.items) buildItem(it);
register(env);

// ---------- 摄像头 ----------
function tag(text, cls = '') {
  const el = document.createElement('div');
  el.className = `tag ${cls}`;
  el.textContent = text;
  return el;
}
const $ = (id) => document.getElementById(id);
// 后端给的字符串（人物编号、单号、摄像头编号）拼进网页之前先转义
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const { clamp, lerp } = THREE.MathUtils;
// 一个摄像头一种颜色：视锥、它拍到的那段路径、时间线上的条都用它；两路都没拍到、靠推算的部分用灰色
const FEED_COLORS = { door: '#059669', shelf: '#2563eb' };
const INFER = '#64748b';
const WARN = '#b45309';   // 要人看一眼的：待复核、算法标错了人
const camColor = (c) => FEED_COLORS[c.feed] ?? '#f59e0b';
const camLabel = (c) => `${c.id} ${c.name ?? ''}`.trim();
const camOfFeed = (feed) => cameras.find((c) => c.feed === feed);
// 距离 1 处画面的半宽、半高。没写宽高比的摄像头沿用原来的方锥
function halfExtent(c) {
  const h = Math.tan(deg(c.fov / 2));
  return c.aspect ? [h * c.aspect, h] : [h / Math.SQRT2, h / Math.SQRT2];
}
function frustumGeometry(hw, hh, d) {
  const p = [[0, 0, 0], [-hw, hh, d], [hw, hh, d], [hw, -hh, d], [-hw, -hh, d]];
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute([0, 1, 2, 0, 2, 3, 0, 3, 4, 0, 4, 1].flatMap((i) => p[i]), 3));
  return g;
}
const camPicks = [];
const cameraRigs = cameras.map((c) => {
  const color = camColor(c);
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.075, 0.15), new THREE.MeshStandardMaterial({ color: '#f5f5f5', roughness: 0.4 }));
  body.position.z = 0.02;
  const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.026, 0.026, 0.02, 16), new THREE.MeshStandardMaterial({ color: '#111' }));
  lens.rotation.x = Math.PI / 2;
  lens.position.z = 0.085;
  // 机身后半截一圈摄像头自己的颜色，和视锥、路径对得上
  const stripe = new THREE.Mesh(new THREE.BoxGeometry(0.104, 0.079, 0.04), new THREE.MeshBasicMaterial({ color }));
  stripe.position.z = -0.045;
  body.add(lens, stripe);
  g.add(body);
  const pos = new THREE.Vector3(...c.position), target = new THREE.Vector3(...c.target);
  g.position.copy(pos);
  g.lookAt(target);
  g.rotateZ(-deg(c.roll ?? 0));       // 机身和视锥跟着歪（这个组朝前的是 +z，和相机反过来，所以取负）
  const dist = Math.min(pos.distanceTo(target) * 1.05, c.reach ?? Infinity);
  const [hw, hh] = halfExtent(c);
  const cone = new THREE.Mesh(
    frustumGeometry(hw * dist, hh * dist, dist),
    new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.07, side: THREE.DoubleSide, depthWrite: false }),
  );
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(cone.geometry), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.5 }));
  g.add(cone, edges);
  const el = tag(camLabel(c), 'cam');
  el.style.setProperty('--c', color);
  const label = new CSS2DObject(el);
  // 标签默认在机身上方、隔开一个标签的高度：机位在人头顶附近时，人的标签正好落在机身旁边。config 里写 tag: 'right' 的放在机身右边
  label.center.set(...(c.tag === 'right' ? [-0.12, 0.5] : [0.5, 2.7]));
  g.add(label);
  g.userData = { cfg: c, cone, edges, el };
  if (feeds[c.feed]) {
    // 点摄像头进它的机位。机身太小不好点，外面套一个看不见的球来接点击；标签也能点
    el.classList.add('can-play');
    el.title = '进这个机位看';
    el.addEventListener('click', () => toggleCam(c.id));
    const pick = new THREE.Mesh(new THREE.SphereGeometry(0.2, 12, 8), hidden);
    pick.userData = { cam: c.id, noAudit: true };
    g.add(pick);
    camPicks.push(pick);
  }
  world.add(g);
  return g;
});

// 摄像头拍不拍得到站在 (x, z) 的人：拿胸口高度的一点投进画面，落在画面里就算拍得到。不算遮挡
const CHEST = 1.2 / K;
const probes = new Map(cameras.map((c) => {
  const [hw, hh] = halfExtent(c);
  const cam = new THREE.PerspectiveCamera(THREE.MathUtils.radToDeg(Math.atan(hh)) * 2, hw / hh, 0.05, 60);
  cam.position.set(...c.position);
  cam.lookAt(...c.target);
  cam.rotateZ(deg(c.roll ?? 0));
  cam.updateMatrixWorld();
  return [c.id, cam];
}));
const probePoint = new THREE.Vector3();
function sees(c, x, z) {
  const cam = probes.get(c.id);
  probePoint.set(x, CHEST + walkAt(x, z), z).applyMatrix4(cam.matrixWorldInverse);
  if (probePoint.z > -0.1) return false;
  probePoint.applyMatrix4(cam.projectionMatrix);
  return Math.abs(probePoint.x) <= 1 && Math.abs(probePoint.y) <= 1;
}

// ---------- 尺寸标注 ----------
const dims = new THREE.Group();
world.add(dims);
function dimLine(a, b, text, source) {
  const color = { measured: '#1d4ed8', recon: '#047857', estimate: '#9a3412' }[source];
  const line = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints([a, b]),
    new THREE.LineDashedMaterial({ color, dashSize: 0.04, gapSize: 0.025 }),
  );
  line.computeLineDistances();
  dims.add(line);
  const label = new CSS2DObject(tag(text, source));
  label.position.copy(a.clone().add(b).multiplyScalar(0.5));
  dims.add(label);
}
{
  const g = shelfGroups[0];
  g.updateMatrixWorld();
  const L = shelfSpec.length, Dp = shelfSpec.depth;
  world.updateMatrixWorld(true);
  const w = (x, y, z) => world.worldToLocal(g.localToWorld(new THREE.Vector3(x, y, z)));
  const cm = (v) => `${Math.round(v * K * 100)} cm`;
  const src = 'estimate', est = ' 估';
  dimLine(w(-L / 2, shelfSpec.height + 0.12, Dp / 2), w(L / 2, shelfSpec.height + 0.12, Dp / 2), `长 ${cm(L)}${est}`, src);
  dimLine(w(L / 2 + 0.1, shelfSpec.height + 0.05, -Dp / 2), w(L / 2 + 0.1, shelfSpec.height + 0.05, Dp / 2), `深 ${cm(Dp)}${est}`, src);
  dimLine(w(-L / 2 - 0.12, 0, Dp / 2), w(-L / 2 - 0.12, shelfSpec.height, Dp / 2), `高 ${cm(shelfSpec.height)}${est}`, src);
  shelfSpec.levels.forEach((y, i) => {
    const label = new CSS2DObject(tag(`第${i + 1}层 ${cm(y)}`, 'estimate small'));
    label.position.copy(w(L / 2 + 0.08, y, Dp / 2));
    dims.add(label);
  });
  if (stair) {
    // 楼梯间：净宽、进深、后墙处净高、平台高、顶棚坡度，都是视频里量的
    const zd = shelves[0].z + L / 2 + 0.25;
    dimLine(V(room.x0, 0.02, zd), V(room.x1, 0.02, zd), `净宽约 ${cm(W)}`, 'estimate');
    dimLine(V(-0.14, 0.02, room.z0), V(-0.14, 0.02, stair.zF), `后墙到楼梯第一级约 ${cm(stair.zF - room.z0)}`, 'estimate');
    dimLine(V(room.x1 - 0.05, 0, room.z0 + 0.03), V(room.x1 - 0.05, stair.soffitY, room.z0 + 0.03), `后墙处净高约 ${cm(stair.soffitY)}`, 'estimate');
    dimLine(V(room.x0 + stair.well / 2, 0, room.z0 + 0.03), V(room.x0 + stair.well / 2, stair.landingY, room.z0 + 0.03), `平台高约 ${cm(stair.landingY)}`, 'estimate');
    const slopeTag = new CSS2DObject(tag(`顶棚坡度 ${(Math.atan(stair.slope) * 180 / Math.PI).toFixed(1)}°`, 'estimate small'));
    slopeTag.position.set(room.x1 - 0.35, soffitAt(-1.7) - 0.03, -1.7);
    dims.add(slopeTag);
  }
}
for (const g of shelfGroups) {
  // 货架名挂在靠里那一端的顶上，不和站在货架前的人、摄像头的标签挤在一起
  const label = new CSS2DObject(tag(`货架 ${g.name.slice(-1)}`, 'shelf'));
  label.position.set(-shelfSpec.length / 2 + 0.12, shelfSpec.height + 0.5, -shelfSpec.depth / 2);
  g.add(label);
}

// ---------- 交互 ----------
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();
let hovered = null;
let selected = null;
const info = $('info');

function setEmissive(mesh, hex) {
  if (!mesh) return;
  mesh.userData.fine.emissive?.set(hex);
  clayFor(mesh.userData.fine).emissive.set(hex);
}
// 货架层的高亮带。baseLayer：平时亮着的那一层（选中的包裹、查到的单号、打开的事件），蓝色；
// lit：时间线这一刻有人伸手的层，橙色、一闪一闪（每帧在 updateJourney 里更新）
let baseLayer = null;
const lit = new Set();
function paintLayers() {
  for (const [k, band] of layerBands) {
    const hot = lit.has(k);
    band.visible = hot || k === baseLayer;
    band.material.color.set(hot ? '#f97316' : '#2f6fed');
    if (!hot) band.material.opacity = 0.16;
  }
}
function showLayer(key) {
  baseLayer = key;
  paintLayers();
}
function select(mesh) {
  if (selected) setEmissive(selected, '#000');
  selected = mesh;
  if (!mesh) { showLayer(null); info.hidden = true; relayout(); return; }
  setEmissive(mesh, '#1e40af');
  const d = mesh.userData;
  showLayer(`${d.shelfId}-${d.level}`);
  const watching = cameras.filter((c) => c.watches === d.shelfId).map(camLabel).join('、') || '无';
  info.hidden = false;
  info.innerHTML = `
    <div class="info-head">货架 ${d.shelfId} · 第 ${d.level} 层 · ${d.code}</div>
    <dl>
      <dt>运单号</dt><dd>${d.tracking}</dd>
      <dt>取件码</dt><dd>${d.pickup}</dd>
      <dt>尺寸</dt><dd>${d.size}</dd>
      <dt>覆盖摄像头</dt><dd>${watching}</dd>
    </dl>
    ${sessionLinks(d.shelfId, d.level)}`;
  bindSessionLinks(info);
  relayout();
}

// 鼠标底下最近的一样东西：摄像头、人，或者包裹
const personPicks = [];
function pickAt(e) {
  const r = renderer.domElement.getBoundingClientRect();
  pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  raycaster.setFromCamera(pointer, camera);
  const list = [...camPicks, ...personPicks.filter((m) => m.parent.visible), ...pickables.filter((p) => p.visible && p.parent?.visible)];
  const o = raycaster.intersectObjects(list, false)[0]?.object ?? null;
  const cam = o?.userData.cam ?? null, person = o?.userData.person ?? null;
  return { cam, person, parcel: o && !cam && !person ? o : null };
}
renderer.domElement.addEventListener('pointermove', (e) => {
  const hit = pickAt(e);
  if (hit.parcel !== hovered) {
    if (hovered && hovered !== selected) setEmissive(hovered, '#000');
    hovered = hit.parcel;
    if (hovered && hovered !== selected) setEmissive(hovered, '#333');
  }
  renderer.domElement.style.cursor = hit.parcel || hit.cam || hit.person ? 'pointer' : '';
});
let downAt = null;
renderer.domElement.addEventListener('pointerdown', (e) => { downAt = [e.clientX, e.clientY]; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 4) return;
  const hit = pickAt(e);
  if (hit.cam) toggleCam(hit.cam);
  else if (hit.person) selectPerson(hit.person);
  else select(hit.parcel);
});

// 视角切换（平滑过渡）
let tween = null;
function flyTo(pos, target, fov = 45) {
  tween = { from: camera.position.clone(), to: new THREE.Vector3(...pos), tFrom: controls.target.clone(), tTo: new THREE.Vector3(...target), fFrom: camera.fov, fTo: fov, t: 0 };
}
// 总览按两块面板之间剩下的那块画面取景：剩得窄，机位就顺着视线往后拉，楼和门外的台阶都留在画面里
function overviewPose() {
  measurePads();
  const [p, t] = S.views.overview.map((a) => new THREE.Vector3(...scaled(a)));
  const free = (view.clientWidth - pad.toL - pad.toR) / view.clientHeight;
  const k = clamp(0.87 / Math.max(free, 0.1), 1, 1.8);
  return [t.clone().add(p.sub(t).multiplyScalar(k)).toArray(), t.toArray()];
}
const views = {
  overview: () => { closeCam(false); flyTo(...overviewPose()); },
  shelfA: () => { closeCam(false); flyTo(...S.views.shelf.map(scaled), S.views.shelfFov ?? 45); },
  cam: (i = 0) => {
    const c = cameras[i];
    // 机位往镜头前挪一点，避开摄像头模型本身
    const p = new THREE.Vector3(...scaled(c.position)), t = new THREE.Vector3(...scaled(c.target));
    // 用摄像头自己的视场角，画面和回放一致
    flyTo(p.clone().add(t.clone().sub(p).setLength(0.16)).toArray(), t.toArray(), c.fov);
  },
};
function viewButton(text, go) {
  const b = document.createElement('button');
  b.textContent = text;
  b.addEventListener('click', go);
  $('views').append(b);
}
viewButton('总览', views.overview);
viewButton('正对货架', views.shelfA);
// 有录像的摄像头：进它的机位视角（见下面「机位视角」）；没有录像的只把镜头飞过去
cameras.forEach((c, i) => viewButton(camLabel(c), () => (feeds[c.feed] ? openCam(c.id) : views.cam(i))));

// 按运单号或取件码查找。读后端数据时先拿整个单号去后端查，查到的是后端登记的状态和位置；
// 后端没有登记，或者输的是后几位、取件码、货位号，就在场景里摆着的包裹里找
function flyToParcel(mesh) {
  const pos = mesh.getWorldPosition(new THREE.Vector3());
  // 镜头退到货架正面外侧，稍微偏一点、抬高一点
  const front = new THREE.Vector3(0, 0, 1).applyQuaternion(mesh.parent.parent.getWorldQuaternion(new THREE.Quaternion()));
  const back = (stair ? 1.15 : 1.9) * K;
  closeCam(false);
  flyTo([pos.x + front.x * back + 0.3 * front.z, pos.y + 0.45, pos.z + front.z * back - 0.3 * front.x], pos.toArray());
}
$('search').addEventListener('submit', async (e) => {
  e.preventDefault();
  const raw = e.target.q.value.trim(), q = raw.toUpperCase();
  if (!q) return;
  $('miss').hidden = true;
  if (data.mode === 'api') {
    let found = null;
    try { found = (await findParcel(raw)) ?? (q !== raw ? await findParcel(q) : null); } catch { /* 这一下没连上后端：照场景里的找 */ }
    if (found) { showParcel(found); return; }
  }
  const mesh = parcels.find((p) => p.parent && (p.userData.tracking.endsWith(q) || p.userData.pickup === q || p.userData.code === q));
  if (!mesh) { miss(data.mode === 'api' ? `${raw} 未登记` : `没找到 ${q}`); return; }
  select(mesh);
  flyToParcel(mesh);
});
// 后端登记的一件包裹：在架就点亮它所在的那一层，下面列出时间线里在这一层有过交互的人（不等于取走了这一件）
const PARCEL_STATUS = { in_stock: '在架', outbound: '已出库', pending: '未入库' };
function showParcel(d) {
  const shelf = d.current_shelf_id == null ? null
    : shelves.find((x) => x.id === d.current_shelf_id || S.aliases?.shelves?.[x.id]?.includes(d.current_shelf_id)) ?? (shelves.length === 1 ? shelves[0] : null);
  const level = d.current_levels, key = shelf ? `${shelf.id}-${level}` : null, placed = d.status === 'in_stock' && layerBands.has(key);
  const mesh = placed ? parcels.find((p) => p.parent && p.userData.tracking === d.parcel_no) ?? null : null;
  if (selected) setEmissive(selected, '#000');
  selected = mesh;
  if (mesh) setEmissive(mesh, '#1e40af');
  showLayer(placed ? key : null);
  info.hidden = false;
  info.innerHTML = `
    <div class="info-head">包裹 ${esc(d.parcel_no)}</div>
    <dl>
      <dt>状态</dt><dd>${PARCEL_STATUS[d.status] ?? esc(d.status)}</dd>
      ${d.pickup_code ? `<dt>取件码</dt><dd>${esc(d.pickup_code)}</dd>` : ''}
      ${d.current_shelf_id != null ? `<dt>位置</dt><dd>货架 ${esc(d.current_shelf_id)} · 第 ${esc(level)} 层</dd>` : ''}
    </dl>
    ${placed ? sessionLinks(shelf.id, level) : ''}`;
  bindSessionLinks(info);
  relayout();
  if (mesh) flyToParcel(mesh); else if (placed) views.shelfA();
}

let missTimer = 0;
function miss(text) {
  const el = $('miss');
  el.textContent = text;
  el.hidden = false;
  clearTimeout(missTimer);
  missTimer = setTimeout(() => { el.hidden = true; }, 2600);
}


// ---------- 人物行程：把两路摄像头拼起来 ----------
// 会话按档案号归成人。每个人一条贴地的路径：摄像头拍到的那段画实线（用那个摄像头的颜色），
// 两路都没拍到的那段画虚线。虚线走多久、中途停没停，靠两路之间的时间差推（算法在 journey.js）
// 数据换了（后端来了新事件、切换数据来源），这一层整个重建：见下面的 buildJourney。
// live：有档案号的人的会话；anon：没认出是谁的事件，只列在时间线上、点亮货架层，不画人；
// here：货架摄像头画面里出现过的每个人（算法的轨迹接好以后，只有回放数据有）：有取件会话的、只是在场的都在里面
let live = [], anon = [], here = [], people = [], sessionById = new Map(), auto = { delta: 0, anchor: null };
// 各路录像有没有共同时钟：后端数据有（时间线秒数就是离 data.origin 多少秒），回放数据没有（靠推算对时）
const absolute = () => data.clock === 'absolute';
const personOf = (s) => people.find((p) => p.all.includes(s));
const doorCam = camOfFeed('door'), shelfCam = camOfFeed('shelf');

// 货架本地坐标 → 场景坐标：a 沿货架，d 离货架正面多远。face 是面朝货架的方向
world.updateMatrixWorld(true);
function shelfFrame(id) {
  const g = shelfGroups.find((x) => x.name === `shelf-${id}`);
  const at = (a, d) => world.worldToLocal(g.localToWorld(new THREE.Vector3(a, 0, shelfSpec.depth / 2 + d)));
  return { at, face: at(0, 0).sub(at(0, 1)).normalize() };
}
// 一个人在货架摄像头画面里的位置：照算法的轨迹走（tracks.js）。点是 { t: 录像秒数, pos: 场景坐标 }；
// 被挡住没跟上的那几段没有点，前后两段直接连过去。只有会话、没有轨迹的，站在会话给的位置上不动
function buildTrack(p) {
  const src = p.seen ?? p.shelf;
  if (!src) return null;
  const f = shelfFrame(src.shelf);
  const [sx0, sx1] = [room.x0 + 0.22, room.x1 - 0.22];
  const fit = (v) => v.set(clamp(v.x, sx0, sx1), 0, clamp(v.z, room.z0 + 0.22, room.z1 - 0.22));
  const pts = p.seen?.pts?.length ? p.seen.pts.map(([t, a, d]) => ({ t, pos: fit(f.at(a, d)) })) : [{ t: p.shelf.start, pos: fit(f.at(p.standX ?? p.shelf.x ?? 0, 0.42)) }];
  return { pts, face: f.face };
}
function trackAt(track, tau) {
  const { pts } = track;
  if (tau <= pts[0].t) return pts[0].pos.clone();
  for (let i = 1; i < pts.length; i++) if (tau <= pts[i].t) return pts[i - 1].pos.clone().lerp(pts[i].pos, (tau - pts[i - 1].t) / (pts[i].t - pts[i - 1].t));
  return pts[pts.length - 1].pos.clone();
}
// 路径经过的点 [x, z]：从门外到货架摄像头最先拍到这个人的地方。门口那路给出人在门外被跟上、快出画面时的位置和进门的位置；
// 楼门在左外墙上：进门后横穿门厅，绕过第一跑的起步，再左拐进过道。这一段没有画面，是照房间布局画的
function routeOf(p) {
  const pts = [], entry = p.track?.pts[0].pos;
  const via = p.door ?? p.exit;      // 门口那一路拍到过这个人（进门或离开）：路径从门外画起
  if (via && stair) {
    const e = stair.entrance, d = via, z = clamp(d.z ?? (e.z0 + e.z1) / 2 + (p.lane ?? 0), e.z0 + 0.25, e.z1 - 0.25);
    pts.push(d.from ?? [stair.xL - 2.6, z + 0.4], d.to ?? [stair.xL - 0.95, z + 0.2], [stair.xL, z]);
    if (!entry) pts.push([stair.xL + 0.9, z - 0.1]);
  }
  if (entry) {
    if (stair) {
      if (!via) pts.push([stair.xL + 0.9, stair.zF + 0.95]);
      pts.push([entry.x - 0.05, Math.max(entry.z + 0.4, stair.zF + 0.55)]);      // 过道口：绕过楼梯起步拐进来的地方
    } else pts.push([entry.x * 0.4 + 0.3, room.z1 - 0.2]);
    pts.push([entry.x, entry.z]);
  }
  return pts;
}
// 沿路径等距取点。sA–sB 是门口摄像头拍到的一段；路径的终点就是货架摄像头最先拍到的地方（sE），再往后照轨迹走
function buildPath(p) {
  const pts = routeOf(p);
  const curve = new THREE.CatmullRomCurve3(pts.map(([x, z]) => new THREE.Vector3(x, 0, z)), false, 'centripetal');
  const n = Math.max(40, Math.ceil(curve.getLength() / 0.03));
  const P = curve.getSpacedPoints(n), length = curve.getLength(), at = (i) => (i / n) * length;
  const path = { P, n, length, sA: 0, sB: 0, sE: length };
  if ((p.door ?? p.exit) && doorCam) {
    const first = P.findIndex((v) => sees(doorCam, v.x, v.z));
    if (first >= 0) {
      let last = first;
      while (last < n && sees(doorCam, P[last + 1].x, P[last + 1].z)) last++;
      path.sA = at(first);
      path.sB = at(last);
    }
  }
  return path;
}
function pointAt(path, s) {
  const f = clamp(s / path.length, 0, 1) * path.n, i = Math.min(path.n - 1, Math.floor(f));
  return { pos: path.P[i].clone().lerp(path.P[i + 1], f - i), dir: path.P[i + 1].clone().sub(path.P[i]).normalize() };
}
function slice(path, s0, s1) {
  const out = [pointAt(path, s0).pos], step = path.length / path.n;
  for (let i = Math.ceil(s0 / step + 1e-3); i * step < s1 - 1e-3; i++) out.push(path.P[i]);
  out.push(pointAt(path, s1).pos);
  return out;
}

// 人形示意：走路时摆臂，取件时手伸向对应的层。大小不跟场景缩放，始终是真人身高
function makePerson() {
  const g = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color: INFER, roughness: 0.6, transparent: true, opacity: 0.92 });
  const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.14, 0.8, 6, 16), mat);
  body.position.y = 0.14 + 0.4 + 0.32;
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.11, 20, 16), mat);
  head.position.y = 1.58;
  const shoulder = new THREE.Group();
  shoulder.position.set(0.17, 1.36, 0);
  const arm = new THREE.Mesh(new THREE.CapsuleGeometry(0.045, 0.55, 4, 10), mat);
  arm.position.y = -0.3;
  const hand = new THREE.Mesh(new THREE.SphereGeometry(0.05, 12, 10), new THREE.MeshBasicMaterial({ color: '#f97316' }));
  hand.position.y = -0.6;
  shoulder.add(arm, hand);
  g.add(body, head, shoulder);
  const meshes = [body, head, arm, hand];
  for (const m of meshes) m.userData.keep = true;
  const label = new CSS2DObject(tag('', 'person'));
  label.position.y = 1.85;
  g.add(label);
  g.userData = { shoulder, mat, hand, body, meshes, label, keep: true, noAudit: true };
  g.scale.setScalar(1 / K);
  g.visible = false;
  return g;
}
// 时间线：回放数据里门口录像的 0 秒就是时间线的 0 秒，货架录像晚 delta 秒开始（推算的，可以手动调）；后端数据有共同时钟，delta 恒为 0
const tl = { delta: 0, manual: false, T: 0, playing: true, speed: 1, range: [0, 1], sel: null };
let starts = clockFrom(0);          // 每一路录像的 0 秒落在时间线的哪一秒
const secs = (t) => `${t.toFixed(1)} s`;
// 时间线上的一个时刻怎么写：有共同时钟写钟点，没有就写秒数
const two = (n) => String(n).padStart(2, '0');
const clockOf = (at) => { const d = new Date(at); return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`; };
const clockText = (T) => clockOf(data.origin + T * 1000);
const when = (T) => (absolute() ? clockText(T) : secs(T));
// 货位怎么写：用后端报上来的货架编号（和场景里的不一样时）
const shelfLabel = (s) => `${s.shelfRaw ?? s.shelf}-${s.level}`;

// 后端不存位置，人在货架前站在哪是示意的：同一时段都在货架前的几个人沿货架错开站；进门的位置也错开一点，几条路径不叠成一条线
const SLOTS = [0, -0.34, 0.34, -0.17, 0.17];
function spread(list) {
  const taken = [];
  list.forEach((p, i) => {
    p.lane = SLOTS[i % SLOTS.length] * 0.5;
    const mine = p.all.filter((s) => s.kind === 'shelf');
    if (!mine.length) return;
    const a = mine[0].start - 4, b = mine[mine.length - 1].end + 4;
    const used = taken.filter((x) => x.a < b && x.b > a).map((x) => x.slot);
    p.standX = SLOTS.find((v) => !used.includes(v)) ?? 0;
    taken.push({ a, b, slot: p.standX });
  });
}
// 按眼下的数据把人、路径、时间线重建一遍
function buildJourney() {
  for (const p of people) {
    p.figure.remove(p.figure.userData.label);      // 头顶的标签是网页元素，要单独摘掉
    world.remove(p.figure);
    p.figure.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
  }
  personPicks.length = 0;
  live = sessions.filter((s) => camOfFeed(s.feed) && feeds[s.feed]);
  anon = (data.anon ?? []).filter((s) => camOfFeed(s.feed));
  sessionById = new Map([...live, ...anon].map((s) => [s.id, s]));
  here = presences.filter((q) => camOfFeed(q.feed) && feeds[q.feed]);
  people = groupPeople(live, here);
  if (absolute()) spread(people);
  for (const p of people) {
    p.name = p.profile ?? `未确定 ${p.key}`;
    p.track = buildTrack(p);
    p.verdict = shelfVerdict(p);
    // 算法的轨迹编号跳到这个人身上以后，画面上标的还是原来那个人：[从哪一秒起（录像秒数）, 标成了谁]
    p.mislabel = switches.filter((x) => x.person === p.key && x.label && x.label !== p.profile).map((x) => [x.at, x.label]);
    p.path = buildPath(p);
    p.blind = p.door && p.track ? (p.path.sE - p.path.sB) * K : 0;                   // 两路都没拍到的那段路，米
    p.lostFor = p.door && !p.track ? ((p.path.length - p.path.sB) * K) / WALK : 0;   // 只在门口拍到的人，进门后再画这么几秒
    p.legs = absolute() ? legsOf(p) : null;                                          // 有共同时钟：行程照摄像头拍到的各段排
    p.figure = makePerson();
    p.figure.userData.body.userData.person = p.key;
    personPicks.push(p.figure.userData.body);
    world.add(p.figure);
  }
  auto = absolute() ? { delta: 0, anchor: null } : autoOffset(people, (p) => p.blind);
  Object.assign(tl, { delta: auto.delta, manual: false });
  if (!people.some((p) => p.key === tl.sel)) tl.sel = (people.find((p) => p.door && p.shelf) ?? people[0])?.key ?? null;
  stuck = {};
  retime();
  timelineEl.hidden = !people.length && !anon.length;
}

// 选中那个人的路径
const pathGroup = new THREE.Group();
pathGroup.name = 'paths';
world.add(pathGroup);
const PATH_Y = 0.02;
const flatMat = (color, opacity = 0.95) => new THREE.MeshBasicMaterial({ color, transparent: true, opacity, side: THREE.DoubleSide, depthWrite: false });
// 贴地的带子：每条折线一段，合成一个网格。门外有台阶，带子跟着人走的高度起伏
function ribbons(lines, width) {
  const pos = [], idx = [];
  for (const pts of lines) {
    const base = pos.length / 3;
    pts.forEach((v, i) => {
      const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
      const tx = b.x - a.x, tz = b.z - a.z, l = Math.hypot(tx, tz) || 1;
      const nx = (-tz / l) * width / 2, nz = (tx / l) * width / 2;
      pos.push(v.x + nx, walkAt(v.x + nx, v.z + nz) + PATH_Y, v.z + nz, v.x - nx, walkAt(v.x - nx, v.z - nz) + PATH_Y, v.z - nz);
      if (i) idx.push(base + 2 * i - 2, base + 2 * i - 1, base + 2 * i, base + 2 * i - 1, base + 2 * i + 1, base + 2 * i);
    });
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  return g;
}
// 折线上离首尾连线不到 tol 的点去掉（递归）：人站着不动时轨迹会原地抖成一团，画出来只留大的走向
function simplify(pts, tol) {
  if (pts.length < 3) return pts;
  const a = pts[0], b = pts[pts.length - 1], dx = b.x - a.x, dz = b.z - a.z, len = Math.hypot(dx, dz);
  let worst = 0, at = 0;
  pts.forEach((q, i) => {
    const d = len > 1e-6 ? Math.abs((q.x - a.x) * dz - (q.z - a.z) * dx) / len : Math.hypot(q.x - a.x, q.z - a.z);
    if (d > worst) { worst = d; at = i; }
  });
  if (worst <= tol) return [a, b];
  return [...simplify(pts.slice(0, at + 1), tol).slice(0, -1), ...simplify(pts.slice(at), tol)];
}
function drawPath() {
  for (const o of pathGroup.children) { o.geometry?.dispose(); o.material?.dispose(); }
  pathGroup.clear();
  const p = people.find((x) => x.key === tl.sel);
  if (!p) return;
  const { path, t } = p;
  const solid = (s0, s1, color) => { if (s1 - s0 > 0.02) pathGroup.add(new THREE.Mesh(ribbons([slice(path, s0, s1)], 0.085), flatMat(color))); };
  const dashed = (s0, s1) => {
    const lines = [];
    for (let s = s0 + 0.08; s < s1 - 0.06; s += 0.3) lines.push(slice(path, s, Math.min(s + 0.17, s1)));
    if (lines.length) pathGroup.add(new THREE.Mesh(ribbons(lines, 0.055), flatMat(INFER, 0.9)));
  };
  const dot = (s, color) => {
    const m = new THREE.Mesh(new THREE.CircleGeometry(0.1, 24), flatMat(color));
    m.rotation.x = -Math.PI / 2;
    const at = pointAt(path, s).pos;
    m.position.set(at.x, walkAt(at.x, at.z) + PATH_Y + 0.004, at.z);
    pathGroup.add(m);
  };
  const note = (s, text, color, center) => {
    const el = tag(text, color ? 'path' : 'path infer');
    if (color) Object.assign(el.style, { color, borderColor: color });
    const label = new CSS2DObject(el);
    const at = pointAt(path, s).pos;
    label.position.set(at.x, walkAt(at.x, at.z) + 0.04, at.z);
    label.center.set(...center);
    pathGroup.add(label);
  };
  if (p.door) {
    solid(path.sA, path.sB, FEED_COLORS.door);
    dot(path.sB, FEED_COLORS.door);
    note(path.sB, `${doorCam.id} 最后拍到 · ${when(t.door1)}`, FEED_COLORS.door, [-0.08, 0.5]);
  } else if (p.exit) solid(path.sA, path.sB, FEED_COLORS.door);
  if (p.exit && doorCam) {
    // 拍到了离开：标在门外那一头
    dot(path.sA, FEED_COLORS.door);
    note(path.sA, `${doorCam.id} 拍到离开 · ${when(p.exit.start)}`, FEED_COLORS.door, [1.08, 0.5]);
  }
  if (p.track) {
    // 货架摄像头画面里的那一段照轨迹画：被跟着的画实线，被挡住没跟上的那几段画虚线
    const tr = p.track, spans = spansOf(p);
    const run = (a, b) => {
      const out = [trackAt(tr, a)];
      for (const q of tr.pts) if (q.t > a && q.t < b && q.pos.distanceTo(out[out.length - 1]) > 0.06) out.push(q.pos);
      const end = trackAt(tr, b);
      if (end.distanceTo(out[out.length - 1]) > 0.02) out.push(end);
      return simplify(out, 0.09);
    };
    spans.forEach(([a, b], i) => {
      const line = run(a, b);
      // 站着没怎么动的那一段不画：只有十来厘米长，画出来是一个孤零零的小方块
      const moved = line.reduce((sum, q, n) => sum + (n ? q.distanceTo(line[n - 1]) : 0), 0);
      if (moved > 0.18) pathGroup.add(new THREE.Mesh(ribbons([line], 0.085), flatMat(FEED_COLORS.shelf)));
      if (!i) return;
      const from = trackAt(tr, spans[i - 1][1]), to = trackAt(tr, a), len = from.distanceTo(to), lines = [];
      // 细的点线：几段挨得近、互相交叉，画粗了是一地碎块
      for (let d = 0.03; d < len - 0.03; d += 0.11) lines.push([from.clone().lerp(to, d / len), from.clone().lerp(to, Math.min(d + 0.055, len) / len)]);
      if (lines.length) pathGroup.add(new THREE.Mesh(ribbons(lines, 0.03), flatMat(FEED_COLORS.shelf, 0.75)));
    });
    dot(path.sE, FEED_COLORS.shelf);
    note(path.sE, `${shelfCam.id} 最先拍到 · ${when(t.seen0)}`, FEED_COLORS.shelf, [-0.08, 0.5]);
  }
  if (p.stats) {
    dashed(path.sB, path.sE);
    const g = p.stats, where = lerp(path.sB, path.sE, g.verdict === 'dwell' ? p.waitAt : 0.5);
    note(where, g.verdict === 'dwell' ? `没拍到 ${secs(g.gap)} · 路约 ${g.blind.toFixed(1)} m · 推算停留 ${Math.round(g.extra)} s`
      : g.verdict === 'direct' ? `没拍到 ${secs(g.gap)} · 路约 ${g.blind.toFixed(1)} m · 直接走到` : `${secs(g.gap)} 走不完 ${g.blind.toFixed(1)} m · 对时不对`, null, [1.1, 0.5]);
  } else if (p.legs && p.track && (p.door || p.exit)) dashed(path.sB, path.sE);     // 货架前和门口之间那段路没有画面：只画出推算的走向
  else if (p.door && !p.track) {
    dashed(path.sB, path.length);
    note(path.length, '进门后没有货架会话', null, [1.1, 0.5]);
  }
}

// 时间线面板
const timelineEl = $('timeline'), rowsEl = $('tl-rows'), playheadEl = $('tl-playhead'), timeEl = $('tl-time');
// 堆叠布局（窄屏）下轨道不挤在一屏里：每秒至少 TL_PPS 像素，最多 TL_SCREENS 屏宽，超出屏幕的部分左右滑着看
const tlScroll = $('tl-scroll'), tlWide = $('tl-wide'), tlOverlay = $('tl-overlay'), TL_PPS = 22, TL_SCREENS = 6;
const markMore = () => tlScroll.classList.toggle('more', tlScroll.scrollWidth - tlScroll.clientWidth - tlScroll.scrollLeft > 4);
function sizeTimeline() {
  const labelW = tlOverlay.offsetLeft, visible = tlScroll.clientWidth - labelW;
  const want = isStacked() && visible > 0 ? Math.min((tl.range[1] - tl.range[0]) * TL_PPS, visible * TL_SCREENS) : 0;
  tlWide.style.setProperty('--tl-w', want > visible ? `${Math.round(labelW + want)}px` : '100%');
  markMore();
}
// 播放头走出眼下看得见的那一段时把轨道跟过去；手刚滑过轨道的那两三秒不跟，不和手抢
let userScrollAt = -1e9, followedT = null;
for (const type of ['pointerdown', 'wheel', 'touchmove']) tlScroll.addEventListener(type, () => { userScrollAt = performance.now(); }, { passive: true });
tlScroll.addEventListener('scroll', markMore, { passive: true });
function followPlayhead(T) {
  if (followedT === T) return;
  followedT = T;
  const max = tlScroll.scrollWidth - tlScroll.clientWidth;
  if (max <= 0 || scrub || performance.now() - userScrollAt < 2500) return;
  const visible = tlScroll.clientWidth - tlOverlay.offsetLeft, x = ((T - tl.range[0]) / (tl.range[1] - tl.range[0])) * tlOverlay.offsetWidth;
  if (x < tlScroll.scrollLeft + 12 || x > tlScroll.scrollLeft + visible - 24) tlScroll.scrollLeft = clamp(x - visible * 0.3, 0, max);
}
function renderTimeline() {
  const [r0, r1] = tl.range, span = r1 - r0;
  const left = (t) => `${(((t - r0) / span) * 100).toFixed(3)}%`, width = (a, b) => `${(((b - a) / span) * 100).toFixed(3)}%`;
  // eid：这一条对应后端的哪条事件，点它打开事件详情
  const piece = (cls, a, b, color, text = '', tip = '', eid = null) => (b > a
    ? `<i class="${cls}"${eid == null ? '' : ` data-event="${eid}"`} style="left:${left(a)};width:${width(a, b)};--c:${color}" title="${esc(tip)}">${esc(text)}</i>` : '');
  const camRows = cameras.filter((c) => feeds[c.feed]).map((c) => {
    const clips = feeds[c.feed].clips.map((x) => {
      const a = clipStart(c.feed, x), b = a + x.duration;
      return piece('clip', Math.max(a, r0), Math.min(b, r1), camColor(c), '', `这路录像：${when(a)} 到 ${when(b)}`);
    });
    return `<div class="tl-row cam"><button class="tl-label can-play" data-cam="${c.id}" style="--c:${camColor(c)}" title="进这个机位看">${camLabel(c)}</button>
      <div class="tl-track">${clips.join('')}</div></div>`;
  });
  const mark = (cls, at, tip) => (at >= r0 && at <= r1 ? `<i class="mark ${cls}" style="left:${left(at)}" title="${tip}"></i>` : '');
  const feedColor = (s) => FEED_COLORS[s.feed] ?? '#f59e0b';
  const actText = (s) => (s.kind === 'door' ? '进门' : s.kind === 'exit' ? '离开' : `取件 ${shelfLabel(s)}`);
  const actTip = (s) => `${s.camera ?? camOfFeed(s.feed).id} ${actText(s)}：${when(s.start)} 到 ${when(s.end)}`;
  const personRows = people.map((p) => {
    const { t, stats: g } = p, bits = [];
    if (p.legs) {
      // 后端数据：摄像头拍到的各段各一条；两段之间人还在楼里的，连一条虚线（位置是推算的）
      p.legs.forEach((L, i) => {
        const N = p.legs[i + 1];
        bits.push(piece('bar', L.a, L.b, feedColor(L.session), actText(L.session), actTip(L.session), L.session.eid));
        if (!N || L.kind === 'out' || N.kind === 'in' || N.a <= L.b) return;
        const first = g && t.gapTo === N && L.kind === 'in';
        bits.push(`<i class="gap${first && g.verdict === 'impossible' ? ' bad' : ''}" style="left:${left(L.b)};width:${width(L.b, N.a)}">${first ? `<em>没拍到 ${secs(g.gap)}</em>` : ''}</i>`);
      });
      const last = p.legs[p.legs.length - 1];
      if (last.kind === 'in' && p.lostFor) bits.push(`<i class="gap" style="left:${left(last.b)};width:${width(last.b, last.b + p.lostFor)}"><em>?</em></i>`);
    } else {
      if (p.door) bits.push(piece('bar', t.door0, t.door1, FEED_COLORS.door, '门口', `${doorCam.id} 拍到：${secs(t.door0)} 到 ${secs(t.door1)}`));
      if (g) {
        const a = Math.min(t.door1, t.seen0), b = Math.max(t.door1, t.seen0);
        bits.push(`<i class="gap${g.verdict === 'impossible' ? ' bad' : ''}" style="left:${left(a)};width:${width(a, b)}"><em>${g.gap < 0 ? '对不上' : `没拍到 ${secs(g.gap)}`}</em></i>`);
      } else if (p.door && !t.spans) bits.push(`<i class="gap" style="left:${left(t.door1)};width:${width(t.door1, t.door1 + p.lostFor)}"><em>?</em></i>`);
      if (t.spans) {
        // 货架画面里：被跟着的几段是浅色条，中间被挡住没跟上的是斜纹条，伸手取件的那段是深色条
        t.spans.forEach(([a, b], i) => {
          if (i) bits.push(piece('bar hid', t.spans[i - 1][1], a, FEED_COLORS.shelf, '', `被挡住，没跟上：${secs(t.spans[i - 1][1])} 到 ${secs(a)}`));
          bits.push(piece('bar seen', a, b, FEED_COLORS.shelf, '', `${shelfCam.id} 跟着：${secs(a)} 到 ${secs(b)}`));
        });
        if (p.shelf) bits.push(piece('bar', t.reach0, t.reach1, FEED_COLORS.shelf, `取件 ${shelfLabel(p.shelf)}`, `伸手取件：${secs(t.reach0)} 到 ${secs(t.reach1)}`));
        for (const x of switches) if (x.person === p.key && camOfFeed(x.feed)) bits.push(mark('', x.at + starts[x.feed], `算法的轨迹 ${x.track} 从这一刻起跟到了这个人身上，画面上还标着 ${x.label ?? '原来的编号'}`));
      }
    }
    const flag = p.verdict === 'review' ? '<em class="flag" title="在货架前，中间有一段被挡住没跟上：这段里有没有取件看不到">待复核</em>' : '';
    return `<div class="tl-row person${p.key === tl.sel ? ' on' : ''}" data-key="${esc(p.key)}"><button class="tl-label" data-key="${esc(p.key)}" title="看这个人的路径">${esc(p.name)}${flag}</button><div class="tl-track">${bits.join('')}</div></div>`;
  });
  // 没认出是谁的事件单列一行，空心条
  const anonRow = anon.length ? `<div class="tl-row anon"><span class="tl-label" title="后端没认出是谁的事件">未识别</span><div class="tl-track">${anon.map((s) => piece('bar open', s.start, s.end, feedColor(s), actText(s), actTip(s), s.eid)).join('')}</div></div>` : '';
  rowsEl.innerHTML = camRows.join('') + personRows.join('') + anonRow;
  // 刻度：一屏十来个。有共同时钟时落在整的钟点上（origin 是整秒）
  const step = [5, 10, 15, 30, 60, 120, 300].find((v) => span / v <= 10) ?? 600, off = absolute() ? (data.origin / 1000) % step : 0, ticks = [];
  for (let t = Math.ceil((r0 + off) / step) * step - off; t <= r1; t += step) ticks.push(`<span style="left:${left(t)}">${absolute() ? clockText(t) : `${t} s`}</span>`);
  $('tl-axis').innerHTML = ticks.join('');
  sizeTimeline();
  const sync = !absolute() && doorCam && shelfCam;
  $('tl-sync').hidden = !sync;
  $('tl-key-infer').hidden = !(doorCam && shelfCam);
  timelineEl.querySelectorAll('.replay-only').forEach((el) => { el.hidden = absolute(); });
  timelineEl.querySelectorAll('.api-only').forEach((el) => { el.hidden = !absolute(); });
  if (sync) {
    // 两段录像没有共同时钟，这里是货架那路比门口那路晚几秒开始；整句话放在悬停提示里
    $('tl-sync-text').textContent = `对时 ${tl.delta >= 0 ? '+' : '−'}${secs(Math.abs(tl.delta))}${tl.manual ? '（手动）' : ''}`;
    $('tl-sync').title = `${shelfCam.id} 的录像比 ${doorCam.id} ${tl.delta >= 0 ? '晚' : '早'} ${secs(Math.abs(tl.delta))} 开始（${tl.manual ? '手动调的' : '按每个人都来得及走到推算的'}）`;
  }
  markCams();
}
// 对时变了：重算每个人的各个时刻、时间线的范围，重画时间线和路径上的字
function retime() {
  starts = clockFrom(tl.delta);
  let first = Infinity, last = -Infinity, waiters = 0;
  for (const p of people) {
    p.t = p.legs ? timesOfLegs(p.legs) : timesOf(p, starts);
    p.stats = (p.legs ? p.t.gap != null : p.door && p.track) ? gapStats(p.t, p.blind) : null;
    // 停留点在没拍到那段路的几成处。不止一个人停留时往前错开，不站在同一处
    p.waitAt = Math.min(0.85, WAIT_AT + 0.18 * (p.stats?.verdict === 'dwell' ? waiters++ : 0));
    if (p.legs) {
      first = Math.min(first, p.t.first);
      last = Math.max(last, p.t.last + (p.legs[p.legs.length - 1].kind === 'in' ? p.lostFor : 0));
    } else {
      first = Math.min(first, p.t.door0 ?? Infinity, p.t.seen0 ?? Infinity);
      last = Math.max(last, (p.t.door1 ?? -Infinity) + p.lostFor, p.t.seen1 ?? -Infinity);
    }
  }
  for (const s of anon) { first = Math.min(first, s.start); last = Math.max(last, s.end); }
  tl.range = Number.isFinite(first) ? [Math.max(0, first - 2), last + 1.5] : [0, 1];
  tl.T = clamp(tl.T, ...tl.range);
  renderTimeline();
  drawPath();
}
function selectPerson(key) {
  tl.sel = key;
  renderTimeline();
  drawPath();
}
function setPlaying(on) {
  tl.playing = on;
  $('tl-play').classList.toggle('on', on);
  $('tl-play').setAttribute('aria-label', on ? '暂停' : '播放');
}
const seek = (T) => { tl.T = clamp(T, ...tl.range); };
$('tl-play').addEventListener('click', () => setPlaying(!tl.playing));
$('tl-speed').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
  tl.speed = +b.dataset.speed;
  $('tl-speed').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
}));
$('tl-sync').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
  if (b.dataset.sync === 'auto') Object.assign(tl, { delta: auto.delta, manual: false });
  else Object.assign(tl, { delta: Math.round((tl.delta + +b.dataset.sync) * 10) / 10, manual: true });
  retime();
}));
// 在轨道上点或拖：移动播放头；点一下某个人那一行，顺带选中这个人
let scrub = null;
const tlBody = $('tl-body');
function timeAt(e) {
  const r = tlOverlay.getBoundingClientRect();
  return tl.range[0] + clamp((e.clientX - r.left) / r.width, 0, 1) * (tl.range[1] - tl.range[0]);
}
// 轨道比屏幕宽、用手指的时候：左右滑是挪轨道（浏览器自己滚），不能一碰就定位；抬手时没滑过才算点了一下。
// 拖播放头顶上的把手、用鼠标，照旧是拖着找
tlBody.addEventListener('pointerdown', (e) => {
  if (e.target.closest('.tl-label')) return;
  const tap = e.pointerType !== 'mouse' && e.target.id !== 'tl-grip' && tlScroll.scrollWidth > tlScroll.clientWidth + 1;
  scrub = { x: e.clientX, moved: false, tap, key: e.target.closest('.tl-row.person')?.dataset.key, event: e.target.closest('[data-event]')?.dataset.event };
  if (tap) return;
  seek(timeAt(e));
  // 抓住指针，拖出轨道也还跟着；抓不到（比如脚本发的事件）也不影响
  try { tlBody.setPointerCapture(e.pointerId); } catch { /* 没有对应的真实指针 */ }
});
tlBody.addEventListener('pointermove', (e) => {
  if (!scrub) return;
  if (Math.abs(e.clientX - scrub.x) > 3) scrub.moved = true;
  if (!scrub.tap) seek(timeAt(e));
});
tlBody.addEventListener('pointerup', (e) => {
  const done = scrub;
  scrub = null;
  if (!done || done.moved) return;
  if (done.tap) seek(timeAt(e));
  if (done.key && done.key !== tl.sel) selectPerson(done.key);
  if (done.event) showEvent(+done.event, { jump: false });      // 点的是后端的一条事件：右边打开它的详情
});
tlBody.addEventListener('pointercancel', () => { scrub = null; });
rowsEl.addEventListener('click', (e) => {
  const b = e.target.closest('.tl-label');
  if (!b) return;
  if (b.dataset.cam) toggleCam(b.dataset.cam); else if (b.dataset.key != null) selectPerson(b.dataset.key);
});

// ---------- 机位视角 ----------
// 平时是自由视角。点场景里的摄像头（或它的标签、时间线上的摄像头名、左上的视角按钮），画面飞进这个摄像头的机位：
// 中间一个和录像同比例的取景框，框里是孪生从这个机位看到的画面；切到「视频」换成真实录像，「叠加」把录像半透明盖在孪生上。
// 录像跟着时间线走：时间线是主时钟，录像按自己的起始时刻对上去
const video = $('cam-video'), camViewEl = $('camview'), frameEl = $('cv-frame'), barEl = $('cv-bar'), camOut = $('cam-out');
const FRAME_ASPECT = 480 / 852;     // 录像是竖屏的；摄像头没写画面比例时取景框按这个比例
const blobs = {};
let currentCam = null, camLook = 'twin', camBack = null, camRoll = 0;
const rigOf = (c) => cameraRigs.find((g) => g.userData.cfg === c);
// 每一路的录像是一段一段的片段：回放数据是一整段，后端是一条事件一段。片段 c 在时间线上从 clipStart 开始
const clipStart = (feed, c) => starts[feed] + c.t0;
const covers = (feed, c, T) => T >= clipStart(feed, c) && T <= clipStart(feed, c) + c.duration - 0.05;
// 时间线走到 T 时这一路放哪个片段。几段重叠（两个人前后脚进门，各有一段）：先挑选中那个人的，再接着放手上这一段，都不是就放开始得最晚的
let stuck = {};
function clipAt(feed, T) {
  const hits = (feeds[feed]?.clips ?? []).filter((c) => !c.broken && covers(feed, c, T));
  const pick = hits.find((c) => c.person != null && c.person === tl.sel) ?? (hits.includes(stuck[feed]) ? stuck[feed] : hits[hits.length - 1]) ?? null;
  stuck[feed] = pick;
  return pick;
}
// 这一路画面里有人的各个时刻（时间线秒数）
const seenTimes = (feed) => [
  ...people.flatMap((p) => (p.legs ? p.legs.filter((l) => l.session.feed === feed).map((l) => l.a) : [feed === 'door' ? p.t.door0 : p.t.seen0])),
  ...anon.filter((s) => s.feed === feed).map((s) => s.start),
].filter((v) => v != null);
// 时间线这一刻这一路没有录像：跳到往后最近的一段（后面没有了就回到头一段）里最早有人的时刻前面一点
function jumpIntoClip(feed) {
  const list = feeds[feed]?.clips ?? [], c = list.find((x) => clipStart(feed, x) + x.duration > tl.T) ?? list[0];
  if (!c) return;
  const a = clipStart(feed, c), inside = seenTimes(feed).filter((v) => v >= a && v <= a + c.duration);
  seek(inside.length ? Math.max(a, Math.min(...inside) - 0.8) : a);
}
// 整段读进内存再播放：服务器不支持分段请求时也能拖动进度。读不到的片段记下来，不反复去读
const loadClip = (c) => blobs[c.src] ?? (blobs[c.src] = fetch(c.src).then((r) => (r.ok ? r.blob() : Promise.reject(new Error(`${r.status}`)))).then((b) => URL.createObjectURL(b))
  .catch((err) => { delete blobs[c.src]; c.broken = true; throw err; }));
function markCams() {
  for (const g of cameraRigs) {
    const on = g.userData.cfg === currentCam;
    g.userData.cone.material.opacity = currentCam ? (on ? 0.13 : 0.03) : 0.07;
    g.userData.edges.material.opacity = currentCam ? (on ? 0.85 : 0.25) : 0.5;
    g.userData.el.classList.toggle('on', on);
  }
  rowsEl.querySelectorAll('.tl-label.can-play').forEach((b) => b.classList.toggle('on', b.dataset.cam === currentCam?.id));
  $('cv-cams').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.cam === currentCam?.id));
}
$('cv-cams').innerHTML = cameras.filter((c) => feeds[c.feed]).map((c) => `<button data-cam="${c.id}" style="--c:${camColor(c)}">${camLabel(c)}</button>`).join('');
$('cv-cams').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => openCam(b.dataset.cam)));
function setLook(look) {
  camLook = look;
  camViewEl.dataset.look = look;
  $('cv-look').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.look === look));
}
$('cv-look').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => setLook(b.dataset.look)));
setLook(camLook);
// 取景框摆在画面正中（右边的包裹信息开着就让出来），尽量高，工具条贴在它下面。返回框的中心和高度，镜头照这个对
function layoutCamView() {
  const { clientWidth: w, clientHeight: h } = view;
  const aspect = currentCam.aspect ?? FRAME_ASPECT, bar = barEl.offsetHeight || 42;
  const beside = !info.hidden && !isStacked();      // 卡片在右边才要让；窄屏下它排在画面下面
  const x0 = 12, x1 = Math.max(x0 + 140, (beside ? info.getBoundingClientRect().left : w) - 12);
  const fh = Math.max(120, Math.min(h - bar - 32, (x1 - x0) / aspect)), fw = fh * aspect, cx = (x0 + x1) / 2, top = 12;
  Object.assign(frameEl.style, { left: `${cx - fw / 2}px`, top: `${top}px`, width: `${fw}px`, height: `${fh}px` });
  Object.assign($('cv-bar-wrap').style, { width: `${2 * cx}px`, top: `${top + fh + 8}px` });      // 工具条在这个宽度里居中，正好对着取景框
  return { cx, cy: top + fh / 2, fh };
}
// 这台摄像头在时间线这一刻的朝向：{ target, fov, roll }。固定的摄像头就是 config 里写的；手持拍的（moving）按录像里镜头的运动走，
// 录像开始前、结束后停在头一帧、末一帧的朝向上
function camPose(c) {
  const pos = new THREE.Vector3(...scaled(c.position));
  const fixed = () => ({ target: new THREE.Vector3(...scaled(c.target)), fov: c.fov, roll: c.roll ?? 0 });
  const motion = c.moving ? feeds[c.feed]?.motion : null;
  if (!motion) return fixed();
  // 镜头运动是照原录像一秒一秒记的：这一刻放的片段是从原录像第几秒切出来的（src0），就走到原录像的那一秒；
  // 这一刻没有片段，停在最近一段的头或尾。片段不是从那段录像里切的（真实的固定摄像头），用固定机位
  const off = (x) => Math.max(clipStart(c.feed, x) - tl.T, tl.T - clipStart(c.feed, x) - x.duration);
  const clip = clipAt(c.feed, tl.T) ?? feeds[c.feed].clips.reduce((best, x) => (!best || off(x) < off(best) ? x : best), null);
  if (!clip || clip.src0 == null) return fixed();
  const local = clamp(tl.T - clipStart(c.feed, clip), 0, clip.duration) + clip.src0;
  const at = clamp(local / motion.step, 0, motion.poses.length - 1), i = Math.min(Math.floor(at), motion.poses.length - 2), k = at - i;
  const [yaw, pitch, roll, fov] = motion.poses[i].map((v, n) => lerp(v, motion.poses[i + 1][n], k));
  const dir = new THREE.Vector3(Math.sin(deg(yaw)) * Math.cos(deg(pitch)), -Math.sin(deg(pitch)), -Math.cos(deg(yaw)) * Math.cos(deg(pitch)));
  return { target: pos.add(dir.multiplyScalar(pos.distanceTo(new THREE.Vector3(...scaled(c.target))))), fov, roll };
}
// 机位视角下三维画面用的竖直视场角：让摄像头自己的视场角正好撑满取景框的高度
const camFov = (fov = camPose(currentCam).fov) => THREE.MathUtils.radToDeg(Math.atan((Math.tan(deg(fov / 2)) * (view.clientHeight + pad.toT + pad.toB)) / pad.frame)) * 2;
async function openCam(id, look) {
  const c = cameras.find((x) => x.id === id);
  if (!c || !feeds[c.feed]) return;
  if (!currentCam) camBack = { pos: camera.position.toArray(), target: controls.target.toArray(), fov: camera.fov };   // 退出时回到进来前的视角
  else rigOf(currentCam).visible = true;
  currentCam = c;
  rigOf(c).visible = false;          // 镜头就在机身里：这台摄像头的机身和视锥先藏起来
  controls.enabled = false;
  document.body.classList.add('cam');
  camViewEl.hidden = false;
  camViewEl.style.setProperty('--c', camColor(c));
  if (look) setLook(look);
  measurePads();
  markCams();
  // 时间线这一刻这路没有录像的话，跳到有录像、有人的地方。录像由 syncVideo 按时间线换上
  if (!clipAt(c.feed, tl.T)) jumpIntoClip(c.feed);
  const pose = camPose(c);
  flyTo(scaled(c.position), pose.target.toArray(), camFov(pose.fov));
}
// back：要不要飞回进机位之前的视角（接着要飞去别处的就不用）
function closeCam(back = true) {
  if (!currentCam) return;
  rigOf(currentCam).visible = true;
  currentCam = null;
  controls.enabled = true;
  document.body.classList.remove('cam');
  camViewEl.hidden = true;
  video.pause();
  measurePads();
  if (back && camBack) flyTo(camBack.pos, camBack.target, camBack.fov);
  camBack = null;
  markCams();
}
const toggleCam = (id) => (currentCam?.id === id ? closeCam() : openCam(id));
$('cam-close').addEventListener('click', () => closeCam());
addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (!shot.hidden) shot.hidden = true; else if (currentCam) closeCam();
});
video.addEventListener('click', () => setPlaying(!tl.playing));
// 取景框里放不出录像时写什么
function outText(feed, clip) {
  if (clip) return clip.broken ? '这段录像读不到' : '录像读取中';
  const list = feeds[feed]?.clips ?? [];
  if (!list.length) return '这一路还没有录像';
  if (list.some((c) => c.broken && covers(feed, c, tl.T))) return '这段录像读不到';      // 文件不在（录像不随仓库走）或服务没给
  const next = list.find((c) => clipStart(feed, c) > tl.T), prev = [...list].reverse().find((c) => clipStart(feed, c) <= tl.T);
  return next ? `这一刻没有录像，下一段从 ${when(clipStart(feed, next))} 开始` : `这一刻没有录像，上一段到 ${when(clipStart(feed, prev) + prev.duration)} 结束`;
}
let wanted = null;     // 正在读、读好要换上的片段
function syncVideo() {
  if (!currentCam) return;
  const feed = currentCam.feed, clip = clipAt(feed, tl.T);
  if (clip && video.dataset.clip !== clip.src && wanted !== clip.src) {
    wanted = clip.src;
    loadClip(clip).then((url) => {
      if (wanted !== clip.src) return;
      video.dataset.clip = clip.src;
      video.src = url;
    }, () => { if (wanted === clip.src) wanted = null; });
    // 顺手把下一段也读进来，换片段时不用等
    const list = feeds[feed].clips, next = list[list.indexOf(clip) + 1];
    if (next && !next.broken) loadClip(next).catch(() => {});
  }
  // 换片段、还没读好的时候把画面盖住，不让上一段的画面留在框里
  const ready = !!clip && video.dataset.clip === clip.src && video.readyState >= 1;
  if (camOut.hidden !== ready) camOut.hidden = ready;
  if (!ready) {
    const text = outText(feed, clip);
    if (camOut.textContent !== text) camOut.textContent = text;
    if (!video.paused) video.pause();
    return;
  }
  const want = clamp(tl.T - clipStart(feed, clip), 0, clip.duration - 0.05), run = tl.playing && !scrub;
  if (video.playbackRate !== tl.speed) video.playbackRate = tl.speed;
  if (Math.abs(video.currentTime - want) > (run ? 0.25 : 0.04) && !video.seeking) video.currentTime = want;
  if (run && video.paused) video.play().catch(() => {});
  if (!run && !video.paused) video.pause();
}

function sessionLinks(shelfId, level) {
  const list = [...live, ...anon].filter((x) => x.kind === 'shelf' && x.shelf === shelfId && x.level === level);
  if (!list.length) return '<p class="muted">该层暂无交互会话</p>';
  // 一个人一行：先进门、后取件，各一个按钮，颜色跟摄像头走
  const link = (s, text) => `<button class="session-link" data-session="${s.id}" style="--c:${camColor(camOfFeed(s.feed))}" title="会话 ${s.id}">${camOfFeed(s.feed).id} ${text}</button>`;
  // 后端只知道这一层有人伸过手，不知道拿的是哪一件：不说成「取过件」
  return `<div class="info-sub">${absolute() ? '这一层有过交互的人，点开看回放' : '在这一层取过件的人，点开看回放'}</div>` + list.map((x) => {
    const p = personOf(x);
    return `<div class="session-row"><b>${p ? esc(p.name) : '未识别'}</b>${p?.door ? link(p.door, '进门') : ''}${link(x, absolute() ? '交互' : '取件')}</div>`;
  }).join('');
}
// 点会话：选中这个人，时间线跳到会话开头前面一点，进那一路的机位看录像
function playSession(id) {
  const s = sessionById.get(id);
  if (!s) return;
  const p = personOf(s);
  if (p) selectPerson(p.key);
  seek(starts[s.feed] + s.start - (s.kind === 'shelf' ? 1.2 : 0.6));
  setPlaying(true);
  openCam(camOfFeed(s.feed).id, 'video');
}
function bindSessionLinks(root) {
  root.querySelectorAll('[data-session]').forEach((b) => b.addEventListener('click', (e) => {
    e.stopPropagation();
    playSession(b.dataset.session);
  }));
}

// 每一帧：按时间线摆每个人
const mixYaw = (a, b, w) => a + (((b - a + Math.PI * 3) % (Math.PI * 2)) - Math.PI) * w;   // 从朝向 a 沿近的那一边转向 b，转 w 成
// 一个人这一刻的样子：位置 x、z，朝向 yaw，走没走动，是不是推算的（ghost，灰色半透明），标签上的字，正伸手的那次会话（reach）
const blank = (p) => ({ walking: true, ghost: false, warn: false, fade: 1, color: FEED_COLORS.shelf, text: p.name, reach: null });
// 人在路径的 s 处。aside：让到行进方向右手边几成（停留的人把路留给后面的人）；back：正往回走，脸朝反方向
function onPath(p, o, s, aside = 0, back = false) {
  const at = pointAt(p.path, s);
  o.x = at.pos.x - at.dir.z * aside * STEP_ASIDE / K;
  o.z = at.pos.z + at.dir.x * aside * STEP_ASIDE / K;
  o.yaw = Math.atan2(at.dir.x, at.dir.z) + (back ? Math.PI : 0);
  return o;
}
// 回放数据：门口那段照路径走，货架画面里照算法的轨迹走
function poseReplay(p, T) {
  const st = stateAt(p, p.t, T, p.lostFor);
  if (!st) return null;
  const o = blank(p), { path } = p;
  if (st.phase === 'shelf') {
    // 货架摄像头画面里：照轨迹走。走动时朝前进的方向，站住了朝货架；拿前后各 0.4 秒的位置差判断，两种朝向之间平滑过渡
    const tr = p.track, tau = T - starts.shelf, at = trackAt(tr, tau), move = trackAt(tr, tau + 0.4).sub(trackAt(tr, tau - 0.4));
    const w = THREE.MathUtils.smoothstep((move.length() * K) / 0.8, 0.12, 0.35), toShelf = Math.atan2(tr.face.x, tr.face.z);
    o.x = at.x; o.z = at.z;
    o.yaw = w > 0 ? mixYaw(toShelf, Math.atan2(move.x, move.z), w) : toShelf;
    o.walking = w > 0.5;
    if (st.reach) { o.reach = p.shelf; o.walking = false; o.yaw = toShelf; o.text = `${p.name} · 取件 ${shelfLabel(p.shelf)}`; }
    else if (st.hidden) { o.ghost = true; o.text = `${p.name} · 被挡住`; }
    else {
      const wrong = p.mislabel.find(([from]) => tau >= from);
      if (wrong) { o.warn = true; o.text = `${p.name} · 算法标成 ${wrong[1]}`; }
      else if (p.verdict === 'review') { o.warn = true; o.text = `${p.name} · 待复核`; }
    }
    return o;
  }
  if (st.phase === 'door') { o.color = FEED_COLORS.door; return onPath(p, o, lerp(path.sA, path.sB, st.k)); }
  o.ghost = true;
  if (st.phase === 'blind') {
    const b = blindProgress(p.stats, st.k, p.waitAt);
    o.walking = !b.waiting;
    o.text = `${p.name} · ${b.waiting ? '推算：途中停留' : '推算位置'}`;
    return onPath(p, o, lerp(path.sB, path.sE, b.s), b.aside);
  }
  o.fade = 1 - st.k;
  o.text = `${p.name} · 去向未知`;
  return onPath(p, o, lerp(path.sB, path.length, st.k));
}
// 后端数据：摄像头拍到的各段照实画；两段之间没有画面，位置是推算的
function poseOnLegs(p, T) {
  const st = legState(p.legs, T, p.lostFor);
  if (!st) return null;
  const o = blank(p), { path } = p;
  // 站在货架前，脸朝货架
  const stand = () => Object.assign(o, { x: p.track.pts[0].pos.x, z: p.track.pts[0].pos.z, yaw: Math.atan2(p.track.face.x, p.track.face.z), walking: false });
  if (st.phase === 'in') { o.color = FEED_COLORS.door; return onPath(p, o, lerp(path.sA, path.sB, st.k)); }
  if (st.phase === 'out') { o.color = FEED_COLORS.door; o.text = `${p.name} · 离开`; return onPath(p, o, lerp(path.sB, path.sA, st.k), 0, true); }
  if (st.phase === 'reach') { o.reach = st.leg.session; o.text = `${p.name} · 取件 ${shelfLabel(o.reach)}`; return stand(); }
  o.ghost = true;
  if (st.phase === 'lost') { o.fade = 1 - st.k; o.text = `${p.name} · 去向未知`; return onPath(p, o, lerp(path.sB, path.length, st.k)); }
  // 两段之间。from 结束时、to 开始时人在路径的哪一处：货架前是路径的尽头，门口那一路是看得见的那一段的两头
  const A = st.from, B = st.to, gap = B.a - A.b;
  const ends = (L, last) => (L.kind === 'reach' ? path.sE : (L.kind === 'in') === last ? path.sB : path.sA);
  o.text = `${p.name} · 推算位置`;
  if (A.kind === 'in' && B.kind === 'reach') {
    // 进门到在货架前被拍到：间隔明显比走过去要的时间长，就是途中停留过
    const b = blindProgress(p.t.gapTo === B ? p.stats : gapStats({ gap }, p.blind), st.k, p.waitAt);
    o.walking = !b.waiting;
    if (b.waiting) o.text = `${p.name} · 推算：途中停留`;
    return onPath(p, o, lerp(path.sB, path.sE, b.s), b.aside);
  }
  if (A.kind === 'in' && B.kind === 'out') {
    const b = outAndBack(gap, Math.max(0.2, ((path.length - path.sB) * K) / WALK), st.k);
    o.walking = !b.waiting;
    return onPath(p, o, lerp(path.sB, path.length, b.s), 0, b.back);
  }
  // 其余：在原地等到非走不可再动身（取完件在货架前待着，快到被拍到离开的时刻才往门口走）
  const s0 = ends(A, true), s1 = ends(B, false), b = lateDepart(gap, (Math.abs(s1 - s0) * K) / WALK, st.k);
  if (A.kind === 'reach' && (b.waiting || s0 === s1)) return stand();
  o.walking = !b.waiting;
  return onPath(p, o, lerp(s0, s1, b.s), 0, s1 < s0);
}
function updateJourney() {
  const T = tl.T, hot = new Set();
  for (const p of people) {
    const fig = p.figure, u = fig.userData, o = p.legs ? poseOnLegs(p, T) : poseReplay(p, T);
    fig.visible = !!o;
    if (!o) continue;
    fig.position.set(o.x, walkAt(o.x, o.z), o.z);
    fig.rotation.y = o.yaw;
    if (o.reach) {
      // 面朝货架，手臂伸向该层中间高度，带轻微来回
      const top = shelfSpec.levels[clamp(o.reach.level, 1, shelfSpec.levels.length) - 1] * K;
      u.shoulder.rotation.x = -Math.atan2(0.57, 1.36 - top - 0.15) + Math.sin(T * 6) * 0.08;
      if (o.reach.known !== false) hot.add(`${o.reach.shelf}-${o.reach.level}`);
    } else u.shoulder.rotation.x = o.walking ? Math.sin(T * 7) * 0.35 : 0;
    const color = o.ghost ? INFER : o.color;
    u.mat.color.set(color);
    u.mat.opacity = o.ghost ? 0.4 * o.fade : 0.92;
    u.hand.visible = !!o.reach;
    for (const m of u.meshes) m.castShadow = !o.ghost;
    const el = u.label.element;
    if (el.textContent !== o.text) el.textContent = o.text;
    el.classList.toggle('ghost', o.ghost);
    el.style.background = o.ghost ? '' : o.warn ? WARN : color;
    el.style.opacity = o.ghost ? Math.max(0.3, o.fade) : 1;
  }
  // 没认出是谁的货架交互：不画人，只亮那一层
  for (const s of anon) if (s.kind === 'shelf' && s.known !== false && T >= s.start && T <= s.end) hot.add(`${s.shelf}-${s.level}`);
  // 有人伸手时，对应的层亮起来、一闪一闪
  if (hot.size !== lit.size || [...hot].some((k) => !lit.has(k))) {
    lit.clear();
    for (const k of hot) lit.add(k);
    paintLayers();
  }
  const pulse = 0.22 + 0.2 * (0.5 + 0.5 * Math.sin(performance.now() / 120));
  for (const k of lit) { const band = layerBands.get(k); if (band) band.material.opacity = pulse; }
  playheadEl.style.left = `${((T - tl.range[0]) / (tl.range[1] - tl.range[0])) * 100}%`;
  followPlayhead(T);
  const text = when(T);
  if (timeEl.textContent !== text) timeEl.textContent = text;
}

// 显示开关：人物路径、摄像头视锥、尺寸标注
const layers = { paths: true, cams: true, dims: false };
function applyLayers() {
  pathGroup.visible = layers.paths;
  for (const g of cameraRigs) { g.userData.cone.visible = layers.cams; g.userData.edges.visible = layers.cams; }
  dims.visible = layers.dims;
  $('legend').hidden = !layers.dims;
  document.querySelectorAll('[data-layer]').forEach((b) => b.classList.toggle('on', layers[b.dataset.layer]));
}
document.querySelectorAll('[data-layer]').forEach((b) => b.addEventListener('click', () => {
  layers[b.dataset.layer] = !layers[b.dataset.layer];
  applyLayers();
}));
applyLayers();
buildJourney();
seek(tl.range[0]);
setPlaying(true);

// 两种外观：精模、白模（同一场景统一灰白材质）
let mode = 'fine';
function setMode(next) {
  mode = next;
  applyLook(mode === 'fine' ? 'fine' : 'clay');
  scene.background.set(mode === 'model' ? '#f3f3f1' : '#eef1f5');
  document.querySelectorAll('[data-mode]').forEach((b) => b.classList.toggle('on', b.dataset.mode === mode));
}
document.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
setMode('fine');

// 左边的控制面板、右边的包裹信息浮在三维画面上，会挡住画面两侧：把画面中心挪到两块面板之间剩下的那一块，面板开合时平滑挪过去。
// 机位视角下画面中心对准取景框的中心（上下也要挪）。l、r、t、b 是眼下四边各让出多少像素，toL 这些是要让到多少；frame 是取景框的高度
const pad = { l: 0, r: 0, t: 0, b: 0, toL: 0, toR: 0, toT: 0, toB: 0, frame: 0 };
function measurePads() {
  const { clientWidth: w, clientHeight: h } = view;
  if (currentCam) {
    const f = layoutCamView();
    Object.assign(pad, { toL: Math.max(0, 2 * f.cx - w), toR: Math.max(0, w - 2 * f.cx), toT: Math.max(0, 2 * f.cy - h), toB: Math.max(0, h - 2 * f.cy), frame: f.fh });
    return;
  }
  const stacked = isStacked(), top = $('top');     // 堆叠布局下面板不在两侧
  pad.toL = stacked || top.classList.contains('folded') ? 0 : top.getBoundingClientRect().right;
  pad.toR = stacked || info.hidden ? 0 : w - info.getBoundingClientRect().left;
  pad.toT = pad.toB = pad.frame = 0;
}
function applyPads() {
  const { clientWidth: w, clientHeight: h } = view;
  if (w && h) camera.setViewOffset(w + pad.l + pad.r, h + pad.t + pad.b, pad.r, pad.b, w, h);
}
// 面板开合、窗口变了以后：重新量一遍；在机位视角里，视场角也跟着取景框的大小重算
function relayout(now = false) {
  syncCard();
  measurePads();
  if (now) { Object.assign(pad, { l: pad.toL, r: pad.toR, t: pad.toT, b: pad.toB }); applyPads(); }
  if (!currentCam) return;
  if (tween) tween.fTo = camFov();
}
// 堆叠布局（不到 760 px，和样式表里是同一条线）：详情卡片排在三维画面和时间线之间，不在画面右边
function isStacked() { return matchMedia('(max-width: 760px)').matches; }
// 详情卡片开合、内容变了以后：关闭按钮跟着显示，卡片的高度写进 --card。堆叠布局下三维画面的下边界照这个让（见样式表），别的布局用不到
function syncCard() {
  $('info-close').hidden = info.hidden;
  document.documentElement.style.setProperty('--card', `${info.hidden ? 0 : info.offsetHeight}px`);
}
$('info-close').addEventListener('click', () => select(null));
// 左上面板可以收起。堆叠布局下默认收起，不挡画面；窗口宽度跨过这条线时跟着收起或展开
const setFolded = (on) => { $('top').classList.toggle('folded', on); $('fold').textContent = on ? '展开' : '收起'; relayout(); };
$('fold').addEventListener('click', () => setFolded(!$('top').classList.contains('folded')));
const phone = matchMedia('(max-width: 760px)');
phone.addEventListener('change', (e) => setFolded(e.matches));
setFolded(phone.matches);

// ---------- 事件详情（后端数据） ----------
// 点时间线上的一条、或者带着 ?event=事件号 打开：右边列出这条事件，货架交互带 5 张关键帧
const shot = $('shot');
function openShot(url, caption) {
  shot.querySelector('img').src = url;
  shot.querySelector('figcaption').textContent = caption;
  shot.hidden = false;
}
shot.addEventListener('click', () => { shot.hidden = true; });
const ACTION = { door: '进门', exit: '离开' };
// jump：时间线跳到这条事件开头前面一点，接着播
function showEvent(eid, { jump = true } = {}) {
  const s = sessionById.get(`e${eid}`), d = data.events?.get(eid);
  if (!s || !d) return false;
  const p = personOf(s), cam = camOfFeed(s.feed), e = d.event;
  if (p && p.key !== tl.sel) selectPerson(p.key);
  if (selected) setEmissive(selected, '#000');
  selected = null;
  showLayer(s.kind === 'shelf' && s.known !== false ? `${s.shelf}-${s.level}` : null);
  if (jump) { seek(s.start - (s.kind === 'shelf' ? 1.2 : 0.6)); setPlaying(true); }
  const ended = (Date.parse(e.ended_at) - data.origin) / 1000;
  info.hidden = false;
  info.innerHTML = `
    <div class="info-head">${s.kind === 'shelf' ? `货架 ${esc(s.shelfRaw ?? s.shelf)} · 第 ${esc(s.level)} 层` : ACTION[s.kind]} · 事件 ${eid}</div>
    <dl>
      <dt>人物</dt><dd class="who">${d.person?.cover_available ? `<img src="${esc(d.person.cover_url)}" alt="">` : ''}${p ? esc(p.name) : '未识别'}</dd>
      <dt>摄像头</dt><dd>${esc(camLabel(cam))}${e.camera_id !== cam.id ? `（后端编号 ${esc(e.camera_id)}）` : ''}</dd>
      <dt>时间</dt><dd>${clockText(s.start)} – ${clockText(ended)}</dd>
      <dt>时长</dt><dd>${secs(e.duration_ms / 1000)}</dd>
    </dl>
    ${s.frames?.length ? `<div class="info-sub">关键帧</div><div class="frames">${s.frames.map((f) => `<button data-frame="${f.index}" title="${clockText(f.t)}"><img src="${esc(f.url)}" alt="关键帧 ${f.index}"></button>`).join('')}</div>` : ''}
    ${feeds[s.feed].clips.some((c) => c.eid === eid) ? `<button class="session-link wide" data-session="${s.id}" style="--c:${camColor(cam)}">${cam.id} 看这段录像</button>` : '<p class="muted">这条事件的录像不可用</p>'}`;
  bindSessionLinks(info);
  // 点一张关键帧：时间线停到这一帧的时刻，放大看
  info.querySelectorAll('[data-frame]').forEach((b) => b.addEventListener('click', () => {
    const f = s.frames.find((x) => String(x.index) === b.dataset.frame);
    seek(f.t);
    setPlaying(false);
    openShot(f.url, `事件 ${eid} · 关键帧 ${f.index} · ${clockText(f.t)}`);
  }));
  relayout();
  return true;
}
let toastTimer = 0;
function toast(text) {
  const el = $('toast');
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 4200);
}

// ---------- 数据来源 ----------
// 左上「数据」一栏：后端、回放两个按钮，下面一行小字是眼下的状态。读后端时每隔几秒查一次有没有新事件，有就把人物行程这一层重建，场景和镜头不动
let pollFails = 0, checkedAt = data.mode === 'api' && !data.down ? Date.now() : 0, fresh = null, polling = false;
function renderSource() {
  document.querySelectorAll('[data-source]').forEach((b) => b.classList.toggle('on', b.dataset.source === data.mode));
  const down = data.mode === 'api' && (pollFails >= 2 || !!data.down);
  let text = '';
  if (down) text = '拉取中断';
  else if (data.mode === 'api') text = live.length || anon.length ? `${data.seeded ? '回放上报 · ' : ''}更新于 ${clockOf(checkedAt)}` : '还没有事件';
  else if (wantSource !== 'replay' && data.note) text = `${data.note}，用的是回放`;
  if (down && query.get('embed') === 'card' && window.self !== window.top) {
    window.parent.postMessage({ type: 'twin:error', reason: 'api' }, location.origin);
  }
  $('src-note').textContent = text;
  $('src-note').classList.toggle('bad', down);
  $('src-new').hidden = fresh == null;
}
// 换上一份新数据。两份都有共同时钟时，播放头留在原来那一刻
function applyData(next) {
  const at = data.clock === 'absolute' && next.clock === 'absolute' ? data.origin + tl.T * 1000 : null;
  data = next;
  ({ sessions, feeds, presences, switches } = next);
  buildJourney();
  seek(at == null ? tl.range[0] : (at - next.origin) / 1000);
  renderSource();
}
// 再取一遍数据。eventId：以哪条事件所在的那一批为内容（不给就是最近一批）；follow：有新事件时把播放头移到它前面
async function refresh({ eventId = data.anchor, follow = false } = {}) {
  const before = data.newest, next = await loadData({ source: wantSource, eventId });
  if (next.mode === 'api' && !next.down) checkedAt = Date.now();
  applyData(next);
  if (!follow || next.mode !== 'api' || !tl.playing) return;
  // 新来的事件里最早的一条：选中这个人，从它开头前面一点播起
  const added = [...live, ...anon].filter((s) => before == null || s.eid > before).sort((a, b) => a.start - b.start)[0];
  if (!added) return;
  const p = personOf(added);
  if (p) selectPerson(p.key);
  seek(added.start - (added.kind === 'shelf' ? 1.2 : 0.6));
}
async function poll() {
  if (polling || document.hidden || wantSource === 'replay') return;      // 指定只用回放时不碰后端；页面在后台时不查
  polling = true;
  try {
    const id = await newestEventId();
    pollFails = 0;
    checkedAt = Date.now();
    if (data.mode === 'api') data.down = false;
    if (id != null && id !== data.newest) {
      // 正看着链接指定的那条事件：不自动换走，给一个入口
      if (data.mode === 'api' && data.anchor != null) fresh = id; else await refresh({ follow: true });
    }
  } catch { pollFails++; }
  polling = false;
  renderSource();
}
async function setSource(mode) {
  wantSource = mode;
  const url = new URL(location.href);
  url.searchParams.set('source', mode);
  url.searchParams.delete('event');
  history.replaceState(null, '', url);
  pollFails = 0;
  fresh = null;
  select(null);
  await refresh({ eventId: null });
}
document.querySelectorAll('[data-source]').forEach((b) => b.addEventListener('click', () => setSource(b.dataset.source)));
$('src-new').addEventListener('click', async () => {
  const url = new URL(location.href);
  url.searchParams.delete('event');
  history.replaceState(null, '', url);
  fresh = null;
  select(null);
  await refresh({ eventId: null, follow: true });
});
setInterval(poll, apiCfg.poll * 1000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
renderSource();
// 带着事件号打开：定位到这条事件；后端没有这条，照常显示并提示
if (data.mode === 'api' && data.anchor != null) showEvent(data.anchor);
else if (query.get('event') && data.note === '事件不存在') toast(`事件 ${query.get('event')} 不存在`);

window.__twin = {
  scene, world, env, camera, controls, parcels, views, config: S, soffitAt,
  setMode,
  timeline: tl, get people() { return people; }, get anon() { return anon; }, get data() { return data; }, sees, seek, setPlaying, selectPerson, openCam, closeCam, setLook, cam: () => currentCam, pad, retime, layers, applyLayers, frame,
  refresh, poll, setSource, showEvent, clipAt, lit,
};

// 被外层页面（H5 设备详情页的「视频查看」）嵌在卡片里时：外层时间轴用 postMessage 把时刻传进来
window.addEventListener('message', (e) => {
  if (window.self === window.top || e.source !== window.parent) return;
  const msg = e.data;
  if (!msg || typeof msg !== 'object') return;
  if (msg.type === 'twin:seek') {
    // 录像内偏移（ms）+ 录像开始钟点 → 时间线秒数：有共同时钟按 data.origin 换算，回放数据直接按秒
    const ms = Number(msg.ms) || 0, zero = msg.startedAt ? Date.parse(msg.startedAt) : NaN;
    setPlaying(false);
    seek(absolute() && Number.isFinite(zero) ? (zero + ms - data.origin) / 1000 : ms / 1000);
  } else if (msg.type === 'twin:play') setPlaying(!!msg.on);
});
if (window.self !== window.top) window.parent.postMessage({ type: 'twin:ready', mode: data.mode }, '*');

// ---------- 渲染循环 ----------
function resize() {
  const { clientWidth: w, clientHeight: h } = view;
  if (!w || !h) return;
  renderer.setSize(w, h);
  labelRenderer.setSize(w, h);
  // 窗口尺寸变了直接到位，不做过渡
  relayout(true);
}
// 时间线停在页面底部，三维画面占它上面的部分；时间线高度变了，画面跟着让
new ResizeObserver(resize).observe(view);
new ResizeObserver(() => document.documentElement.style.setProperty('--tl', `${timelineEl.offsetHeight}px`)).observe(timelineEl);
new ResizeObserver(sizeTimeline).observe(tlScroll);
new ResizeObserver(syncCard).observe(info);      // 卡片里的文字折行了、窗口宽度变了，高度也会变
resize();
camera.position.set(...overviewPose()[0]);
controls.target.set(...overviewPose()[1]);

// 一帧：dt 是这一帧过了多少秒。也挂在 __twin.frame 上，页面在后台不刷新时可以手动推进（调试用）
function frame(dt) {
  if (pad.l !== pad.toL || pad.r !== pad.toR || pad.t !== pad.toT || pad.b !== pad.toB) {
    const k = 1 - Math.exp(-dt * 9), ease = (a, b) => (Math.abs(b - a) < 0.5 ? b : lerp(a, b, k));
    Object.assign(pad, { l: ease(pad.l, pad.toL), r: ease(pad.r, pad.toR), t: ease(pad.t, pad.toT), b: ease(pad.b, pad.toB) });
    applyPads();
  }
  if (tween) {
    tween.t = Math.min(1, tween.t + dt / 0.9);
    const k = 1 - Math.pow(1 - tween.t, 3);
    camera.position.lerpVectors(tween.from, tween.to, k);
    controls.target.lerpVectors(tween.tFrom, tween.tTo, k);
    camera.fov = tween.fFrom + (tween.fTo - tween.fFrom) * k;
    camera.updateProjectionMatrix();
    if (tween.t === 1) tween = null;
  }
  if (tl.playing && !scrub) {
    tl.T += dt * tl.speed;
    if (tl.T >= tl.range[1]) tl.T = tl.range[0];
  }
  updateJourney();
  syncVideo();
  // 机位视角下镜头锁在摄像头的位置上，不交给轨道控制器（它会把仰角卡在水平以下，朝上拍的机位就对不准）。
  // 朝向、视场角、歪斜每帧朝这一刻该有的值靠过去：手持拍的录像镜头在动，孪生的镜头跟着动；飞进机位的那一下由 tween 管
  const pose = currentCam ? camPose(currentCam) : null, ease = 1 - Math.exp(-dt * 10);
  if (pose && !tween) {
    controls.target.lerp(pose.target, ease);
    const fov = camFov(pose.fov);
    if (Math.abs(camera.fov - fov) > 1e-3) { camera.fov = lerp(camera.fov, fov, ease); camera.updateProjectionMatrix(); }
  }
  if (currentCam) camera.lookAt(controls.target); else controls.update();
  const rollTo = deg(pose?.roll ?? 0);
  camRoll = Math.abs(rollTo - camRoll) < 1e-4 ? rollTo : lerp(camRoll, rollTo, 1 - Math.exp(-dt * 6));
  if (camRoll) camera.rotateZ(camRoll);
  renderer.render(scene, camera);
  spreadNames(dt);
  labelRenderer.render(scene, camera);
}
// 人头顶的标签会压住别的标签（另一个人的、货架和摄像头的名字、路径上的说明）：压住了就往上让，让到不压为止。
// 别的标签不动，只挪人的；从画面上靠下的人排起，慢慢挪过去，免得跳
const nameAt = new THREE.Vector3();
function spreadNames(dt) {
  const box = view.getBoundingClientRect(), placed = [];
  for (const el of labelRenderer.domElement.children) {
    if (el.classList.contains('person')) continue;
    const r = el.getBoundingClientRect();
    if (r.width) placed.push({ x: (r.left + r.right) / 2 - box.left, y: (r.top + r.bottom) / 2 - box.top, w: r.width, h: r.height });
  }
  const shown = people.filter((p) => p.figure.visible).map((p) => {
    const label = p.figure.userData.label, el = label.element;
    label.getWorldPosition(nameAt).project(camera);
    return { label, w: el.offsetWidth, h: el.offsetHeight, x: (nameAt.x * 0.5 + 0.5) * view.clientWidth, y: (-nameAt.y * 0.5 + 0.5) * view.clientHeight };
  }).sort((p, q) => q.y - p.y);
  for (const a of shown) {
    const y0 = a.y;
    for (let pass = 0; pass < 4; pass++) for (const b of placed) {
      const need = (a.h + b.h) / 2 + 3;
      if (Math.abs(a.x - b.x) < (a.w + b.w) / 2 + 4 && Math.abs(b.y - a.y) < need) a.y = b.y - need;
    }
    placed.push(a);
    const to = 0.5 + (a.h ? (y0 - a.y) / a.h : 0), now = a.label.center.y;
    a.label.center.y = Math.abs(to - now) < 0.01 ? to : lerp(now, to, 1 - Math.exp(-dt * 12));
  }
}
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => frame(Math.min(clock.getDelta(), 0.1)));
