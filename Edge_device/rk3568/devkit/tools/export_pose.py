from pathlib import Path
import hashlib,json,os
os.environ['YOLO_AUTOINSTALL']='False'
os.environ['YOLO_OFFLINE']='True'
os.environ['YOLO_CONFIG_DIR']=str(Path.cwd()/'.yolo')
from ultralytics import YOLO
import onnx
import argparse,shutil
parser=argparse.ArgumentParser()
parser.add_argument('out',type=Path)
outdir=parser.parse_args().out
outdir.mkdir(parents=True,exist_ok=False)
root=Path(__file__).resolve().parent.parent
p=outdir.resolve()/'yolo26n-pose.pt'
shutil.copyfile(root/'weights'/p.name,p)
if hashlib.sha256(p.read_bytes()).hexdigest()!=json.loads((root/'pose/manifest.json').read_text())['sha256']:
    raise ValueError("Weight mismatch")
model=YOLO(str(p))
assert model.task=='pose'
out=model.export(format='onnx',imgsz=640,batch=1,device='cpu',dynamic=False,opset=12,simplify=True,end2end=False,nms=False)
g=onnx.load(out)
onnx.checker.check_model(g)
for t in list(g.graph.input)+list(g.graph.output):
    print(t.name,[d.dim_value for d in t.type.tensor_type.shape.dim])
