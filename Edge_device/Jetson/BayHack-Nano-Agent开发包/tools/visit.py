"""Offline by default. With --post-test, only write to the isolated local service."""
import argparse, json, http.client, hashlib, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
def check(value, reason):
    if not value:
        raise ValueError(reason)
def read(file):
    return json.loads(file.read_text(encoding="utf8"))
def verify():
    for line in (ROOT/"SHA256SUMS").read_text().splitlines():
        digest,name=line.split("  ",1)
        check(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest, name+" SHA256 mismatch")
def request(path, data, mime, expected):
    c=http.client.HTTPConnection("127.0.0.1",18080,timeout=25)
    try:
        c.request("POST", "/api/v1/"+path,body=data,headers={"Content-Type":mime})
        r=c.getresponse()
        raw=r.read()
        if r.status!=expected:
            raise ValueError("HTTP {} on {} request_id={}".format(r.status,path,r.getheader("X-Request-ID")))
        return json.loads(raw.decode("utf8"))
    finally:
        c.close()
def multipart(parts):
    boundary="BayHackSyntheticData20261219"
    buf=bytearray()
    for field,fn,mime,content in parts:
        check(boundary.encode() not in content,"boundary collision")
        buf.extend(('--'+boundary+'\r\nContent-Disposition: form-data; name="'+field+'"; filename="'+fn+'"\r\nContent-Type: '+mime+'\r\n\r\n').encode())
        buf.extend(content)
        buf.extend(b'\r\n')
    buf.extend(('--'+boundary+'--\r\n').encode())
    return bytes(buf),'multipart/form-data; boundary='+boundary
def run(send):
    verify()
    person=None
    events=set()
    recordings=set()
    for n in range(1,8):
        d=ROOT/'proposal'/('%02d'%n)
        q=next(k for k in ('profile','body','manifest') if (d/(k+'.json')).exists())
        a=read(d/(q+'.json'))
        dest={'body':'person-profiles/exists','profile':'person-profiles','manifest':'edge/recordings'}[q]
        if q!='manifest':
            check(3<=len(a['features'])<=5 and len(a['features'])==len(a['captured_at']) and all(len(v)==512 for v in a['features']),"features")
        if q=='body':
            body,mime=json.dumps(a).encode(),'application/json'
        else:
            media=[]
            if q=='manifest':
                a['event']['human_id']=person
                frames=a.get('action_detail',{}).get('images',[])
                check(len(frames)==(5 if n==5 else 0),"action count")
                for variant in ('original','annotated'):
                    for folder,f,m in [('videos',a['recording']['file_name'],'video/mp4')]+[('keyframes',im['file_name'],'image/jpeg') for im in frames]:
                        media.append((variant+'_files',f,m,(d/variant/folder/f).read_bytes()))
            else:
                check('human_id' not in a and a['action']=='in',"invalid enrollment")
                media.append(('cover','cover.jpg','image/jpeg',(d/'cover.jpg').read_bytes()))
            body,mime=multipart([(q,q+'.json','application/json',json.dumps(a).encode())]+media)
        r=request(dest,body,mime,200 if q=='body' else 201) if send else read(d/'response.json')
        if q=='body':
            check(r['metric']=='cosine' and r['exists'] is (n!=1) and r['decision']==('no_match' if n==1 else 'matched') and r['human_id']==person,"Expected an empty test gallery followed by two matches")
        elif q=='profile':
            person=r['human_id']
            check(isinstance(person,str) and person and r['cover_available'] and r['id'] and r['first_seen_at']==a['first_seen_at'],"enrollment receipt")
        else:
            check(r['action']==a['event']['action'] and len(r['action_detail_ids'])==len(frames),"event receipt")
            events.add(r['event_id'])
            recordings.add(r['recording_id'])
            print("event_id",r['event_id'],"recording_id",r['recording_id'])
        print(n,dest,len(body),"bytes OK")
    check(len(events)==len(recordings)==3,"expected 3 events and 3 recordings")
    print("HTTP test passed" if send else "OFFLINE only: hashes, example shapes, request assembly and sample responses passed")
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--post-test',action='store_true',help='writes synthetic data to empty local test backend 127.0.0.1:18080')
    args=p.parse_args()
    run(args.post_test)
