BayHack offline edge test | ParTrace f07ab2a | YOLO26n-Pose
Check SHA256SUMS with sha256sum -c SHA256SUMS. Run bash probe.sh.
Nano: JetPack 4, system Python + TensorRT 8 + PyCUDA + NumPy + OpenCV.
  bash build-nano.sh
  python3 smoke.py nano
  python3 run.py nano A door.mp4 --entry ltr
RK3568: matching RKNPU2 driver, RKNN Toolkit Lite2, NumPy + OpenCV.
  python3 smoke.py rk
  python3 run.py rk B shelf.mp4 --roi 320 120 920 640
Replace ROI with real shelf x1 y1 x2 y2 in video pixels. ltr means entering left to right.
Exported by RKNN Toolkit2 2.5.0, no INT8. Compiler logged "Unkown op target: 0".
Simulator comparison passed for person counts on 10 keyframes. Board validation pending.
These tools read at most the first 60 seconds of a fixed-camera CFR video.
They use a test IoU tracker. Candidates are not proof of parcel removal.
No uploads, template registration, cross-camera identity matching or autostart.
