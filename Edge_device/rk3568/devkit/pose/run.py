"""Short fixed-camera video acceptance test. No upload."""
import argparse, time, json
import cv2
import numpy as np

def backend(target):
    if target == "onnx":
        import onnxruntime as ort
        net=ort.InferenceSession('yolo26n-pose.onnx',providers=['CPUExecutionProvider'])
        return lambda x: net.run(None,{net.get_inputs()[0].name:nchw(x)})[0]
    if target == "rk":
        from rknnlite.api import RKNNLite
        net=RKNNLite()
        if net.load_rknn('shelf.rknn') or net.init_runtime():
            raise RuntimeError('Check librknnrt and NPU driver')
        return lambda x: net.inference(inputs=[x[None]])[0]
    import tensorrt as trt
    import pycuda.autoinit
    import pycuda.driver as cuda
    logger=trt.Logger(trt.Logger.WARNING)
    runtime=trt.Runtime(logger)
    with open('door.engine','rb') as f:
        engine=runtime.deserialize_cuda_engine(f.read())
    if not engine or engine.num_bindings!=2:
        raise RuntimeError('Expected static input and one output')
    ctx=engine.create_execution_context()
    i=0 if engine.binding_is_input(0) else 1
    out=np.empty(tuple(engine.get_binding_shape(1-i)),dtype=trt.nptype(engine.get_binding_dtype(1-i)))
    dtype=trt.nptype(engine.get_binding_dtype(i))
    mem=[cuda.mem_alloc(int(trt.volume(engine.get_binding_shape(k)))*np.dtype(trt.nptype(engine.get_binding_dtype(k))).itemsize) for k in range(2)]
    def run(x,keep=(runtime,engine,logger)):
        cuda.memcpy_htod(mem[i],nchw(x).astype(dtype))
        if not ctx.execute_v2([int(m) for m in mem]): raise RuntimeError('inference failed')
        cuda.memcpy_dtoh(out,mem[1-i])
        return out
    return run

def nchw(x):
    return np.ascontiguousarray(x.transpose(2,0,1)[None],dtype=np.float32)/255.

def detect(frame,run):
    h,w=frame.shape[:2]
    s=min(640./w,640./h)
    a,b=round(w*s),round(h*s)
    l,t=(640-a)//2,(640-b)//2
    rgb=np.full((640,640,3),114,np.uint8)
    rgb[t:t+b,l:l+a]=cv2.resize(frame,(a,b))[:,:,::-1]
    p=np.asarray(run(rgb),dtype=np.float32).squeeze()
    if p.shape==(56,8400): p=p.T
    if p.shape!=(8400,56) or not np.isfinite(p).all(): raise ValueError(('unexpected output',p.shape))
    p=p[p[:,4]>.15].copy()
    if not len(p): return []
    p[:,:2]-=p[:,2:4]/2
    ids=cv2.dnn.NMSBoxes(p[:,:4].tolist(),p[:,4].tolist(),.15,.5)
    people=[]
    for i in np.asarray(ids).flatten():
        x,y,bw,bh=p[i,:4]
        box=(np.array([x,y,x+bw,y+bh])-[l,t,l,t])/s
        k=p[i,5:].reshape(17,3).copy()
        k[:,:2]=(k[:,:2]-[l,t])/s
        people.append(dict(box=box.tolist(),keypoints=k.tolist()))
    return people

def iou(a,b):
    def area(x): return max(0,x[2]-x[0])*max(0,x[3]-x[1])
    common=area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
    return common/max(1,area(a)+area(b)-common)

def analyze(rows,width,role,entry):
    from station_vision.runtime_parameters import defaults
    if role=='A':
        from station_vision.reid.direction import movement_events
        return movement_events(rows,width,defaults()['a_direction'],entry=='ltr')[0]
    from station_vision.shelf_session.detector import SessionMachine,SessionSettings
    m=SessionMachine(SessionSettings(max_start_gap_ms=300))
    for row in rows: m.update(row)
    return m.finish(rows[-1]['time_ms'])

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('target',choices=['nano','rk','onnx'])
    ap.add_argument('role',choices=['A','B'])
    ap.add_argument('video')
    ap.add_argument('--entry',choices=['ltr','rtl'])
    ap.add_argument('--roi',type=int,nargs=4,metavar=('x1','y1','x2','y2'))
    args=ap.parse_args()
    cap=cv2.VideoCapture(args.video)
    fps=cap.get(cv2.CAP_PROP_FPS)
    ok,frame=cap.read()
    if not ok or not 0<fps<=120: ap.error('Use a readable constant-rate MP4')
    h,w=frame.shape[:2]
    zones=[]
    if args.role=='B':
        if not args.roi: ap.error('Shelf rectangle required in video pixels, frame {}x{}'.format(w,h))
        x,y,r,b=args.roi
        if not (0<=x<r<=w and 0<=y<b<=h): ap.error('Invalid shelf rectangle')
        zones=[dict(id='shelf',polygon=[[x,y],[r,y],[r,b],[x,b]])]
    elif not args.entry: ap.error('Specify --entry ltr or rtl')
    run=backend(args.target)
    rows,tracks,times=[],{},[]
    idx,serial=0,0
    stride=max(1,round(fps/10))
    while ok and idx<fps*60:
        if idx%stride==0:
            start=time.monotonic()
            people=detect(frame,run)
            times.append((time.monotonic()-start)*1000)
            ms=idx*1000/fps
            tracks={k:v for k,v in tracks.items() if ms-v[0]<=450}
            free=set(tracks)
            for person in people:
                score,k=max([(iou(person['box'],tracks[key][1]),key) for key in free] or [(0,None)])
                if score<.25:
                    serial+=1
                    k='T'+str(serial)
                else: free.remove(k)
                tracks[k]=(ms,person['box'])
                person.update(id=k,track_id=k)
            rows.append(dict(frame_id='f%06d'%idx,source_frame_index=idx,time_ms=ms,width=w,height=h,
                             registration_valid=True,shelf_polygons=zones,people=people))
        idx+=1
        ok,frame=cap.read()
    cap.release()
    events=analyze(rows,w,args.role,args.entry)
    print(json.dumps(dict(sampled=len(rows),with_people=sum(bool(r['people']) for r in rows),
        detection_p50_ms=round(float(np.median(times)),1),events=events),indent=2))
if __name__=='__main__': main()
