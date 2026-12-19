#!/bin/bash
set -u
if [ ! -r /proc/device-tree/model ]; then echo "No board model found"; exit 1; fi
tr '\0' ' ' < /proc/device-tree/model; echo
tr '\0' ' ' < /proc/device-tree/compatible; echo
uname -mr
grep PRETTY_NAME /etc/os-release
free -h
df -h "$HOME"
ip -br addr show wg0
ls -l /dev/video* /dev/dri/render* /dev/rknpu* 2>/dev/null
command -v v4l2-ctl >/dev/null && v4l2-ctl --list-devices
command -v gst-inspect-1.0 >/dev/null && gst-inspect-1.0 |grep -Ei 'mpph264enc|nvv4l2h264enc|nvarguscamerasrc'
head -1 /etc/nv_tegra_release 2>/dev/null
ls /usr/src/tensorrt/bin/trtexec 2>/dev/null
ldconfig -p |grep -E 'nvinfer|rknnrt|rockchip_mpp'
if test -r /sys/kernel/debug/rknpu/version; then cat /sys/kernel/debug/rknpu/version; fi
python3 - <<'PY'
import sys,importlib
print(sys.version)
for name in ('cv2','numpy','tensorrt','pycuda.driver','rknnlite.api'):
    try:
        m=importlib.import_module(name)
        print(name,getattr(m,'__version__','ok'))
    except Exception as e: print(name,str(e))
PY
