// 精模用的程序贴图，全部用 canvas 画，不依赖外部图片
import * as THREE from 'three';

let seed = 99;
const rand = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;

function canvas(w, h) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  return [c, c.getContext('2d')];
}
function toTexture(c, { repeat = [1, 1], srgb = true } = {}) {
  const t = new THREE.CanvasTexture(c);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(...repeat);
  t.anisotropy = 8;
  return t;
}
function speckle(x, w, h, n, colors, size = [1, 2]) {
  for (let i = 0; i < n; i++) {
    x.fillStyle = colors[Math.floor(rand() * colors.length)];
    const s = size[0] + rand() * (size[1] - size[0]);
    x.fillRect(rand() * w, rand() * h, s, s);
  }
}

// 水泥地：灰色带细斑点和轻微色差
export function floorTexture(repeat) {
  const [c, x] = canvas(512, 512);
  x.fillStyle = '#9d9a94'; x.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 40; i++) {
    const g = x.createRadialGradient(rand() * 512, rand() * 512, 0, rand() * 512, rand() * 512, 80 + rand() * 120);
    g.addColorStop(0, `rgba(${rand() < 0.5 ? '255,255,255' : '60,55,50'},0.06)`);
    g.addColorStop(1, 'rgba(0,0,0,0)');
    x.fillStyle = g; x.fillRect(0, 0, 512, 512);
  }
  speckle(x, 512, 512, 9000, ['#8a8781', '#aeaba5', '#7c7973', '#b8b5ae']);
  return toTexture(c, { repeat });
}

// 墙面：米白乳胶漆，极淡的斑驳
export function wallTexture(repeat) {
  const [c, x] = canvas(256, 256);
  x.fillStyle = '#e8e5df'; x.fillRect(0, 0, 256, 256);
  speckle(x, 256, 256, 2500, ['#e1ded7', '#eeebe5', '#dcd9d2']);
  return toTexture(c, { repeat });
}

// 牛皮纸箱：纤维纹理，随机胶带（透明黄胶带或印字的「电商专用」胶带）
export function kraftTexture(variant) {
  seed = 1000 + variant * 77;
  const [c, x] = canvas(512, 512);
  const base = ['#b98c58', '#a97c4a', '#c39966', '#b08353'][variant % 4];
  x.fillStyle = base; x.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 1400; i++) {
    x.strokeStyle = `rgba(${rand() < 0.5 ? '90,60,30' : '230,200,160'},${0.05 + rand() * 0.08})`;
    x.lineWidth = 1;
    const sx = rand() * 512, sy = rand() * 512;
    x.beginPath(); x.moveTo(sx, sy); x.lineTo(sx + rand() * 30 - 15, sy + rand() * 4 - 2); x.stroke();
  }
  // 边缘压痕变暗
  const g = x.createLinearGradient(0, 0, 0, 512);
  g.addColorStop(0, 'rgba(60,40,20,0.18)'); g.addColorStop(0.06, 'rgba(0,0,0,0)');
  g.addColorStop(0.94, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(60,40,20,0.18)');
  x.fillStyle = g; x.fillRect(0, 0, 512, 512);
  const tape = variant % 3;
  if (tape === 0) {
    x.fillStyle = 'rgba(238,182,40,0.92)'; x.fillRect(0, 210, 512, 92);
    x.fillStyle = '#1b1b1b'; x.font = 'bold 44px "PingFang SC", sans-serif'; x.textBaseline = 'middle';
    for (let i = -1; i < 4; i++) x.fillText('电商专用', i * 200 + 30, 256);
  } else if (tape === 1) {
    x.fillStyle = 'rgba(210,170,110,0.55)'; x.fillRect(0, 222, 512, 68);
    x.fillStyle = 'rgba(255,255,255,0.18)'; x.fillRect(0, 230, 512, 8);
  }
  return toTexture(c);
}

// 快递面单：随机数字、条码，不对应任何真实单号
export function labelTexture(variant) {
  seed = 5000 + variant * 31;
  const [c, x] = canvas(256, 360);
  x.fillStyle = '#fbfbf7'; x.fillRect(0, 0, 256, 360);
  x.strokeStyle = '#222'; x.lineWidth = 2; x.strokeRect(6, 6, 244, 348);
  x.fillStyle = '#111';
  x.font = 'bold 30px Menlo, monospace';
  const code = `${100 + Math.floor(rand() * 800)}-${'ABCDEFH'[Math.floor(rand() * 7)]}${String(Math.floor(rand() * 90) + 10)}-${String(Math.floor(rand() * 90) + 10)}`;
  x.fillText(code, 16, 46);
  x.fillRect(6, 58, 244, 2);
  // 条码
  let bx = 18;
  while (bx < 238) { const w = 1 + Math.floor(rand() * 4); if (rand() > 0.35) x.fillRect(bx, 72, w, 70); bx += w + 1; }
  x.font = '14px Menlo, monospace';
  x.fillText(String(Math.floor(rand() * 1e12)).padStart(12, '0'), 50, 160);
  x.fillRect(6, 170, 244, 2);
  for (let i = 0; i < 7; i++) x.fillRect(16, 186 + i * 20, 60 + rand() * 150, 8);
  x.fillRect(6, 330, 244, 2);
  x.strokeRect(180, 270, 56, 56);
  for (let i = 0; i < 40; i++) if (rand() > 0.5) x.fillRect(184 + (i % 7) * 7, 274 + Math.floor(i / 7) * 8, 6, 6);
  return toTexture(c);
}

// 货架最上层横梁的告示纸（照片原文）
export function noticeTexture() {
  const [c, x] = canvas(1024, 128);
  x.fillStyle = '#fbfbf8'; x.fillRect(0, 0, 1024, 128);
  x.fillStyle = '#111'; x.textBaseline = 'middle';
  x.font = '46px "Songti SC", "PingFang SC", serif';
  x.fillText('本场地仅提供快递放置，不提供保管', 20, 38);
  x.fillText('！请及时取件！', 300, 96);
  return toTexture(c);
}

// 和纸屏风：米白纸面加木格
export function screenTexture() {
  const [c, x] = canvas(256, 256);
  x.fillStyle = '#f3f0e6'; x.fillRect(0, 0, 256, 256);
  speckle(x, 256, 256, 1500, ['#ebe7dc', '#f8f6ef']);
  x.strokeStyle = '#c4a678'; x.lineWidth = 6;
  for (let i = 0; i <= 256; i += 64) {
    x.beginPath(); x.moveTo(i, 0); x.lineTo(i, 256); x.stroke();
    x.beginPath(); x.moveTo(0, i); x.lineTo(256, i); x.stroke();
  }
  return toTexture(c, { repeat: [1, 3] });
}

// 角钢立柱冲孔（alpha）：圆孔加梯形孔
export function slotAlpha(height) {
  const [c, x] = canvas(64, 512);
  x.fillStyle = '#fff'; x.fillRect(0, 0, 64, 512);
  x.fillStyle = '#000';
  for (let y = 10; y < 512; y += 42) {
    x.beginPath(); x.ellipse(20, y, 5, 8, 0, 0, Math.PI * 2); x.fill();
    x.beginPath(); x.moveTo(36, y + 4); x.lineTo(50, y + 4); x.lineTo(44, y + 30); x.lineTo(38, y + 30); x.fill();
  }
  return toTexture(c, { repeat: [1, height / 0.5], srgb: false });
}

// 塑料袋褶皱的粗糙度贴图
export function wrinkleRoughness() {
  const [c, x] = canvas(256, 256);
  x.fillStyle = '#707070'; x.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 120; i++) {
    x.strokeStyle = `rgba(${rand() < 0.5 ? '20,20,20' : '230,230,230'},0.35)`;
    x.lineWidth = 1 + rand() * 3;
    x.beginPath();
    const sx = rand() * 256, sy = rand() * 256;
    x.moveTo(sx, sy); x.quadraticCurveTo(sx + rand() * 60 - 30, sy + rand() * 60 - 30, sx + rand() * 80 - 40, sy + rand() * 80 - 40);
    x.stroke();
  }
  return toTexture(c, { srgb: false });
}

// 米黄色地砖，60 cm 一块，带灰缝和轻微污渍
export function tileTexture(repeat) {
  const [c, x] = canvas(512, 512);
  x.fillStyle = '#d9cdb4'; x.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 30; i++) {
    const g = x.createRadialGradient(rand() * 512, rand() * 512, 0, rand() * 512, rand() * 512, 60 + rand() * 100);
    g.addColorStop(0, `rgba(${rand() < 0.6 ? '120,100,70' : '255,250,235'},0.07)`);
    g.addColorStop(1, 'rgba(0,0,0,0)');
    x.fillStyle = g; x.fillRect(0, 0, 512, 512);
  }
  speckle(x, 512, 512, 3000, ['#cfc3a9', '#e2d7c0', '#c8bba0']);
  x.strokeStyle = '#9d937f'; x.lineWidth = 4;
  x.strokeRect(2, 2, 508, 508);
  return toTexture(c, { repeat });
}

// 黄色告示牌：「快递收发处」「视频监控」
export function signTexture(lines, icon) {
  const [c, x] = canvas(256, 340);
  x.fillStyle = '#f4d21c'; x.fillRect(0, 0, 256, 340);
  x.fillStyle = '#1a1a1a';
  x.fillRect(0, 0, 256, 14); x.fillRect(0, 326, 256, 14);
  x.textAlign = 'center'; x.textBaseline = 'middle';
  x.font = 'bold 54px "PingFang SC", sans-serif';
  lines.forEach((t, i) => x.fillText(t, 128, 70 + i * 66));
  x.lineWidth = 8; x.strokeStyle = '#1a1a1a';
  if (icon === 'camera') {
    x.fillRect(70, 230, 90, 46); x.beginPath(); x.moveTo(160, 240); x.lineTo(196, 222); x.lineTo(196, 296); x.lineTo(160, 268); x.fill();
  } else {
    x.strokeRect(84, 212, 88, 80); x.beginPath(); x.moveTo(84, 240); x.lineTo(172, 240); x.stroke();
  }
  return toTexture(c);
}

// 白色编织袋：横竖交织的细纹
export function wovenTexture(tint = '#eeede8') {
  const [c, x] = canvas(128, 128);
  x.fillStyle = tint; x.fillRect(0, 0, 128, 128);
  x.strokeStyle = 'rgba(0,0,0,0.08)'; x.lineWidth = 1;
  for (let i = 0; i < 128; i += 4) {
    x.beginPath(); x.moveTo(i, 0); x.lineTo(i, 128); x.stroke();
    x.beginPath(); x.moveTo(0, i + 2); x.lineTo(128, i + 2); x.stroke();
  }
  return toTexture(c, { repeat: [3, 3] });
}

// 纸箱上印的字：透明底、深色粗体
export function textTexture(text) {
  const [c, x] = canvas(256, 112);
  x.textAlign = 'center'; x.textBaseline = 'middle';
  x.font = 'bold 84px "Helvetica Neue", Arial, sans-serif';
  x.fillStyle = '#2b2118';
  x.fillText(text, 128, 60);
  return toTexture(c);
}
