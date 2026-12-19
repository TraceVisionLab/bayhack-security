import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import * as THREE from "three";
import { Box, Camera, ChevronLeft, Crosshair, Eye, PersonStanding, RotateCw, Ruler } from "lucide-react";
import { getEvent } from "../api/client";
import { IconButton, Tag } from "../components/ui";
import { eventTypeLabel, rangeLabel } from "../format";
import type { StationEvent } from "../api/types";

type ViewName = "overview" | "shelf" | "cam1" | "cam2";
type Mode = "detailed" | "wireframe";

const VIEW_LABEL: Record<ViewName, string> = {
  overview: "总览",
  shelf: "正对货架 A",
  cam1: "CAM-1 门口",
  cam2: "CAM-2 货架",
};

// Numbered in walking order: the door first (CAM-1), then the shelf (CAM-2).
const CAM_POS = {
  cam1: new THREE.Vector3(-2.75, 2.35, 2.85),
  cam2: new THREE.Vector3(2.85, 2.6, -1.15),
};
const HOME_TARGET = new THREE.Vector3(0, 0.85, -0.15);

/** Clean white pill label with a small accent dot — architectural drawing style. */
function makeLabel(text: string, accent = "#1463e0"): THREE.Sprite {
  const canvas = document.createElement("canvas");
  canvas.width = 640; canvas.height = 120;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "rgba(255,255,255,0.96)";
  ctx.beginPath(); ctx.roundRect(4, 18, 632, 84, 42); ctx.fill();
  ctx.strokeStyle = "rgba(150,175,205,0.85)"; ctx.lineWidth = 3; ctx.stroke();
  ctx.fillStyle = accent;
  ctx.beginPath(); ctx.arc(52, 60, 11, 0, Math.PI * 2); ctx.fill();
  ctx.font = "600 38px system-ui, sans-serif";
  ctx.fillStyle = "#22374f"; ctx.textAlign = "left"; ctx.textBaseline = "middle";
  ctx.fillText(text, 84, 62);
  const tex = new THREE.CanvasTexture(canvas);
  tex.anisotropy = 4;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false }));
  sprite.scale.set(1.3, 0.25, 1);
  return sprite;
}

/** Thin frustum: just the 4 edges + far rectangle, no fill clutter. */
function frustumLines(from: THREE.Vector3, target: THREE.Vector3, color: number) {
  const dir = target.clone().sub(from).normalize();
  const right = new THREE.Vector3().crossVectors(dir, new THREE.Vector3(0, 1, 0)).normalize();
  const up = new THREE.Vector3().crossVectors(right, dir).normalize();
  const dist = 3.1;
  const center = from.clone().add(dir.clone().multiplyScalar(dist));
  const hw = 1.35, hh = 0.85;
  const corners = [
    center.clone().add(right.clone().multiplyScalar(-hw)).add(up.clone().multiplyScalar(hh)),
    center.clone().add(right.clone().multiplyScalar(hw)).add(up.clone().multiplyScalar(hh)),
    center.clone().add(right.clone().multiplyScalar(hw)).add(up.clone().multiplyScalar(-hh)),
    center.clone().add(right.clone().multiplyScalar(-hw)).add(up.clone().multiplyScalar(-hh)),
  ];
  const pts: THREE.Vector3[] = [];
  for (const c of corners) pts.push(from, c);
  for (let i = 0; i < 4; i++) pts.push(corners[i], corners[(i + 1) % 4]);
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  return new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.5 }));
}

interface SceneHandle {
  camera: THREE.PerspectiveCamera;
  claySwaps: { mesh: THREE.Mesh; mat: THREE.Material }[];
  clayMat: THREE.Material;
  labels: THREE.Object3D[];
  frustums: THREE.Object3D[];
  personArm: THREE.Group;
  personHead: THREE.Mesh;
  target: THREE.Vector3;
  orbit: { az: number; polar: number; dist: number };
  render: () => void;
}

export default function TwinPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const eventId = params.get("event");
  const mountRef = useRef<HTMLDivElement | null>(null);
  const sceneRef = useRef<SceneHandle | null>(null);
  const [view, setView] = useState<ViewName>("overview");
  const [mode, setMode] = useState<Mode>("detailed");
  const [showFrustum, setShowFrustum] = useState(true);
  const [showDims, setShowDims] = useState(true);
  const [autoRotate, setAutoRotate] = useState(false);
  const [event, setEvent] = useState<StationEvent | null>(null);
  const [personLabel, setPersonLabel] = useState("P001 · 人物未确定");

  useEffect(() => {
    if (!eventId) return;
    let cancelled = false;
    getEvent(eventId).then((bundle) => {
      if (cancelled) return;
      setEvent(bundle.event);
      setPersonLabel(`${bundle.event.person_id ?? "未知人员"} · ${eventTypeLabel(bundle.event.event_type)}`);
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [eventId]);

  const shelfLevel = event?.shelf_level ?? 3;

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xeef3fa);
    scene.fog = new THREE.Fog(0xeef3fa, 11, 20);

    const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 60);
    camera.position.set(5.3, 4.3, 6.3);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.12;
    mount.appendChild(renderer.domElement);
    renderer.domElement.className = "twin-canvas";

    // bright showroom lighting: soft hemisphere + one shadow key + cool rim
    scene.add(new THREE.HemisphereLight(0xffffff, 0xb9cadd, 1.15));
    const key = new THREE.DirectionalLight(0xffffff, 2.4);
    key.position.set(4.5, 7, 3.5);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    key.shadow.camera.left = -6; key.shadow.camera.right = 6;
    key.shadow.camera.top = 6; key.shadow.camera.bottom = -6;
    key.shadow.camera.far = 22;
    key.shadow.bias = -0.0004;
    key.shadow.radius = 4;
    scene.add(key);
    const rim = new THREE.DirectionalLight(0xbcd6ff, 0.7);
    rim.position.set(-5, 3.5, -4);
    scene.add(rim);

    const claySwaps: { mesh: THREE.Mesh; mat: THREE.Material }[] = [];
    const clayMat = new THREE.MeshStandardMaterial({ color: 0xf6f9fc, roughness: 0.92, metalness: 0 });
    const std = (color: number, opts: Partial<THREE.MeshStandardMaterialParameters> = {}) =>
      new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0.05, ...opts });
    const addMesh = (mesh: THREE.Mesh) => {
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      claySwaps.push({ mesh, mat: mesh.material as THREE.Material });
      scene.add(mesh);
      return mesh;
    };
    const box = (parent: THREE.Object3D, w: number, h: number, d: number, x: number, y: number, z: number, material: THREE.Material) => {
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
      mesh.position.set(x, y, z);
      mesh.castShadow = true; mesh.receiveShadow = true;
      claySwaps.push({ mesh, mat: material });
      parent.add(mesh);
      return mesh;
    };
    const tube = (parent: THREE.Object3D, a: THREE.Vector3, b: THREE.Vector3, r: number, material: THREE.Material) => {
      const dir = b.clone().sub(a);
      const len = dir.length();
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(r, r, len, 12), material);
      mesh.position.copy(a).add(dir.multiplyScalar(0.5));
      mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
      mesh.castShadow = true;
      claySwaps.push({ mesh, mat: material });
      parent.add(mesh);
      return mesh;
    };
    const line = (pts: THREE.Vector3[], color: number, opacity = 0.9) => {
      const geo = new THREE.BufferGeometry().setFromPoints(pts);
      const l = new THREE.Line(geo, new THREE.LineBasicMaterial({ color, transparent: true, opacity }));
      scene.add(l);
      return l;
    };
    const lineSegs = (pts: THREE.Vector3[], color: number, opacity = 0.9) => {
      const geo = new THREE.BufferGeometry().setFromPoints(pts);
      const l = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color, transparent: true, opacity }));
      scene.add(l);
      return l;
    };

    // ---- floor: porcelain slab + faint architectural grid
    const floor = new THREE.Mesh(new THREE.BoxGeometry(8.4, 0.1, 6.4), std(0xe7edf5, { roughness: 0.95 }));
    floor.position.y = -0.05;
    floor.receiveShadow = true;
    scene.add(floor);
    const grid = new THREE.GridHelper(8, 16, 0xb9cddd, 0xd3dfec);
    grid.position.y = 0.004;
    const gridMat = grid.material as THREE.Material;
    gridMat.transparent = true; gridMat.opacity = 0.55;
    scene.add(grid);

    // ---- walls: clean white, only back + left, with hairline seams
    const wallMat = std(0xf4f7fb, { roughness: 0.95 });
    box(scene, 8.4, 3.3, 0.08, 0, 1.65, -3.2, wallMat);
    box(scene, 0.08, 3.3, 6.4, -4.2, 1.65, 0, wallMat);
    const seamMat = std(0xdbe5f0, { roughness: 0.9 });
    for (const x of [-2.8, -0.9, 1.0, 2.9]) box(scene, 0.025, 3.3, 0.02, x, 1.65, -3.15, seamMat);
    box(scene, 8.4, 0.03, 0.02, 0, 1.1, -3.15, seamMat);
    // blue guide line along the back wall (was red — now on-palette)
    box(scene, 3.6, 0.035, 0.02, -1.4, 1.06, -3.14, std(0x1463e0, { emissive: 0x0a3577, emissiveIntensity: 0.4 }));

    // ---- double-flight stairs: floating white slabs, silver nosings + rails
    const stepMat = std(0xf7fafd, { roughness: 0.9 });
    const noseMat = std(0xb9c9de, { metalness: 0.55, roughness: 0.35 });
    const railMat = std(0xaebfd4, { metalness: 0.75, roughness: 0.28 });
    const stairX = -2.25;
    const step = (y: number, z: number) => {
      box(scene, 1.55, 0.09, 0.46, stairX, y, z, stepMat);
      box(scene, 1.55, 0.03, 0.03, stairX, y - 0.03, z + 0.235, noseMat);
    };
    for (let i = 0; i < 9; i++) step(0.14 + i * 0.235, 1.5 - i * 0.33);
    box(scene, 1.55, 0.1, 1.15, stairX, 2.3, -1.95, stepMat); // landing
    box(scene, 1.55, 0.03, 0.03, stairX, 2.26, -1.38, noseMat);
    for (let i = 0; i < 7; i++) step(2.12 - i * 0.235, -2.62 + i * 0.33);
    // stringer beams under each flight
    tube(scene, new THREE.Vector3(stairX - 0.72, 0.02, 1.62), new THREE.Vector3(stairX - 0.72, 2.14, -1.45), 0.045, noseMat);
    tube(scene, new THREE.Vector3(stairX - 0.72, 2.2, -2.5), new THREE.Vector3(stairX - 0.72, 0.85, -0.55), 0.045, noseMat);
    // guard rails: handrail + mid rail + slim balusters
    const railRun = (a: THREE.Vector3, b: THREE.Vector3) => {
      tube(scene, a, b, 0.028, railMat);
      tube(scene, a.clone().add(new THREE.Vector3(0, -0.42, 0)), b.clone().add(new THREE.Vector3(0, -0.42, 0)), 0.016, railMat);
      const n = 5;
      for (let i = 0; i <= n; i++) {
        const p = a.clone().lerp(b, i / n);
        tube(scene, p.clone().add(new THREE.Vector3(0, -0.85, 0)), p, 0.012, railMat);
      }
    };
    railRun(new THREE.Vector3(stairX + 0.75, 0.95, 1.62), new THREE.Vector3(stairX + 0.75, 2.95, -1.45));
    railRun(new THREE.Vector3(stairX - 0.75, 0.95, 1.62), new THREE.Vector3(stairX - 0.75, 2.95, -1.45));
    railRun(new THREE.Vector3(stairX + 0.75, 3.12, -1.45), new THREE.Vector3(stairX + 0.75, 3.12, -2.5));
    railRun(new THREE.Vector3(stairX + 0.75, 3.12, -2.5), new THREE.Vector3(stairX + 0.75, 1.75, -0.5));

    // ---- shelf A: brushed silver frame, white boards, pastel parcels
    const shelfX = 1.95, shelfZ = -0.75;
    const frameMat = std(0xaebfd4, { metalness: 0.65, roughness: 0.35 });
    const boardMat = std(0xffffff, { roughness: 0.7 });
    const parcelMats = [
      std(0xd9c3a5, { roughness: 0.95 }),
      std(0xbcd0ea, { roughness: 0.9 }),
      std(0xcfd8e2, { roughness: 0.9 }),
      std(0xe3d3ae, { roughness: 0.95 }),
    ];
    for (const dx of [-0.88, 0.88]) {
      box(scene, 0.07, 1.92, 0.56, shelfX + dx, 0.96, shelfZ, frameMat);
      box(scene, 0.09, 0.05, 0.6, shelfX + dx, 0.025, shelfZ, frameMat);
    }
    const levelY = [0.16, 0.66, 1.16, 1.66];
    levelY.forEach((y, level) => {
      box(scene, 1.84, 0.05, 0.6, shelfX, y, shelfZ, boardMat);
      for (let p = 0; p < 3; p++) {
        const px = shelfX - 0.56 + p * 0.56;
        const pw = 0.4 + ((level + p) % 2) * 0.08;
        box(scene, pw, 0.3, 0.42, px, y + 0.18, shelfZ, parcelMats[(level + p) % parcelMats.length]);
      }
    });
    // shelf B (quiet background): frame + empty boards
    const shelfBx = 0.05, shelfBz = -2.45;
    for (const dx of [-0.72, 0.72]) box(scene, 0.07, 1.62, 0.5, shelfBx + dx, 0.81, shelfBz, frameMat);
    [0.18, 0.78, 1.38].forEach((y) => box(scene, 1.52, 0.05, 0.52, shelfBx, y, shelfBz, boardMat));
    box(scene, 0.44, 0.3, 0.4, shelfBx - 0.3, 0.96, shelfBz, parcelMats[1]);

    // ---- person: articulated mannequin facing the shelf (-Z), reaching up
    const person = new THREE.Group();
    const suitMat = std(0x1d4e9e, { roughness: 0.55, metalness: 0.08 });
    const limbMat = std(0x2f66c0, { roughness: 0.6, metalness: 0.08 });
    const skinMat = std(0xd7e0ec, { roughness: 0.45, metalness: 0.25 });
    const shoeMat = std(0xf2f5f9, { roughness: 0.7 });

    const hipL = new THREE.Vector3(-0.1, 0.96, 0), hipR = new THREE.Vector3(0.1, 0.96, 0);
    const kneeL = new THREE.Vector3(-0.11, 0.5, 0.01), kneeR = new THREE.Vector3(0.11, 0.5, -0.02);
    const ankleL = new THREE.Vector3(-0.11, 0.07, 0.02), ankleR = new THREE.Vector3(0.13, 0.07, -0.03);
    tube(person, hipL, kneeL, 0.062, suitMat); tube(person, kneeL, ankleL, 0.048, limbMat);
    tube(person, hipR, kneeR, 0.062, suitMat); tube(person, kneeR, ankleR, 0.048, limbMat);
    box(person, 0.11, 0.06, 0.24, -0.11, 0.035, -0.03, shoeMat);
    box(person, 0.11, 0.06, 0.24, 0.13, 0.035, -0.08, shoeMat);
    // pelvis + tapered torso + shoulders
    const pelvis = new THREE.Mesh(new THREE.SphereGeometry(0.17, 20, 14), suitMat);
    pelvis.scale.set(1.25, 0.72, 0.9); pelvis.position.y = 1.0;
    pelvis.castShadow = true; claySwaps.push({ mesh: pelvis, mat: suitMat }); person.add(pelvis);
    const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.155, 0.125, 0.52, 20), suitMat);
    torso.position.set(0, 1.28, -0.01); torso.scale.set(1.35, 1, 0.82);
    torso.castShadow = true; claySwaps.push({ mesh: torso, mat: suitMat }); person.add(torso);
    const shoulders = new THREE.Mesh(new THREE.SphereGeometry(0.16, 20, 14), suitMat);
    shoulders.scale.set(1.5, 0.62, 0.85); shoulders.position.set(0, 1.5, -0.01);
    shoulders.castShadow = true; claySwaps.push({ mesh: shoulders, mat: suitMat }); person.add(shoulders);
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.055, 0.1, 12), skinMat);
    neck.position.set(0, 1.58, -0.01); neck.castShadow = true;
    claySwaps.push({ mesh: neck, mat: skinMat }); person.add(neck);
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.115, 24, 18), skinMat);
    head.position.set(0, 1.71, -0.02); head.scale.set(0.92, 1.12, 0.98);
    head.castShadow = true; claySwaps.push({ mesh: head, mat: skinMat }); person.add(head);

    // right arm reaches forward-up to the parcel on the event's shelf level
    const reachArm = new THREE.Group();
    reachArm.position.set(0.22, 1.47, -0.01);
    const rShoulder = new THREE.Vector3(0, 0, 0);
    const rElbow = new THREE.Vector3(0.07, -0.12, -0.2);
    const rHand = new THREE.Vector3(0.1, 0.02, -0.44);
    tube(reachArm, rShoulder, rElbow, 0.05, limbMat);
    tube(reachArm, rElbow, rHand, 0.04, limbMat);
    const rHandMesh = new THREE.Mesh(new THREE.SphereGeometry(0.055, 14, 12), skinMat);
    rHandMesh.position.copy(rHand); rHandMesh.castShadow = true;
    claySwaps.push({ mesh: rHandMesh, mat: skinMat }); reachArm.add(rHandMesh);
    person.add(reachArm);
    // left arm hangs naturally
    const lShoulder = new THREE.Vector3(-0.22, 1.47, -0.01);
    const lElbow = new THREE.Vector3(-0.28, 1.16, 0.03);
    const lHand = new THREE.Vector3(-0.26, 0.9, 0.06);
    tube(person, lShoulder, lElbow, 0.05, limbMat);
    tube(person, lElbow, lHand, 0.04, limbMat);
    const lHandMesh = new THREE.Mesh(new THREE.SphereGeometry(0.055, 14, 12), skinMat);
    lHandMesh.position.copy(lHand); lHandMesh.castShadow = true;
    claySwaps.push({ mesh: lHandMesh, mat: skinMat }); person.add(lHandMesh);

    person.position.set(shelfX - 0.58, 0, shelfZ + 0.78);
    scene.add(person);

    // tracking frame: floor ring + corner brackets, like a detector overlay
    const ring = new THREE.Mesh(
      new THREE.RingGeometry(0.3, 0.345, 40),
      new THREE.MeshBasicMaterial({ color: 0x1463e0, transparent: true, opacity: 0.75, side: THREE.DoubleSide }),
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(person.position.x, 0.012, person.position.z);
    scene.add(ring);
    const bw = 0.42, bd = 0.3, bh = 1.86, cornerLen = 0.14;
    const cx = person.position.x, cz = person.position.z;
    const bracketPts: THREE.Vector3[] = [];
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
      const px2 = cx + sx * bw, pz2 = cz + sz * bd;
      bracketPts.push(new THREE.Vector3(px2, 0, pz2), new THREE.Vector3(px2, bh, pz2));
      bracketPts.push(new THREE.Vector3(px2, bh, pz2), new THREE.Vector3(px2 - sx * cornerLen, bh, pz2));
      bracketPts.push(new THREE.Vector3(px2, bh, pz2), new THREE.Vector3(px2, bh, pz2 - sz * cornerLen));
    }
    lineSegs(bracketPts, 0x1463e0, 0.85);

    // ---- cameras: white bodies, dark lenses, slim mounts, thin frustums
    const frustums: THREE.Object3D[] = [];
    const camBodyMat = std(0xffffff, { roughness: 0.5, metalness: 0.15 });
    const lensMat = std(0x22374f, { roughness: 0.3, metalness: 0.4 });
    const mountMat = std(0x9fb2c9, { metalness: 0.6, roughness: 0.4 });
    const addCam = (id: string, pos: THREE.Vector3, target: THREE.Vector3, color: number, accent: string) => {
      const g = new THREE.Group();
      g.position.copy(pos);
      const body = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.12, 0.26), camBodyMat);
      body.castShadow = true; claySwaps.push({ mesh: body, mat: camBodyMat }); g.add(body);
      const hood = new THREE.Mesh(new THREE.BoxGeometry(0.19, 0.15, 0.06), camBodyMat);
      hood.position.z = 0.13; hood.castShadow = true;
      claySwaps.push({ mesh: hood, mat: camBodyMat }); g.add(hood);
      const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.05, 0.05, 16), lensMat);
      lens.rotation.x = Math.PI / 2; lens.position.z = 0.17;
      claySwaps.push({ mesh: lens, mat: lensMat }); g.add(lens);
      g.lookAt(target);
      scene.add(g);
      tube(scene, pos.clone().add(new THREE.Vector3(0, 0.08, 0)), pos.clone().add(new THREE.Vector3(0, 0.75, 0)), 0.025, mountMat);
      const f = frustumLines(pos, target, color);
      scene.add(f);
      frustums.push(f);
      const label = makeLabel(id, accent);
      label.position.copy(pos).add(new THREE.Vector3(0.1, 0.34, 0));
      scene.add(label);
      frustums.push(label);
    };
    addCam("CAM-1 · 门口", CAM_POS.cam1, new THREE.Vector3(-1.3, 0.7, 1.7), 0x8fb8e8, "#5da2ff");
    addCam("CAM-2 · 货架", CAM_POS.cam2, new THREE.Vector3(shelfX, 1.0, shelfZ), 0x1463e0, "#1463e0");

    // ---- sparse architectural labels + one real dimension line
    const labels: THREE.Object3D[] = [];
    const addLabel = (text: string, x: number, y: number, z: number, accent?: string) => {
      const s = makeLabel(text, accent);
      s.position.set(x, y, z);
      scene.add(s);
      labels.push(s);
    };
    addLabel("平台高约 2.13 m", stairX, 2.85, -1.95, "#1463e0");
    addLabel(`货架 A · 第 ${event?.shelf_level ?? 3} 层`, shelfX, 2.18, shelfZ, "#0da678");
    // clear width between shelf front and stair edge
    const dimMatPts = [
      new THREE.Vector3(shelfX - 0.92, 0.02, shelfZ + 0.72), new THREE.Vector3(stairX + 0.78, 0.02, shelfZ + 0.72),
      new THREE.Vector3(shelfX - 0.92, 0.02, shelfZ + 0.6), new THREE.Vector3(shelfX - 0.92, 0.02, shelfZ + 0.84),
      new THREE.Vector3(stairX + 0.78, 0.02, shelfZ + 0.6), new THREE.Vector3(stairX + 0.78, 0.02, shelfZ + 0.84),
    ];
    const dimLines = lineSegs(dimMatPts, 0x5f85b8, 0.9);
    labels.push(dimLines);
    addLabel("净宽约 1.68 m", (shelfX - 0.92 + stairX + 0.78) / 2, 0.32, shelfZ + 0.72, "#1463e0");
    const personLabelSprite = makeLabel(personLabel, "#1463e0");
    personLabelSprite.position.set(person.position.x, 2.08, person.position.z);
    scene.add(personLabelSprite);
    labels.push(personLabelSprite);

    const orbit = {
      az: Math.atan2(camera.position.x - HOME_TARGET.x, camera.position.z - HOME_TARGET.z),
      polar: Math.acos((camera.position.y - HOME_TARGET.y) / camera.position.distanceTo(HOME_TARGET)),
      dist: camera.position.distanceTo(HOME_TARGET),
    };
    const applyOrbit = () => {
      camera.position.set(
        HOME_TARGET.x + orbit.dist * Math.sin(orbit.polar) * Math.sin(orbit.az),
        HOME_TARGET.y + orbit.dist * Math.cos(orbit.polar),
        HOME_TARGET.z + orbit.dist * Math.sin(orbit.polar) * Math.cos(orbit.az),
      );
      camera.lookAt(HOME_TARGET);
    };
    applyOrbit();

    sceneRef.current = {
      camera, claySwaps, clayMat, labels, frustums,
      personArm: reachArm, personHead: head,
      target: HOME_TARGET.clone(), orbit,
      render: () => renderer.render(scene, camera),
    };

    const resize = () => {
      const w = mount.clientWidth || 320;
      const h = mount.clientHeight || 420;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(mount);

    const el = renderer.domElement;
    let dragging = false;
    let lastX = 0, lastY = 0;
    const down = (e: PointerEvent) => { dragging = true; lastX = e.clientX; lastY = e.clientY; el.setPointerCapture(e.pointerId); };
    const move = (e: PointerEvent) => {
      if (!dragging) return;
      orbit.az -= (e.clientX - lastX) * 0.006;
      orbit.polar = Math.max(0.3, Math.min(1.42, orbit.polar - (e.clientY - lastY) * 0.005));
      lastX = e.clientX; lastY = e.clientY;
      applyOrbit();
    };
    const up = () => { dragging = false; };
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      orbit.dist = Math.max(3.2, Math.min(12, orbit.dist + e.deltaY * 0.01));
      applyOrbit();
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("wheel", wheel, { passive: false });

    let raf = 0;
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const t = performance.now() / 1000;
      // subtle life: reaching arm drifts a few degrees, head stays fixed on shelf
      reachArm.rotation.x = Math.sin(t * 0.9) * 0.05;
      torso.scale.x = 1.35 + Math.sin(t * 1.4) * 0.012;
      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("wheel", wheel);
      mount.removeChild(el);
      scene.traverse((o) => {
        if (o instanceof THREE.Mesh) o.geometry.dispose();
        if (o instanceof THREE.Line || o instanceof THREE.LineSegments) o.geometry.dispose();
        if (o instanceof THREE.Sprite) (o.material as THREE.SpriteMaterial).map?.dispose();
      });
      renderer.dispose();
      sceneRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 精模 ↔ 白模: swap every registered mesh to one shared clay material
  useEffect(() => {
    const s = sceneRef.current;
    if (!s) return;
    for (const swap of s.claySwaps) {
      swap.mesh.material = mode === "wireframe" ? s.clayMat : swap.mat;
    }
    s.render();
  }, [mode]);

  useEffect(() => {
    sceneRef.current?.labels.forEach((l) => { l.visible = showDims; });
  }, [showDims]);

  useEffect(() => {
    sceneRef.current?.frustums.forEach((f) => { f.visible = showFrustum; });
  }, [showFrustum]);

  useEffect(() => {
    const s = sceneRef.current;
    if (!s) return;
    const presets: Record<ViewName, { pos: THREE.Vector3; tgt: THREE.Vector3 }> = {
      overview: { pos: new THREE.Vector3(5.3, 4.3, 6.3), tgt: HOME_TARGET.clone() },
      shelf: { pos: new THREE.Vector3(1.95, 1.55, 2.1), tgt: new THREE.Vector3(1.95, 0.95, -0.75) },
      // pulled back from the physical cameras so their bodies/mounts stay out of frame
      cam1: { pos: new THREE.Vector3(-5.6, 3.6, 5.6), tgt: new THREE.Vector3(-0.6, 0.7, 1.6) },
      cam2: { pos: new THREE.Vector3(6.0, 3.4, 2.2), tgt: new THREE.Vector3(1.4, 1.05, -0.6) },
    };
    const p = presets[view];
    s.target.copy(p.tgt);
    s.camera.position.copy(p.pos);
    s.camera.lookAt(p.tgt);
    const offset = p.pos.clone().sub(p.tgt);
    s.orbit.dist = offset.length();
    s.orbit.polar = Math.acos(THREE.MathUtils.clamp(offset.y / offset.length(), -1, 1));
    s.orbit.az = Math.atan2(offset.x, offset.z);
    s.render();
  }, [view]);

  useEffect(() => {
    if (!autoRotate) return;
    const id = window.setInterval(() => {
      const s = sceneRef.current;
      if (!s) return;
      s.orbit.az += 0.008;
      const t = s.target;
      s.camera.position.set(
        t.x + s.orbit.dist * Math.sin(s.orbit.polar) * Math.sin(s.orbit.az),
        t.y + s.orbit.dist * Math.cos(s.orbit.polar),
        t.z + s.orbit.dist * Math.sin(s.orbit.polar) * Math.cos(s.orbit.az),
      );
      s.camera.lookAt(t);
      s.render();
    }, 33);
    return () => clearInterval(id);
  }, [autoRotate]);

  const eventSummary = useMemo(() => {
    if (!event) return null;
    return {
      title: eventTypeLabel(event.event_type),
      range: rangeLabel(event.start_offset_ms, event.end_offset_ms),
      summary: event.summary ?? "",
    };
  }, [event]);

  return (
    <div className="page page--twin">
      <header className="sub-header">
        <IconButton label="返回" className="glass-btn" onClick={() => navigate(-1)}><ChevronLeft size={22} /></IconButton>
        <h1>驿站数字孪生</h1>
        <Tag tone="blue">{mode === "detailed" ? "精模" : "白模"}</Tag>
      </header>

      <main className="twin__layout">
        <aside className="twin__panel twin__panel--left">
          <p className="twin__desc">
            按监控与现场视频还原:双跑楼梯间,左边一跑直上,平台拐回,驿站位于折返跑的下方;尺寸按地砖推算,导航蓝点为检测人员定位。
          </p>
          <div className="segmented" role="radiogroup" aria-label="模型模式">
            <button type="button" role="radio" aria-checked={mode === "detailed"}
              className={"segmented__item" + (mode === "detailed" ? " is-active" : "")}
              onClick={() => setMode("detailed")}>精模</button>
            <button type="button" role="radio" aria-checked={mode === "wireframe"}
              className={"segmented__item" + (mode === "wireframe" ? " is-active" : "")}
              onClick={() => setMode("wireframe")}>白模</button>
          </div>
          <div className="view-btns" role="tablist" aria-label="视角">
            {(Object.keys(VIEW_LABEL) as ViewName[]).map((name) => (
              <button key={name} type="button" role="tab" aria-selected={view === name}
                className={"view-btn" + (view === name ? " is-active" : "")}
                onClick={() => setView(name)}>
                <Eye size={13} aria-hidden />{VIEW_LABEL[name]}
              </button>
            ))}
          </div>
          <label className="check-row">
            <input type="checkbox" checked={showFrustum} onChange={(e) => setShowFrustum(e.target.checked)} />
            <Camera size={14} aria-hidden /> 摄像头视锥
          </label>
          <label className="check-row">
            <input type="checkbox" checked={showDims} onChange={(e) => setShowDims(e.target.checked)} />
            <Ruler size={14} aria-hidden /> 尺寸标注
          </label>
          <button type="button" className={"btn btn--ghost" + (autoRotate ? " is-on" : "")}
            onClick={() => setAutoRotate((v) => !v)} aria-pressed={autoRotate}>
            <RotateCw size={15} aria-hidden /> 自动旋转
          </button>
          <p className="sheet-note">拖动旋转 · 滚轮缩放 · 点击视角一键对准监控机位。</p>
          <div className="legend">
            <span><i className="legend__sw legend__sw--measured" />实测</span>
            <span><i className="legend__sw legend__sw--onsite" />实景量得</span>
            <span><i className="legend__sw legend__sw--estimated" />估计</span>
          </div>
        </aside>

        <section className="twin__stage" aria-label="3D 现场">
          <div ref={mountRef} className="twin__canvas-host" />
          <div className="twin__stage-hud">
            <span><Box size={13} aria-hidden /> {VIEW_LABEL[view]}</span>
            <span><Crosshair size={13} aria-hidden /> 货架 A · 第 {shelfLevel} 层</span>
          </div>
          {eventId && eventSummary && (
            <div className="twin__event-chip" role="status">
              <PersonStanding size={14} aria-hidden />
              <span>
                <strong>{personLabel}</strong>
                <small>{eventSummary.title} · {eventSummary.range}</small>
              </span>
            </div>
          )}
        </section>

        <aside className="twin__panel twin__panel--right">
          <h2 className="card__title">监控回放</h2>
          <p className="muted">对准货架 A</p>
          <div className="twin__cams">
            <button type="button" className={"twin-cam" + (view === "cam1" ? " is-active" : "")} onClick={() => setView("cam1")}>CAM-1 门口</button>
            <button type="button" className={"twin-cam" + (view === "cam2" ? " is-active" : "")} onClick={() => setView("cam2")}>CAM-2 货架</button>
          </div>
          {event ? (
            <div className="twin-event">
              <code>{event.event_id} {event.person_id ?? ""}</code>
              <strong>{eventSummary?.title}</strong>
              <p>{eventSummary?.summary}</p>
              <p className="muted">货架 A · 第 {event.shelf_level ?? "—"} 层 · {eventSummary?.range}</p>
              <button type="button" className="btn btn--primary btn--block"
                onClick={() => navigate(`/events/${encodeURIComponent(event.event_id)}?recording=${encodeURIComponent(event.recording_id)}`)}>
                查看事件与关键帧
              </button>
            </div>
          ) : (
            <div className="twin-event">
              <p className="muted">从事件列表进入可在此还原对应人员与货架层级;当前为默认场景(货架 A 第 3 层)。</p>
              <button type="button" className="btn btn--ghost btn--block" onClick={() => navigate("/events")}>
                去选择事件
              </button>
            </div>
          )}
          <p className="sheet-note">货架摄像头:层框与会话来自录像分析(mock);接入后由后端关键帧驱动。</p>
        </aside>
      </main>
    </div>
  );
}
