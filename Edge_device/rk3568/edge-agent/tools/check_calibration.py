#!/usr/bin/env python3
"""Draw calibration zones on a frame so a human can eyeball the polygons.

Usage:
  python tools/check_calibration.py --frame data/videos/interaction.mp4 \
      --at-sec 7 --config config/shelf_calibration.yaml --out /tmp/calib.jpg
  python tools/check_calibration.py --image some.jpg --config ...
Colors: level 1..N in a fixed palette; legend burned top-left OUTSIDE the
production evidence path (this is a debug tool, not evidence).
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from shelf_agent.interaction.calibration import Calibration  # noqa: E402

PALETTE = [(255, 80, 80), (80, 200, 80), (80, 80, 255), (255, 200, 0),
           (255, 0, 255), (0, 220, 220), (255, 140, 0), (150, 150, 255)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/shelf_calibration.yaml")
    ap.add_argument("--frame", default=None, help="video path (with --at-sec)")
    ap.add_argument("--at-sec", type=float, default=0.0)
    ap.add_argument("--image", default=None)
    ap.add_argument("--out", default="/tmp/calib_check.jpg")
    args = ap.parse_args()

    if args.image:
        img = cv2.imread(args.image)
    elif args.frame:
        cap = cv2.VideoCapture(args.frame)
        cap.set(cv2.CAP_PROP_POS_MSEC, args.at_sec * 1000)
        ok, img = cap.read()
        cap.release()
        if not ok:
            raise SystemExit(f"cannot read frame at {args.at_sec}s from {args.frame}")
    else:
        ap.error("--image or --frame required")

    cal = Calibration.from_yaml(args.config)
    zones = cal.zones()
    print(f"frame {img.shape[1]}x{img.shape[0]}, {len(zones)} level zones")
    for i, z in enumerate(zones):
        poly = np.asarray(z["polygon"], np.int32).reshape(-1, 1, 2)
        color = PALETTE[(z["level"] - 1) % len(PALETTE)]
        cv2.polylines(img, [poly], True, color, 3)
        cx, cy = poly.reshape(-1, 2).mean(axis=0).astype(int)
        label = f"{z['shelf_id']} L{z['level']}"
        cv2.putText(img, label, (int(cx) - 40, int(cy)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
        area = cv2.contourArea(poly)
        print(f"  {label}: area={area:.0f}px  pts={z['polygon']}")
    cv2.imwrite(args.out, img)
    print("wrote", args.out)


if __name__ == "__main__":
    main()
