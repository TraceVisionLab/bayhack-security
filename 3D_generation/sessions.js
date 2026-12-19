// 两个摄像头的录像、会话和人（来自 ParTrace Vision 对安克赛期间录像的分析）
// 两段录像各自从 0 秒计时，分析结果里没有起始时刻，所以没有共同时钟。跨摄像头靠档案号（G000x）关联；
// 时间线把两段放到同一条时间轴上时，货架录像比门口录像晚多少秒开始是推算的（journey.js 的 autoOffset）
import { shelfRun } from './tracks.js';
import { replayMedia } from './config.js';

// 按用途取名。哪个编号的摄像头播哪一段，看 config.js 里 cameras 的 feed
// motion：这段录像是手持拍的，镜头每 step 秒的朝向 [水平转角, 俯角, 歪斜, 视场角]（度）。只对「机位就是按这段录像标定的」那台摄像头有意义（config.js 里写了 moving 的）
export const feeds = {
  door: { src: replayMedia.door, duration: 14.9 },
  shelf: { src: replayMedia.shelf, duration: 25.57, motion: shelfRun.camera ?? null },
};

// 门口这一路：start、end 是人在画面里被跟着的那一段（录像秒数）。位置是场景坐标、单位米。
// 楼门在左外墙上，门外是平台和三级台阶，镜头在门边贴着墙斜着朝外拍。G0004 从广场斜着走上台阶，一路都在画面里；
// 后两个人正对着门走上来，上了平台才进画面。三个人都是从画面左边走到右边，出画面就进门。
// from、to 是进门前路上的两个点 [x, z]（按人在画面里的位置和大小估的），z 是进门时在门宽方向上的位置（估的）
const door = [
  { id: 'd01', feed: 'door', person: 'A-t1', profile: 'G0004', kind: 'door', start: 6.6, end: 9.0, from: [-4.75, -0.09], to: [-4.0, 0.41], z: 1.5 },
  { id: 'd02', feed: 'door', person: 'A-t3', profile: 'G0005', kind: 'door', start: 11.6, end: 12.9, from: [-4.9, 1.75], to: [-3.25, 1.58], z: 1.35 },
  { id: 'd03', feed: 'door', person: 'A-t5', profile: 'G0006', kind: 'door', start: 13.1, end: 14.6, from: [-4.9, 1.95], to: [-3.25, 1.7], z: 1.48 },
];

// 货架这一路直接用算法的输出（tracks.js）。presences 是画面里出现过的每个人：同一个人被挡住断开的几截轨迹已经接成一个，
// 有没有取件会话都在里面。会话是其中伸手取件的那几段，who 是它归到的那个人，identity 是算法在会话这一级的身份结论
export const presences = shelfRun.people.map((p) => ({ feed: 'shelf', shelf: 'A', ...p }));
const shelf = shelfRun.sessions.map((s) => ({
  id: s.id, feed: 'shelf', person: s.track, who: s.person, profile: presences.find((p) => p.key === s.person)?.profile ?? null,
  kind: 'shelf', shelf: 'A', level: s.level, start: s.start, end: s.end, identity: s.identity,
}));

export const sessions = [...door, ...shelf];
// 轨迹编号跳到别人身上的地方：at 之后画面上还标着 label，实际跟的是 person
export const switches = shelfRun.switches.map((x) => ({ feed: 'shelf', ...x }));
