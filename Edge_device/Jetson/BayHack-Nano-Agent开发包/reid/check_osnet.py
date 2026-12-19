"""Offline check. Run from this directory with argument nano, rk or cpu."""
import sys
import numpy as np

def preprocess(x):
    x=x.astype(np.float32)/255.
    x=(x-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)
    return np.ascontiguousarray(x.transpose(2,0,1)[None])

def verify(run):
    with np.load('test.npz',allow_pickle=False) as data:
        scores=[]
        for rgb,ref in zip(data['rgb'],data['expected']):
            vec=np.asarray(run(rgb),dtype=np.float32).reshape(-1)
            if vec.shape!=(512,) or not np.isfinite(vec).all() or np.linalg.norm(vec)<1e-8:
                raise ValueError('invalid OSNet embedding')
            scores.append(float(np.dot(ref,vec/np.linalg.norm(vec))))
    print('synthetic cosine vs CPU:',scores)
    if min(scores)<.99:raise ValueError('Inspect layout, dtype, preprocessing and model version')

def nano():
    import tensorrt as trt
    import pycuda.autoinit
    import pycuda.driver as cuda
    logger=trt.Logger(trt.Logger.WARNING)
    runtime=trt.Runtime(logger)
    with open('osnet.engine','rb') as f: engine=runtime.deserialize_cuda_engine(f.read())
    if not engine or engine.num_bindings!=2:raise ValueError('Expected one input, one output')
    i=0 if engine.binding_is_input(0) else 1
    if tuple(engine.get_binding_shape(i))!=(1,3,256,128):raise ValueError('unexpected input')
    ctx=engine.create_execution_context()
    host=[np.empty(tuple(engine.get_binding_shape(k)),dtype=trt.nptype(engine.get_binding_dtype(k))) for k in range(2)]
    buf=[cuda.mem_alloc(a.nbytes) for a in host]
    def run(x):
        host[i][:]=preprocess(x)
        cuda.memcpy_htod(buf[i],host[i])
        if not ctx.execute_v2([int(p) for p in buf]):raise RuntimeError('TensorRT inference failed')
        cuda.memcpy_dtoh(host[1-i],buf[1-i])
        return host[1-i]
    verify(run)

def rk():
    from rknnlite.api import RKNNLite
    net=RKNNLite()
    try:
        if net.load_rknn('osnet.rknn') or net.init_runtime():raise RuntimeError('Check RKNN runtime')
        verify(lambda x:net.inference(inputs=[x[None]])[0])
    finally:net.release()

def cpu():
    import onnxruntime as ort
    s=ort.InferenceSession('osnet.onnx',providers=['CPUExecutionProvider'])
    verify(lambda x:s.run(None,{'rgb':preprocess(x)})[0])

if __name__=='__main__':
    {'nano':nano,'rk':rk,'cpu':cpu}[sys.argv[1]]()
