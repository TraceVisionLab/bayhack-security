#!/usr/bin/env python3
"""把自带的两段录像和分析结果，照边缘设备的接口报给后端。没有边缘设备时用它给后端一批能演示的数据。

报上去的内容：三个人各建一份档案（特征向量是占位数据，不能用来比对人），各一条进门事件（in），
货架前两次取件（interaction，各带 5 张关键帧），每条事件带一段从原录像里切出来的片段；再登记几件在架的包裹。
门口那段录像在人离开之前就结束了，所以没有离开事件（out）。

    python3 tools/edge_replay.py                 # 报给本机后端 http://127.0.0.1:18000 ，事件时间落在刚刚过去的 40 秒
    python3 tools/edge_replay.py --realtime      # 从现在起照真实节奏一条一条报，孪生页面上能看到人陆续出现
    python3 tools/edge_replay.py --raw           # 照算法的原始输出报：第一次取件没认出是谁（human_id 为 null）
    python3 tools/edge_replay.py --dry-run       # 只切片、打印要报什么，不发请求

只用标准库，切片和取帧要本机有 ffmpeg。默认只往本机后端报；报到别的机器要加 --allow-remote。
事件接口不是幂等的：同一个后端上报过一次以后，再跑要加 --again，否则会多出一批重复事件。
"""
import argparse
import datetime as dt
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SOURCES = {
    'door': {'file': os.path.join(ROOT, 'media', 'anker-door.mp4'), 'duration': 14.9, 'camera': 'CAM-1'},
    'shelf': {'file': os.path.join(ROOT, 'media', 'anker-shelf.mp4'), 'duration': 25.57, 'camera': 'CAM-2'},
}
# 货架那段录像比门口那段晚几秒开始。两段录像没有共同时钟，这是孪生页面按「每个人都来得及从门口走到货架」推算的值
SHELF_DELAY = 10.5
DEFAULT_SHELF_ID = 1

# 门口那一路的会话（sessions.js）：档案号、人在画面里的起止（门口录像秒数）
DOOR = [('G0004', 6.6, 9.0), ('G0005', 11.6, 12.9), ('G0006', 13.1, 14.6)]
# 货架那一路的取件会话（tracks.js 的 sessions，货架录像秒数）。algo 是算法在事件里记的人，
# who 是把被挡断的轨迹接起来、再照门口的档案补全以后归到的人。默认报 who，--raw 报 algo
SHELF = [
    {'id': 's0001', 'algo': None, 'who': 'G0005', 'start': 5.73, 'end': 8.57, 'level': 3},
    {'id': 's0002', 'algo': 'G0004', 'who': 'G0004', 'start': 17.23, 'end': 22.73, 'level': 3},
]
# 在架的包裹：单号、取件码、层。和孪生场景里货架上摆的那几件是同一批编号
PARCELS = [
    ('JD728241119560', 'A1-1037', 1), ('ZTO557921062370', 'A2-1111', 2), ('YD457049884234', 'A2-1185', 2),
    ('YT436550535202', 'A3-1259', 3), ('ZTO711438069968', 'A3-1296', 3), ('JD477641660513', 'A3-1333', 3),
    ('JD884972123927', 'A4-1370', 4),
]
PAD = {'in': (1.0, 0.6), 'interaction': (1.5, 1.0)}   # 片段比事件前后各多切几秒


def stamp(base, seconds):
    """base 之后 seconds 秒，写成接口要的格式（UTC，毫秒）。"""
    at = base + dt.timedelta(milliseconds=round(seconds * 1000))
    return at.strftime('%Y-%m-%dT%H:%M:%S.') + '%03dZ' % (at.microsecond // 1000)


def file_stamp(timestamp):
    return timestamp.translate(str.maketrans('', '', '-:.'))


def run_ffmpeg(args):
    done = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args], capture_output=True, text=True)
    if done.returncode:
        sys.exit('ffmpeg 失败：' + done.stderr.strip()[:400])


def cut_clip(src, start, length, out):
    run_ffmpeg(['-ss', f'{start:.3f}', '-t', f'{length:.3f}', '-i', src, '-an', '-c:v', 'libx264', '-preset', 'veryfast',
                '-crf', '23', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out])


def grab_frame(src, at, out):
    run_ffmpeg(['-ss', f'{at:.3f}', '-i', src, '-frames:v', '1', '-q:v', '3', out])


def placeholder_feature(human_id):
    """占位的 512 维特征：每个人固定一组、互不相同的单位向量。不是从画面里提取的，不能用来比对。"""
    rng = random.Random('replay-' + human_id)
    v = [rng.gauss(0, 1) for _ in range(512)]
    norm = sum(x * x for x in v) ** 0.5
    return [round(x / norm, 6) for x in v]


class Backend:
    def __init__(self, base):
        self.base = base.rstrip('/') + '/api/v1'

    def call(self, method, path, body=None, headers=None, ok=(200, 201)):
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as err:
            status, raw = err.code, err.read()
        except urllib.error.URLError as err:
            sys.exit(f'连不上后端 {self.base}：{err.reason}')
        try:
            data = json.loads(raw.decode('utf-8')) if raw else None
        except ValueError:
            data = None
        if status not in ok:
            sys.exit(f'{method} {path} 返回 {status}：{raw.decode("utf-8", "replace")[:400]}')
        return status, data

    def get(self, path, ok=(200,)):
        return self.call('GET', path, ok=ok)

    def post_json(self, path, payload, ok=(200, 201)):
        return self.call('POST', path, json.dumps(payload).encode('utf-8'), {'Content-Type': 'application/json'}, ok)

    def post_form(self, path, parts, ok=(200, 201)):
        """parts：[(字段名, 文件名或 None, 内容类型, 字节)]"""
        boundary = uuid.uuid4().hex
        chunks = []
        for name, filename, ctype, data in parts:
            head = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
            if filename:
                head += f'; filename="{filename}"'
            chunks += [f'{head}\r\nContent-Type: {ctype}\r\n\r\n'.encode('utf-8'), data, b'\r\n']
        chunks.append(f'--{boundary}--\r\n'.encode('utf-8'))
        return self.call('POST', path, b''.join(chunks), {'Content-Type': f'multipart/form-data; boundary={boundary}'}, ok)


def plan_events(raw, delay):
    """要报的事件，按结束时刻排。时刻都是时间线秒数：门口录像的 0 秒是时间线的 0 秒。"""
    events = []
    for human, a, b in DOOR:
        events.append({'key': f'in-{human}', 'human': human, 'action': 'in', 'feed': 'door', 'shift': 0.0, 'a': a, 'b': b})
    for s in SHELF:
        events.append({'key': f'{s["id"]}', 'human': s['algo'] if raw else s['who'], 'action': 'interaction', 'feed': 'shelf',
                       'shift': delay, 'a': s['start'], 'b': s['end'], 'level': s['level']})
    for e in events:
        src = SOURCES[e['feed']]
        before, after = PAD[e['action']]
        e['clip0'] = max(0.0, e['a'] - before)                       # 片段在原录像里的起点
        e['clip1'] = min(src['duration'], e['b'] + after)
        e['end'] = e['b'] + e['shift']
    return sorted(events, key=lambda e: e['end'])


def main():
    ap = argparse.ArgumentParser(description='把自带的两段录像和分析结果照边缘设备的接口报给后端')
    ap.add_argument('--backend', default=os.environ.get('BACKEND_URL', 'http://127.0.0.1:18000'), help='后端地址，不带 /api/v1')
    ap.add_argument('--allow-remote', action='store_true', help='后端不在本机时必须加，确认要往那台机器写数据')
    ap.add_argument('--again', action='store_true', help='这个后端已经报过一次，仍然再报一批')
    ap.add_argument('--raw', action='store_true', help='照算法的原始输出报：没归到人的取件 human_id 为 null')
    ap.add_argument('--realtime', action='store_true', help='从现在起照真实节奏一条一条报')
    ap.add_argument('--shelf-id', type=int, default=DEFAULT_SHELF_ID, help='事件和包裹使用的数字货架号')
    ap.add_argument('--shelf-delay', type=float, default=SHELF_DELAY, help='货架录像比门口录像晚几秒开始（推算值）')
    ap.add_argument('--no-parcels', action='store_true', help='不登记包裹')
    ap.add_argument('--dry-run', action='store_true', help='只切片、打印计划，不发请求')
    args = ap.parse_args()
    if not 1 <= args.shelf_id <= 2147483647:
        ap.error('--shelf-id 必须为 1–2147483647 的整数')

    host = urllib.parse.urlsplit(args.backend).hostname or ''
    local = host in ('127.0.0.1', 'localhost', '::1') or host.endswith('.localhost')
    if not local and not args.allow_remote:
        sys.exit(f'{args.backend} 不是本机地址。确认要往这台机器写入演示数据的话，加 --allow-remote 再跑。没有发送任何请求。')
    if not shutil.which('ffmpeg'):
        sys.exit('找不到 ffmpeg：切片和取帧要用它。')
    for src in SOURCES.values():
        if not os.path.exists(src['file']):
            sys.exit(f'找不到录像 {src["file"]}')

    events = plan_events(args.raw, args.shelf_delay)
    total = max(e['end'] for e in events)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    # 时间线的 0 秒落在哪一刻：照真实节奏报就从现在起，否则让整段刚好在现在之前结束
    base = now + dt.timedelta(seconds=1) if args.realtime else now - dt.timedelta(seconds=int(total) + 3)
    api = Backend(args.backend)

    note = os.path.join(ROOT, 'replay-seed.json')
    try:
        with open(note, encoding='utf-8') as f:
            runs = json.load(f).get('runs', [])
    except (OSError, ValueError):
        runs = []

    if not args.dry_run:
        api.get('/events?limit=1')
        previous = next((r for r in reversed(runs) if r['backend'] == args.backend), None)
        if previous and previous['recordings'] and not args.again:
            last = previous['recordings'][-1]['event_id']
            if api.get(f'/events/{last}', ok=(200, 404))[0] == 200:
                sys.exit('已向此后端上报过事件，重复上报请加 --again。没有写入任何数据。')

    print(f'后端 {args.backend}  时间线 0 秒 = {stamp(base, 0)}  {"原始归属" if args.raw else "整理后的归属"}'
          f'{"  照真实节奏" if args.realtime else ""}{"  （演练，不发请求）" if args.dry_run else ""}')
    made, enrolled = [], {}
    with tempfile.TemporaryDirectory(prefix='edge-replay-') as tmp:
        for e in events:
            src = SOURCES[e['feed']]
            if args.realtime and not args.dry_run:
                wait = (base + dt.timedelta(seconds=e['end'] + 0.3) - dt.datetime.now(dt.timezone.utc)).total_seconds()
                if wait > 0:
                    time.sleep(wait)
            human = e['human']
            if human and human not in enrolled and not args.dry_run:
                # 档案在这个人头一回被报上来之前建：封面取门口画面里有这个人的一帧
                seen = next((d for d in DOOR if d[0] == human), None)
                cover = os.path.join(tmp, f'cover-{human}.jpg')
                grab_frame(SOURCES['door']['file'], (seen[1] + seen[2]) / 2 if seen else 1.0, cover)
                start, end = stamp(base, seen[1]), stamp(base, seen[2])
                profile = {'camera_id': SOURCES['door']['camera'], 'action': 'in',
                           'started_at': start, 'ended_at': end, 'first_seen_at': start,
                           'features': [placeholder_feature(human)], 'captured_at': [start]}
                _, created = api.post_form('/person-profiles', [
                    ('profile', 'profile.json', 'application/json', json.dumps(profile).encode('utf-8')),
                    ('cover', 'cover.jpg', 'image/jpeg', open(cover, 'rb').read()),
                ])
                enrolled[human] = created['human_id']
                print(f'  建档 {human}（占位特征向量）')

            clip = os.path.join(tmp, f'{e["key"]}.mp4')
            cut_clip(src['file'], e['clip0'], e['clip1'] - e['clip0'], clip)
            shift = e['shift']
            start, end = stamp(base, e['clip0'] + shift), stamp(base, e['clip1'] + shift)
            video_name = f'{file_stamp(start)}_{file_stamp(end)}.mp4'
            manifest = {
                'recording': {'started_at': start, 'ended_at': end, 'file_name': video_name},
                'event': {'human_id': enrolled.get(human), 'action': e['action'], 'camera_id': src['camera'],
                          'started_at': stamp(base, e['a'] + shift), 'ended_at': stamp(base, e['b'] + shift)},
            }
            files = [(video_name, 'video/mp4', open(clip, 'rb').read())]
            if e['action'] == 'interaction':
                images = []
                for i in range(5):
                    at = e['a'] + (e['b'] - e['a']) * (0.1 + 0.2 * i)   # 取件那一段的 10%、30%、50%、70%、90% 处
                    name = file_stamp(stamp(base, at + shift)) + '.jpg'
                    grab_frame(src['file'], at, os.path.join(tmp, name))
                    images.append({'file_name': name, 'captured_at': stamp(base, at + shift)})
                    files.append((name, 'image/jpeg', open(os.path.join(tmp, name), 'rb').read()))
                manifest['action_detail'] = {'shelf_id': args.shelf_id, 'levels': e['level'], 'images': images, 'review_reasons': []}

            what = {'in': '进门', 'interaction': f'取件 {args.shelf_id}-{e.get("level")}'}[e['action']]
            line = f'  {manifest["event"]["started_at"][11:23]}  {src["camera"]}  {human or "未识别":<8} {what}  片段 {e["clip1"] - e["clip0"]:.1f} s'
            if args.dry_run:
                print(line)
                continue
            # 回放源只有原片，演示时用同一份内容填充双版附件。
            paired = [(group, *part) for group in ('original_files', 'annotated_files') for part in files]
            _, got = api.post_form('/edge/recordings', [('manifest', 'manifest.json', 'application/json', json.dumps(manifest).encode('utf-8')), *paired])
            made.append({'recording_id': got['recording_id'], 'event_id': got['event_id'], 'feed': e['feed'], 'src0': round(e['clip0'], 3),
                         'started_at': manifest['recording']['started_at']})
            print(f'{line}  → 事件 {got["event_id"]}')

        if not args.no_parcels:
            for parcel_no, pickup, level in PARCELS:
                record = {'client_record_id': f'replay-inbound-{parcel_no}-{stamp(base, 0)}', 'parcel_no': parcel_no, 'record_type': 'inbound',
                          'pickup_code': pickup, 'shelf_id': args.shelf_id, 'levels': level, 'occurred_at': stamp(base, -3600)}
                if not args.dry_run:
                    api.post_json('/parcels/scan-records', record)
            print(f'  {"将登记" if args.dry_run else "登记"}在架包裹 {len(PARCELS)} 件（货架 {args.shelf_id} 的 1–4 层）')

    if args.dry_run:
        return
    # 记下这一批是从哪两段录像的哪一秒切出来的：货架那段是手持拍的，孪生页面的机位视角要照这个跟着镜头动；页面也据此标出「回放上报」
    runs.append({'backend': args.backend, 'base': stamp(base, 0), 'shelf_delay': args.shelf_delay, 'raw': args.raw, 'recordings': made})
    with open(note, 'w', encoding='utf-8') as f:
        json.dump({'runs': runs[-20:]}, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print(f'报完：事件 {len(made)} 条，新建档案 {len(enrolled)} 份。人物特征向量是占位数据，不能用来比对。')


if __name__ == '__main__':
    main()
