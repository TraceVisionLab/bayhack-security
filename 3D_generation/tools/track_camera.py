#!/usr/bin/env python3
"""估计货架录像里镜头的晃动，写成 tools/camera_path.json，给 build_tracks.py 用。

货架那段录像是手持拍的，镜头一直在动（转了近 10°，还往前凑了一点）。机位只在参考帧上标定过（config.js 里 CAM-2 那一行），
别的帧要先知道画面相对参考帧怎么变了，才能把人的位置算对，孪生的机位视角也才能一直和录像对得上。

做法：每一帧和参考帧配背景上的特征点（人框、算法叠在画面上的分层线和文字先遮掉），解出两帧之间的单应变换；
镜头的运动基本是转动，再把单应拆成「转了多少 + 画面放大了多少」，换成这一帧的朝向和视场角。

用法：python3 tools/track_camera.py <算法输出目录> [录像，默认 media/anker-shelf.mp4]
需要 opencv-python 和 numpy（build_tracks.py 不需要）。CAM 改了要重跑。
"""
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

from build_tracks import CAM, MEDIA_SKIP

REFERENCE = 30          # 标定用的那一帧：录像 1.0 秒
MIN_INLIERS = 40        # 对上的背景点少于这个数，这一帧不信，拿前后帧补
SMOOTH = 2              # 前后各取几帧做平均，压掉逐帧的抖动


def overlay_mask(folder, width, height):
    """算法画在画面上不动的东西：货架分层的线和「第 n 层」的字、左上角两行说明"""
    mask = np.full((height, width), 255, np.uint8)
    cfg = json.loads((folder / 'config_snapshot.json').read_text(encoding='utf-8'))
    scale = width / cfg['shelf_calibration']['width']
    for zone in cfg['shelf_zones']:
        poly = (np.array(zone['polygon']) * scale).astype(np.int32)
        cv2.polylines(mask, [poly], True, 0, 9)
        cx, cy = poly.mean(axis=0).astype(int)
        cv2.rectangle(mask, (int(cx) - 40, int(cy) - 22), (int(cx) + 40, int(cy) + 22), 0, -1)
    cv2.rectangle(mask, (0, 0), (int(width * 0.55), int(height * 0.055)), 0, -1)
    return mask


def people_boxes(folder):
    rows = [json.loads(line) for line in (folder / 'observations.jsonl').open(encoding='utf-8')]
    return {r['index']: [p['box'] for p in r['people']] for r in rows}, rows[0]['width']


def rotation_of(m):
    """离 m 最近的旋转矩阵"""
    u, _, vt = np.linalg.svd(m)
    r = u @ vt
    return r if np.linalg.det(r) > 0 else u @ np.diag([1, 1, -1]) @ vt


def reference_rotation():
    """标定出来的机位：世界 → 相机（x 朝右、y 朝下、z 朝前）"""
    pos, target = np.array(CAM['position'], float), np.array(CAM['target'], float)
    f = (target - pos) / np.linalg.norm(target - pos)
    r = np.cross(f, [0, 1, 0]); r /= np.linalg.norm(r)
    u = np.cross(r, f)
    c, s = math.cos(math.radians(CAM.get('roll', 0))), math.sin(math.radians(CAM.get('roll', 0)))
    r, u = c * r + s * u, -s * r + c * u
    return np.array([r, -u, f])


def pose_of(rot, zoom):
    """世界 → 相机的旋转换成 [水平转角, 俯角, 歪斜, 视场角]（度）。水平转角 0 是朝 −z，往 +x 转为正"""
    r, u, f = rot[0], -rot[1], rot[2]
    yaw, pitch = math.atan2(f[0], -f[2]), math.asin(max(-1.0, min(1.0, -f[1])))
    r0 = np.cross(f, [0, 1, 0]); r0 /= np.linalg.norm(r0)
    u0 = np.cross(r0, f)
    roll = math.atan2(-float(u @ r0), float(u @ u0))
    fov = 2 * math.atan(math.tan(math.radians(CAM['fov'] / 2)) / zoom)
    return [round(math.degrees(v), 2) for v in (yaw, pitch, roll, fov)]


def main():
    folder = Path(sys.argv[1])
    root = Path(__file__).resolve().parent.parent
    video = Path(sys.argv[2]) if len(sys.argv) > 2 else root / 'media' / 'anker-shelf.mp4'
    cap = cv2.VideoCapture(str(video))
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    height, width = frames[0].shape[:2]
    base = overlay_mask(folder, width, height)
    boxes, source_width = people_boxes(folder)
    scale = width / source_width
    sift = cv2.SIFT_create(nfeatures=3000, contrastThreshold=0.02)
    clahe = cv2.createCLAHE(2.0, (8, 8))
    matcher = cv2.BFMatcher()

    def features(k):
        mask = base.copy()
        for i in range(k + MEDIA_SKIP - 1, k + MEDIA_SKIP + 2):          # 录像第 k 帧大约是原片第 k+2 帧，前后各放一帧
            for x0, y0, x1, y1 in boxes.get(i, []):
                cv2.rectangle(mask, (int(x0 * scale) - 14, int(y0 * scale) - 30), (int(x1 * scale) + 14, int(y1 * scale) + 14), 0, -1)
        return sift.detectAndCompute(clahe.apply(cv2.cvtColor(frames[k], cv2.COLOR_BGR2GRAY)), mask)

    ref_points, ref_desc = features(REFERENCE)
    to_frame, inliers = [None] * len(frames), [0] * len(frames)
    for k in range(len(frames)):
        points, desc = features(k)
        if desc is None or len(points) < 20:
            continue
        good = [m for m, n in matcher.knnMatch(ref_desc, desc, k=2) if m.distance < 0.75 * n.distance]
        if len(good) < MIN_INLIERS:
            continue
        src = np.float32([ref_points[m.queryIdx].pt for m in good])
        dst = np.float32([points[m.trainIdx].pt for m in good])
        h, keep = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
        if h is None or int(keep.sum()) < MIN_INLIERS:
            continue
        to_frame[k], inliers[k] = h / h[2, 2], int(keep.sum())
    known = [k for k, h in enumerate(to_frame) if h is not None]
    for k in range(len(frames)):                                         # 没解出来的帧：前后两帧之间按时间插
        if to_frame[k] is None:
            a = max((i for i in known if i < k), default=None)
            b = min((i for i in known if i > k), default=None)
            if a is None or b is None:
                to_frame[k] = to_frame[b if a is None else a]
            else:
                to_frame[k] = to_frame[a] + (to_frame[b] - to_frame[a]) * (k - a) / (b - a)
    stack = np.array(to_frame)
    smooth = np.array([stack[max(0, k - SMOOTH):k + SMOOTH + 1].mean(axis=0) for k in range(len(frames))])

    focal = (height / 2) / math.tan(math.radians(CAM['fov'] / 2))
    intr = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.0]])
    ref_rot = reference_rotation()
    to_ref, poses = [], []
    for h in smooth:
        inv = np.linalg.inv(h)
        to_ref.append([float(f'{v:.7g}') for v in (inv / inv[2, 2]).ravel()])
        m = np.linalg.inv(intr) @ h @ intr
        m /= np.cbrt(np.linalg.det(m))
        rows = np.linalg.norm(m, axis=1)
        poses.append(pose_of(rotation_of(m) @ ref_rot, (rows[0] + rows[1]) / 2 / rows[2]))
    out = {'reference': REFERENCE, 'size': [width, height], 'toRef': to_ref, 'poses': poses}
    (Path(__file__).resolve().parent / 'camera_path.json').write_text(json.dumps(out, separators=(',', ':')), encoding='utf-8')
    missing = len(frames) - len(known)
    print(f'{len(frames)} 帧，{missing} 帧是插出来的；对上的背景点最少 {min(inliers[k] for k in known)}，中位 {sorted(inliers)[len(inliers) // 2]}')
    for t in (0, 1, 5, 10, 15, 20, 25):
        k = min(len(frames) - 1, t * 30)
        print(f'  {t:2d} s  转角 {poses[k][0]:6.2f}  俯角 {poses[k][1]:6.2f}  歪斜 {poses[k][2]:6.2f}  视场角 {poses[k][3]:6.2f}')


if __name__ == '__main__':
    main()
