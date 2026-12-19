#!/bin/bash
set -euo pipefail
grep -aq 'Jetson Nano' /proc/device-tree/model || { echo 'Check hardware before building'; exit 1; }
trt=/usr/src/tensorrt/bin/trtexec
test -x "$trt" || trt=$(command -v trtexec)
"$trt" --onnx=yolo26n-pose.onnx --saveEngine=door.next.engine --fp16 --workspace=512 --duration=5 2>&1 | tee build.log
mv door.next.engine door.engine
