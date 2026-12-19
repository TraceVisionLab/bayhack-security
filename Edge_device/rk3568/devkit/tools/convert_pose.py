from rknn.api import RKNN
from pathlib import Path
import argparse
parser=argparse.ArgumentParser()
parser.add_argument('out',type=Path)
outdir=parser.parse_args().out
outdir.mkdir(parents=True,exist_ok=False)
root=Path(__file__).resolve().parent.parent
r=RKNN(verbose=False)
try:
    for name,kw in [
      ('config',dict(target_platform='rk3568',mean_values=[[0,0,0]],std_values=[[255,255,255]])),
      ('load_onnx',dict(model=str(root/'pose/yolo26n-pose.onnx'))),
      ('build',dict(do_quantization=False)),
      ('export_rknn',dict(export_path=str(outdir/'shelf.rknn')))]:
        code=getattr(r,name)(**kw)
        if code!=0: raise RuntimeError((name,code))
finally:
    r.release()
