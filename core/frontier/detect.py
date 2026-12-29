"""Offline region worker. Only public reference images are allowed on its batch path."""
from . import CACHE,ROOT,B
from .weights import check,MODELS
import sys,os,time,io,hashlib,base64,json,zlib
os.environ.update(TRANSFORMERS_OFFLINE='1',HF_HUB_OFFLINE='1',PYTORCH_ENABLE_MPS_FALLBACK='1',TOKENIZERS_PARALLELISM='false')
import torch,numpy as np
from PIL import Image,ImageOps
from transformers import GroundingDinoProcessor, GroundingDinoForObjectDetection, Sam2Processor, Sam2Model
torch.set_num_threads(4)
torch.set_num_interop_threads(1)
WORDS=dict(bowl='碗',plate='盘',vase='瓶',jar='罐',cup='杯',teapot='壶',box='盒',mirror='镜',pendant='挂件',bracelet='手镯',statue='雕像',figure='人物',animal='动物',bird='鸟',fish='鱼',dragon='龙形',flower='花卉',leaf='叶片',tree='树木',mountain='山峰',house='屋舍',boat='舟船',seal='印章',inscription='题字',lid='盖',handle='把手',painting='画幅',ornament='饰件',artifact='器物')
PROMPT='. '.join(WORDS)+'.'
N=128
def sha(data):return hashlib.sha256(data).hexdigest()
POLICY=sha(open(__file__,'rb').read()+(B/'models.json').read_bytes())
def iou(a,b):
    inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    area=lambda b:(b[2]-b[0])*(b[3]-b[1])
    return inter/max(.000001,area(a)+area(b)-inter)
def open_rgb(raw):
    with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as x:
        if x.width*x.height>16000000 or max(x.size)>20000 or min(x.size)<8 or getattr(x,'is_animated',False):raise ValueError('image shape')
        return ImageOps.exif_transpose(x).convert('RGB')
class Detector:
    def __init__(self):
        check()
        self.device='mps' if torch.backends.mps.is_available() else 'cpu'
        a=MODELS/'grounding-dino-tiny';b=MODELS/'sam2.1-hiera-tiny'
        self.gp=GroundingDinoProcessor.from_pretrained(a,local_files_only=True,use_fast=True)
        self.gd,info=GroundingDinoForObjectDetection.from_pretrained(a,local_files_only=True,use_safetensors=True,output_loading_info=True)
        if any(info.get(k) for k in ('missing_keys','mismatched_keys','error_msgs')):raise ValueError('detection weights')
        self.gd.to(self.device).eval()
        self.sp=Sam2Processor.from_pretrained(b,local_files_only=True)
        self.sm,info=Sam2Model.from_pretrained(b,local_files_only=True,use_safetensors=True,output_loading_info=True)
        if any(info.values()):raise ValueError('segmentation weights')
        self.sm.to(self.device).eval()
        self.tokenmap={}
        ids=self.gp.tokenizer(PROMPT,add_special_tokens=True).input_ids
        t=1
        for word in WORDS:
            tokens=self.gp.tokenizer(word,add_special_tokens=False).input_ids
            assert ids[t:t+len(tokens)]==tokens
            for j in range(len(tokens)):self.tokenmap[t+j]=word
            t+=len(tokens)+1
        assert t==len(ids)-1
    @torch.inference_mode()
    def locate(self,im):
        x=self.gp(images=im,text=PROMPT,size={'height':640,'width':640},return_tensors='pt').to(self.device)
        v=self.gd(**x);probs=v.logits[0].sigmoid().cpu().numpy()
        token=np.asarray(list(self.tokenmap))
        vals=probs[:,token];scores=vals.max(1);names=token[vals.argmax(1)]
        coords=v.pred_boxes[0].cpu().numpy()
        if not (np.isfinite(coords).all() and np.isfinite(scores).all()):raise ValueError('invalid model output')
        top=[]
        for j in np.argsort(-scores,kind='stable'):
            if scores[j]<.22 or len(top)>=4:break
            u,v,w,h=coords[j].tolist()
            rect=[max(0,u-w/2),max(0,v-h/2),min(1,u+w/2),min(1,v+h/2)]
            if min(w,h)<.034 or w*h<.006 or any(iou(rect,a['box'])>=.64 for a in top):continue
            key=self.tokenmap[names[j]]
            if sum(r['word']==key for r in top)>=2:continue
            top.append(dict(word=key,label=WORDS[key],score=round(float(scores[j]),5),box=[round(v,5) for v in rect]))
        if not top:top.append(dict(word='center',label='中心提示',score=None,box=[.06,.06,.94,.94]))
        # One image embedding, up to four prompt boxes. Pad prompts, never the number of results.
        boxes=(np.array([r['box'] for r in top])*[im.width,im.height,im.width,im.height]).tolist()
        s=self.sp(images=im,input_boxes=[(boxes+[boxes[0]]*3)[:4]],return_tensors='pt').to(self.device)
        y=self.sm(**s,multimask_output=False)
        quality=y.iou_scores.flatten().cpu().numpy()
        logits=torch.nn.functional.interpolate(y.pred_masks[0],size=(N,N),mode='bilinear',align_corners=False)[:,0].cpu().numpy()
        if not np.isfinite(logits).all() or not np.isfinite(quality).all():raise ValueError('non-finite mask')
        kept=[];used=[];reasons=[]
        colors=np.asarray(im.resize((N,N),Image.Resampling.BILINEAR))
        for r,q,z in zip(top,quality,logits):
            mask=z>0
            coverage=float(mask.mean());stability=float((z>1).sum())/max(1,int((z>-1).sum()))
            x0,y0,x1,y1=np.clip(np.rint(np.array(r['box'])*N).astype(int),0,N)
            aligned=float(mask[y0:y1,x0:x1].sum())/max(1,int(mask.sum()))
            reason=('面积' if not .004<=coverage<=.992 else '质量' if q<.52 or stability<.45 else '框外' if aligned<.58 else
                '重复' if any((m&mask).sum()>.88*(m|mask).sum() for m in used) else '')
            if reason:reasons.append(reason);continue
            yy,xx=np.where(mask);bounds=[int(xx.min()),int(yy.min()),int(xx.max()+1),int(yy.max()+1)]
            pixels=colors[mask]
            raw=np.packbits(mask).tobytes()
            kept.append(dict(r,quality=round(float(q),5),stability=round(stability,5),area=round(coverage,6),
                bounds=bounds,center=[round(float((v.mean()+.5)/N),4) for v in [xx,yy]],
                median=np.median(pixels,axis=0).astype(int).tolist(),
                mask=base64.b64encode(zlib.compress(raw,9)).decode('ascii'),mask_sha=sha(raw)))
            used.append(mask)
        return dict(width=im.width,height=im.height,regions=kept,detected=sum(x['score']!=None for x in top),omitted=reasons)
def run():
    model=Detector()
    if '--pipe' in sys.argv:
        print(json.dumps(dict(policy=POLICY,device=model.device)),flush=True)
        for line in sys.stdin.buffer:
            try:
                if len(line)>8_000_000:raise ValueError('input too large')
                yield_result=model.locate(open_rgb(base64.b64decode(line.strip(),validate=True)))
                print(json.dumps(yield_result),flush=True)
            except Exception as e:print(json.dumps(dict(error=type(e).__name__)),flush=True)
        return
    folder=CACHE/'proposals';folder.mkdir(exist_ok=True,parents=True)
    records=json.loads((ROOT/'data/images/photos.json').read_bytes())
    print('离线',model.device,POLICY,flush=True)
    start=time.monotonic();total=0
    for j,r in enumerate(records):
        if not r.get('sha256'):continue
        i=r['id'];f=folder/(str(i)+'.json')
        if '--probe' in sys.argv and i not in (75573,94599):continue
        if not f.exists() or '--probe' in sys.argv:
            p=ROOT/f'.runtime/advanced/images/{i}{"_alt" if "primary" in r else ""}.jpg'
            data=p.read_bytes()
            if sha(data)!=r['sha256']:raise ValueError('gallery mismatch')
            rec=dict(id=i,sha256=r['sha256'],policy=POLICY,**model.locate(open_rgb(data)))
            if '--probe' in sys.argv:
                print(i,[(z['label'],z['score'],z['quality'],z['area']) for z in rec['regions']],rec['omitted'],flush=True)
                continue
            tmp=f.with_suffix('.tmp');tmp.write_text(json.dumps(rec,ensure_ascii=False));tmp.replace(f)
        else:
            rec=json.loads(f.read_bytes());assert rec['policy']==POLICY and rec['sha256']==r['sha256']
        total+=len(rec['regions'])
        if j<3 or (j+1)%40==0 or j+1==len(records):print('图片',j+1,'区域',total,'用时',round(time.monotonic()-start,1),flush=True)
        if model.device=='mps' and (j+1)%160==0:torch.mps.empty_cache()
if __name__=='__main__':run()
