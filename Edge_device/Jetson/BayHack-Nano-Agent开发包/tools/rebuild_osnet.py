"""Run on the conversion host, not on a board. Output goes to an empty directory."""
import argparse, hashlib,sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent.parent
def main():
    p=argparse.ArgumentParser()
    p.add_argument('format',choices=['onnx','rknn'])
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    if a.format=='onnx':
        sys.path.insert(0,str(ROOT/'reference/partrace/vision'))
        import torch,onnx
        from station_vision.reid.encoder import OSNetEncoder
        src=ROOT/'weights/osnet_x0_5_msmt17.pth'
        if hashlib.sha256(src.read_bytes()).hexdigest()!='e96cbd20ee9cc3c6dcc0e8f4fbba8c8069d47647a5a96a59ce381fb785c54f68':
            raise ValueError('source weight mismatch')
        torch.set_num_threads(2)
        enc=OSNetEncoder(ROOT,device='cpu',weights=str(src.relative_to(ROOT)))
        dest=str(a.out/'osnet.onnx')
        torch.onnx.export(enc.model,torch.zeros(1,3,256,128),dest,input_names=['rgb'],output_names=['embedding'],opset_version=12,dynamo=False)
        onnx.checker.check_model(dest)
        import onnxruntime as ort
        from check_osnet import preprocess
        sess=ort.InferenceSession(dest,providers=['CPUExecutionProvider'])
        run=lambda x:sess.run(None,{'rgb':preprocess(x)})[0]
        compare(run)
    else:
        from rknn.api import RKNN
        r=RKNN(verbose=False)
        try:
            for name,kw in [('config',dict(target_platform='rk3568',mean_values=[[123.675,116.28,103.53]],std_values=[[58.395,57.12,57.375]])),('load_onnx',dict(model=str(ROOT/'reid/osnet.onnx'))),('build',dict(do_quantization=False)),('export_rknn',dict(export_path=str(a.out/'osnet.rknn'))),('init_runtime',{})]:
                if getattr(r,name)(**kw)!=0: raise RuntimeError(name)
            compare(lambda x:r.inference(inputs=[x[None]],data_format=['nhwc'])[0])
        finally:r.release()
def compare(run):
    with np.load(ROOT/'reid/test.npz',allow_pickle=False) as data:
        scores=[]
        for x,y in zip(data['rgb'],data['expected']):
            v=np.asarray(run(x),dtype=np.float32).reshape(512)
            scores.append(float((v/np.linalg.norm(v))@y))
    print('synthetic cosine vs CPU',scores)
    if not np.isfinite(scores).all() or min(scores)<.99:raise ValueError('compare failed')
if __name__=='__main__':main()
