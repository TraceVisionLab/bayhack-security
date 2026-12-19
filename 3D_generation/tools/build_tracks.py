#!/usr/bin/env python3
"""把 ParTrace Vision 货架机位的分析输出整理成孪生用的 tracks.js。

用法：python3 tools/build_tracks.py <算法输出目录> [输出文件，默认 tracks.js]

算法逐帧给出每个人的框、姿态点和身份状态，但只把「手腕伸进货架区」的那几段记成会话。
同框有两个人时，后面的人被挡住，轨迹会断成几截、各有各的编号，也可能整段没有会话。
这里做三件事：
1. 把同一个人的几截轨迹接起来（判断依据见 same_body、stitch）；轨迹编号跳到别人身上的，从跳的那一帧切开；
2. 身份只认算法在这截轨迹里亲自对上的档案，切开后那截沿用下来的标注不算；
3. 把每个人每个时刻在画面里的位置投到地面上，换算成货架本地坐标（沿货架的位置、离货架正面多远）。

录像是手持拍的，镜头一直在动；机位只在一帧上标定过。tools/camera_path.json（track_camera.py 生成）记着每一帧的画面
怎么变回标定那一帧，投地面之前先换回去。这个文件不在的话按镜头不动算，位置会随时间越偏越多。
"""
import json
import math
import sys
from pathlib import Path

# ---- 和 config.js 里 monitored 场景一致：改了那边，这里跟着改再重新生成 ----
CAM = {'position': (-0.4, 2.2, 1.59), 'target': (0.84, 0.44, -2.25), 'fov': 67.0, 'roll': -6.1}   # 货架摄像头 CAM-2，fov 是竖直视场角，roll 是机身绕镜头轴歪的角度
SHELF = {'x': 0.84 - 0.235, 'z': -0.35, 'depth': 0.46}   # 货架 A：靠右墙、正面朝 −x，长边沿 z
AISLE_X0 = -0.84                                         # 过道左墙

# ---- 录像 ----
MEDIA_FPS, MEDIA_SKIP = 30.0, 2    # media/anker-shelf.mp4 是 30 帧／秒，比原片少开头 2 帧（对过画面左上角的帧号）

# ---- 判断用的量，像素都按画面宽度的比例给 ----
SAME_HEAD = 0.06        # 两条轨迹的头相距不到画面宽的 6%，就是同一个人身上的两个框
STITCH_REACH = 0.25     # 断开再出现时，头的位置差在画面宽的 25% 以内才接
STITCH_GAP = 4.0        # 断开最多几秒还接
EDGE = 4                # 框贴着画面边（像素）
STEP = 0.2              # 位置每隔几秒存一个点
SMOOTH = 0.5            # 位置平滑的时间窗，秒
EDGE_TRIM = 0.3         # 一段轨迹在画面中间断开（被挡住）的那一头，掐掉这么多秒：快被挡住、刚露出来时姿态点不可靠
TRIM_MIN = 1.2          # 短于这么多秒的段不掐
CAM_STEP = 0.1          # 机位每隔几秒存一个
STAND_OFF = 0.33        # 人离货架正面最近多远
WALL_OFF = 0.2          # 人离墙最近多远
# 身上从低到高几处的姿态点（左右一对取中点）和它离地大概多高。每一处各自投到地面，位置取它们的中位数：
# 人站直时几处投出来只差几厘米；探身取件时头和肩偏向货架，被人挡住一半时膝盖、脚踝会串到前面那个人身上，取中位数都不受影响
PARTS = [('ankle', (15, 16), 0.08), ('knee', (13, 14), 0.48), ('hip', (11, 12), 0.92), ('shoulder', (5, 6), 1.38)]
HEAD_Y = 1.58                  # 脸的高度；某个人各处的高度能拿他自己有脚踝的帧标定时，用标定的


def camera(width, height):
    px, py, pz = CAM['position']
    f = [CAM['target'][i] - CAM['position'][i] for i in range(3)]
    n = math.sqrt(sum(v * v for v in f)); f = [v / n for v in f]
    r = [f[1] * 0 - f[2] * 1, f[2] * 0 - f[0] * 0, f[0] * 1 - f[1] * 0]   # f × (0,1,0)
    n = math.sqrt(sum(v * v for v in r)); r = [v / n for v in r]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    c, s = math.cos(math.radians(CAM.get('roll', 0))), math.sin(math.radians(CAM.get('roll', 0)))
    r, u = [c * r[i] + s * u[i] for i in range(3)], [-s * r[i] + c * u[i] for i in range(3)]
    focal = (height / 2) / math.tan(math.radians(CAM['fov'] / 2))

    def on_plane(x, y, level):
        """画面上的点 (x, y) 对应的视线和高度为 level 的水平面交在哪，返回场景坐标 (x, z)"""
        a, b = (x - width / 2) / focal, -(y - height / 2) / focal
        d = [f[i] + a * r[i] + b * u[i] for i in range(3)]
        if d[1] >= -1e-6:
            return None
        s = (level - py) / d[1]
        return (px + s * d[0], pz + s * d[2])
    return on_plane


def steadier(width):
    """返回 steady(原片第几帧, x, y)：把这一帧画面上的点换到标定那一帧的画面上，同时返回逐帧的机位 [转角, 俯角, 歪斜, 视场角]"""
    path = Path(__file__).resolve().parent / 'camera_path.json'
    if not path.exists():
        return (lambda i, x, y: (x, y)), None
    data = json.loads(path.read_text(encoding='utf-8'))
    mats, k = data['toRef'], data['size'][0] / width

    def steady(i, x, y):
        h = mats[min(max(i - MEDIA_SKIP, 0), len(mats) - 1)]
        x, y = x * k, y * k
        w = h[6] * x + h[7] * y + h[8]
        return ((h[0] * x + h[1] * y + h[2]) / w / k, (h[3] * x + h[4] * y + h[5]) / w / k)
    return steady, data['poses']


def head_of(person):
    """头的位置和它可不可靠：脸上五个点里可信的取平均；都不可信就用框顶正中往下一点（只是个大概）"""
    face = [(x, y) for x, y, c in person['keypoints'][:5] if c > 0.5]
    if face:
        return (sum(p[0] for p in face) / len(face), sum(p[1] for p in face) / len(face)), True
    a, b, c, d = person['box']
    return ((a + c) / 2, b + 0.06 * (d - b)), False


def load(folder, steady):
    """head、box 是这一帧画面上的位置（同一帧里互相比用）；still 里是换到标定那一帧画面上的（跨时间比、投地面用）"""
    rows = [json.loads(line) for line in (folder / 'observations.jsonl').open(encoding='utf-8')]
    tracks = {}
    for row in rows:
        t = max(0.0, (row['index'] - MEDIA_SKIP) / MEDIA_FPS)
        for p in row['people']:
            head, sure = head_of(p)
            still = {'head': steady(row['index'], *head)}
            for name, (i, j), _ in PARTS:
                seen = [(x, y) for x, y, c in (p['keypoints'][i], p['keypoints'][j]) if c > 0.5]
                if seen:
                    still[name] = steady(row['index'], sum(a[0] for a in seen) / len(seen), sum(a[1] for a in seen) / len(seen))
            tracks.setdefault(p['id'], []).append({
                'i': row['index'], 't': t, 'src_ms': row['time_ms'], 'box': p['box'], 'head': head, 'sure': sure,
                'still': still, 'profile': p.get('profile_id'),
            })
    return rows, tracks


def relation(a, b, width):
    """两截轨迹在共同出现的那些帧里是什么关系。头相距不到 SAME_HEAD 记 S（同一个头），超过两倍记 D（两个人），中间的不算；
    有一边的头只是按框估的，这一帧也不算。返回 [(a 的第几个观测, b 的第几个观测, 'S' 或 'D'), ...]"""
    ai = {o['i']: n for n, o in enumerate(a['obs'])}
    out = []
    for n, o in enumerate(b['obs']):
        if o['i'] not in ai or not o['sure'] or not a['obs'][ai[o['i']]]['sure']:
            continue
        d = math.dist(a['obs'][ai[o['i']]]['head'], o['head'])
        if d < SAME_HEAD * width:
            out.append((ai[o['i']], n, 'S'))
        elif d > 2 * SAME_HEAD * width:
            out.append((ai[o['i']], n, 'D'))
    return out


def same_body(a, b, width):
    """共同出现的帧里头几乎一直叠着（八成以上）：同一个人身上的两个框"""
    marks = [m for _, _, m in relation(a, b, width)]
    return bool(marks) and marks.count('S') >= 0.8 * len(marks)


def split_switches(tracks, width):
    """一条轨迹先和另一条是两个人、后来两条的头叠在一起（或反过来），说明其中一条的编号跳到了别人身上。
    两种状态各要连着 3 帧才算数，免得框抖一下就切。哪一条在这一帧之前断过或位置突变，就从这一帧把它切成两截。
    返回各截和切开的记录"""
    pieces = [{'id': k, 'track': k, 'obs': v, 'inherited': False} for k, v in tracks.items()]
    cuts = []
    for _ in range(20):
        found = None
        for a in pieces:
            for b in pieces:
                if a['id'] >= b['id']:
                    continue
                rel = relation(a, b, width)
                k = next((n for n in range(3, len(rel) - 2)
                          if len({m for _, _, m in rel[n - 3:n]}) == 1 and len({m for _, _, m in rel[n:n + 3]}) == 1
                          and rel[n - 1][2] != rel[n][2]), None)
                if k is None:
                    continue
                x, y, _ = rel[k]

                def jolt(piece, n):   # 这一帧之前断了多久、位置跳了多远
                    now, before = piece['obs'][n], piece['obs'][n - 1]
                    return math.dist(now['head'], before['head']) + (1000 if now['i'] - before['i'] > 1 else 0)
                found = (a, x) if jolt(a, x) >= jolt(b, y) else (b, y)
                break
            if found:
                break
        if not found:
            break
        piece, n = found
        tail = {'id': f"{piece['track']}#{sum(p['track'] == piece['track'] for p in pieces) + 1}", 'track': piece['track'],
                'obs': piece['obs'][n:], 'inherited': True}
        label = next((o['profile'] for o in tail['obs'] if o['profile']), None)
        cuts.append({'track': piece['track'], 'at': round(tail['obs'][0]['t'], 2), 'label': label, 'piece': tail['id']})
        piece['obs'] = piece['obs'][:n]
        pieces.append(tail)
    return pieces, cuts


def edge_motion(obs, width, height, at_end):
    """这截轨迹是不是从画面边上走进来（at_end=False）或走出去（at_end=True）的：框贴着哪条边，框心又在朝（离）那条边动"""
    seq = obs[-13:] if at_end else obs[:13]
    a, b = (seq[0], seq[-1]) if at_end else (seq[-1], seq[0])   # a 较靠画面里、b 贴边
    x0, y0, x1, y1 = b['box']
    cx = lambda o: (o['box'][0] + o['box'][2]) / 2
    cy = lambda o: (o['box'][1] + o['box'][3]) / 2
    return ((y1 >= height - EDGE and cy(b) - cy(a) > 25) or (y0 <= EDGE and cy(a) - cy(b) > 25)
            or (x0 <= EDGE and cx(a) - cx(b) > 25) or (x1 >= width - EDGE and cx(b) - cx(a) > 25))


def stitch(pieces, links, width, height):
    """把各截轨迹归成人。同时出现又头叠着头的是同一个人身上的重复框；
    一截在画面中间断掉、另一截稍后在附近的画面中间冒出来，是同一个人被挡住又露出来"""
    for p in pieces:
        p['t0'], p['t1'] = p['obs'][0]['t'], p['obs'][-1]['t']
        p['entered'] = edge_motion(p['obs'], width, height, False)
        p['exited'] = edge_motion(p['obs'], width, height, True)
        # 身份只认算法在这一截里亲自对上的：这条轨迹在这一截的时间里有过「对上档案」的记录
        fresh = [l for l in links if l['track_id'] == p['track'] and l['current']['status'] == 'matched'
                 and p['obs'][0]['src_ms'] - 1 <= l['time_ms'] <= p['obs'][-1]['src_ms'] + 1]
        p['profile'] = None if p['inherited'] and not fresh else next((o['profile'] for o in p['obs'] if o['profile']), None)
        p['matched_at'] = next((o['t'] for o in p['obs'] if o['profile']), None) if p['profile'] else None
    pieces.sort(key=lambda p: (p['t0'], p['id']))
    people = []
    for p in pieces:
        owner = None
        for q in people:      # 同时出现、头叠着头：重复框
            if any(same_body(other, p, width) for other in q['pieces']):
                owner = q
        if not owner and not p['entered']:      # 画面中间冒出来的：找刚才在附近断掉的人
            best = None
            for q in people:
                last = max(q['pieces'], key=lambda x: x['t1'])
                if last['exited'] or last['t1'] >= p['t0'] or p['t0'] - last['t1'] > STITCH_GAP:
                    continue
                if q['profile'] and p['profile'] and q['profile'] != p['profile']:
                    continue
                d = math.dist(last['obs'][-1]['still']['head'], p['obs'][0]['still']['head'])
                if d <= STITCH_REACH * width and (best is None or d < best[0]):
                    best = (d, q)
            owner = best[1] if best else None
        if owner:
            owner['pieces'].append(p)
            if p['profile'] and not owner['profile']:
                owner['profile'], owner['matched_at'] = p['profile'], p['matched_at']
        else:
            people.append({'pieces': [p], 'profile': p['profile'], 'matched_at': p['matched_at']})
    return people


def positions(person, spans, on_plane, to_local, entered, exited):
    """每一帧取这个人最完整的那个框，看得到的几处姿态点各自投到地面，取中位数。各处离地多高先拿他自己有脚踝的帧标定
    （那一处的视线在多高的地方正好过脚的正上方），标定不出来的用通常的比例。
    只在被跟着的各段里出点，段与段之间留给孪生去连"""
    frames = {}
    for piece in person['pieces']:
        for o in piece['obs']:
            best = frames.get(o['i'])
            if best is None or (o['box'][3] - o['box'][1]) > (best['box'][3] - best['box'][1]):
                frames[o['i']] = o
    obs = [frames[i] for i in sorted(frames)]

    def height_over(foot, point, lo, hi):
        best = min(((math.dist(q, foot), h / 100) for h in range(lo, hi) if (q := on_plane(*point, h / 100))), default=None)
        return best[1] if best and best[0] < 0.12 else None

    found = {name: [] for name, _, _ in PARTS[1:]}
    found['head'] = []
    for o in obs:
        if 'ankle' not in o['still']:
            continue
        foot = on_plane(*o['still']['ankle'], PARTS[0][2])
        if not foot:
            continue
        for name, _, usual in PARTS[1:]:
            if name in o['still'] and (h := height_over(foot, o['still'][name], int(usual * 70), int(usual * 135))):
                found[name].append(h)
        if o['sure'] and (h := height_over(foot, o['still']['head'], 125, 190)):
            found['head'].append(h)
    levels = {'ankle': PARTS[0][2], 'head': HEAD_Y, **{name: usual for name, _, usual in PARTS[1:]}}
    for name, hs in found.items():
        if len(hs) >= 8:
            levels[name] = sorted(hs)[len(hs) // 2]
    middle = lambda vs: (sorted(vs)[(len(vs) - 1) // 2] + sorted(vs)[len(vs) // 2]) / 2
    raw = []
    for o in obs:
        hits = [g for name in o['still'] if (name != 'head' or o['sure']) and (g := on_plane(*o['still'][name], levels[name]))]
        if not hits and (g := on_plane(*o['still']['head'], levels['head'])):
            hits = [g]
        if hits:
            raw.append((o['t'], *to_local(middle([g[0] for g in hits]), middle([g[1] for g in hits]))))
    out = []
    first, last = spans[0][0], spans[-1][1]
    for a, b in spans:
        if b - a >= TRIM_MIN:      # 头一段的开头、末一段的结尾是走进走出画面，不掐
            a, b = (a if a == first and entered else a + EDGE_TRIM), (b if b == last and exited else b - EDGE_TRIM)
        inside = [p for p in raw if a - 1e-6 <= p[0] <= b + 1e-6]
        n = max(1, round((b - a) / STEP))
        for k in range(n + 1):
            t = a + (b - a) * k / n
            near = [p for p in inside if abs(p[0] - t) <= SMOOTH / 2]
            if near:
                out.append([round(t, 2)] + [round(sorted(p[j] for p in near)[len(near) // 2], 2) for j in (1, 2)])
    return out, {k: round(v, 2) for k, v in levels.items()}


def main():
    folder = Path(sys.argv[1])
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / 'tracks.js'
    first = json.loads((folder / 'observations.jsonl').open(encoding='utf-8').readline())
    width, height = first['width'], first['height']
    steady, poses = steadier(width)
    rows, tracks = load(folder, steady)
    links = json.loads((folder / 'identity_links.json').read_text(encoding='utf-8'))
    sessions = json.loads((folder / 'sessions.json').read_text(encoding='utf-8'))
    on_plane = camera(width, height)
    front = SHELF['x'] - SHELF['depth'] / 2     # 货架正面的 x

    def to_local(x, z):
        """场景坐标 → 货架本地：a 沿货架（朝摄像头那头为正），d 离货架正面多远；按人能站的范围收一下"""
        d = min(max(front - x, STAND_OFF), front - AISLE_X0 - WALL_OFF)
        return (z - SHELF['z'], d)

    pieces, cuts = split_switches(tracks, width)
    people = stitch(pieces, links, width, height)
    media_t = lambda ms: max(0.0, (round(ms / 1000 * rows[-1]['index'] / (rows[-1]['time_ms'] / 1000)) - MEDIA_SKIP) / MEDIA_FPS)
    out_people, owner = [], {}
    for n, person in enumerate(people):
        key = person['profile'] or f'U{n + 1:02d}'
        spans = []
        for piece in sorted(person['pieces'], key=lambda p: p['t0']):
            owner[piece['id']] = key
            if spans and piece['t0'] <= spans[-1][1] + 0.1:
                spans[-1][1] = max(spans[-1][1], piece['t1'])
            else:
                spans.append([piece['t0'], piece['t1']])
        first, last = min(person['pieces'], key=lambda p: p['t0']), max(person['pieces'], key=lambda p: p['t1'])
        pts, levels = positions(person, spans, on_plane, to_local, first['entered'], last['exited'])
        out_people.append({
            'key': key, 'profile': person['profile'],
            'matchedAt': None if person['matched_at'] is None else round(person['matched_at'], 2),
            'tracks': sorted({p['id'] for p in person['pieces']}),
            'entered': first['entered'], 'exited': last['exited'],
            'seen': [[round(a, 2), round(b, 2)] for a, b in spans], 'pts': pts,
        })
        print(key, '各处高度', levels)
    out_sessions = []
    for s in sessions:
        start, end = media_t(s['start_ms']), media_t(s['end_ms'])
        piece = max((p for p in pieces if p['track'] == s['person_id']),
                    key=lambda p: min(p['t1'], end) - max(p['t0'], start))
        identity = s.get('identity') or {}
        out_sessions.append({'id': s['id'], 'track': s['person_id'], 'person': owner[piece['id']],
                             'start': round(start, 2), 'end': round(end, 2), 'level': s.get('shelf_level'),
                             'identity': identity.get('status'), 'eventPerson': identity.get('profile_id')})
    switches = [{'track': c['track'], 'at': c['at'], 'label': c['label'], 'person': owner[c['piece']]} for c in cuts]
    one = lambda v: json.dumps(v, ensure_ascii=False)
    body = ['{', f"  source: {one(folder.name)},", '  people: [']
    for p in out_people:
        head = ', '.join(f'{k}: {one(v)}' for k, v in p.items() if k != 'pts')
        body += [f'    {{ {head},', f"      pts: {one(p['pts'])} }},"]
    body += ['  ],', '  sessions: ['] + [f'    {one(x)},' for x in out_sessions] + ['  ],']
    body += ['  switches: ['] + [f'    {one(x)},' for x in switches] + ['  ],']
    if poses:      # 每 0.1 秒一个机位
        every = round(MEDIA_FPS * CAM_STEP)
        body += [f'  camera: {{ step: {CAM_STEP}, poses: {one(poses[::every])} }},']
    body += ['}']
    lines = ['// 货架摄像头这一路里每个人的轨迹和会话。由 tools/build_tracks.py 从 ParTrace Vision 的分析输出生成，不要手改。',
             '// people：接好以后的每个人。seen 是画面里被跟着的各段（录像秒数），两段之间是被挡住没跟上；matchedAt 是算法对上档案的那一刻；',
             '// pts 是位置，每 0.2 秒一个点 [秒, 沿货架的位置, 离货架正面多远]，单位米，货架本地坐标（沿货架以朝摄像头那头为正）。',
             '// sessions：算法记下的取件会话。identity 是会话这一级的身份结论，eventPerson 是事件里写的人（没对上就是 null）。',
             '// switches：轨迹编号跳到别人身上的地方。at 之后这条轨迹实际跟的是 person，画面上却还标着 label。',
             '// camera：录像是手持拍的，这是镜头每 step 秒的朝向 [水平转角, 俯角, 歪斜, 视场角]（度）；水平转角 0 是朝 −z，往 +x 转为正',
             'export const shelfRun = ' + '\n'.join(body) + ';', '']
    target.write_text('\n'.join(lines), encoding='utf-8')
    for p in out_people:
        print(p['key'], 'tracks', p['tracks'], 'seen', p['seen'], 'matchedAt', p['matchedAt'], 'entered', p['entered'], 'exited', p['exited'],
              'pts', len(p['pts']))
    print('sessions', out_sessions)
    print('switches', switches)


if __name__ == '__main__':
    main()
