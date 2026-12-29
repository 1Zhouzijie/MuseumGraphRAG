"""Asymmetric detail-to-gallery retrieval and local geometric consistency."""
from . import B
from .bank import Bank, normed, rgb, np
from .roi import Keys,mask_grid,align,keypoints,bitmap
from .regions import check
from .comparator import rerank,Calls,hi_bank,photo_id
from studio.vision import Matcher,VisionError
BASE='reference'
ARMS=[BASE,'scale','high','regions','geometry','review']
K=48
GAIN=.044
GRID=(np.stack(np.meshgrid(np.arange(16),np.arange(16)),axis=-1).reshape(256,2)+.5).astype('f')/16
def weights(r):
    # A geometric center prompt alone does not count as a recognized subject.
    obs=[z for z in r['regions'] if z['area']>=.018 and z['score'] is not None]
    if not obs:return np.ones(256,'f')
    core=[z for z in obs if z['word']!='painting' and .035<=z['area']<=.85]
    w=np.maximum.reduce([mask_grid(z) for z in (core or obs)])
    return w if (w>=.25).sum()>=12 else np.ones(256,'f')
def descriptors(row,vec):
    w=weights(row)
    choices=[w]+[mask_grid(z) for z in row['regions'] if z['area']>=.012 and z['score'] is not None]
    w0=np.zeros((5,256),'f')
    w0[:len(choices)]=choices
    with np.errstate(all='ignore'):
        return w,normed(w0@vec.astype('f'))
def view_repr(q,mat):
    with np.errstate(all='ignore'):sim=np.einsum('ij,nkj->nik',q,mat,optimize=True)
    if not np.isfinite(sim).all():raise ValueError('跨尺度相似度异常')
    return sim
def matrix_similarity(query,gallery):
    sim=view_repr(query,gallery)
    whole=sim[:,0,:].max(1)
    reverse=sim[:,:,0].max(1)
    # The query may see only a fraction of a candidate. Avoid forcing every candidate tile into the query.
    pieces=sim[:,1:,:].max(2).mean(1)
    return .52*whole+.13*reverse+.35*pieces
def mutual(x,y,w,v):
    # Late interaction among normalized local tokens. Give the query the larger coverage weight.
    a=w>=.25;b=v>=.25
    u=normed(x[a].astype('f'));z=normed(y[b].astype('f'))
    with np.errstate(all="ignore"):m=u@z.T
    if not np.isfinite(m).all():raise ValueError("区域交互出现非法数值")
    best=m.argmax(1);rev=m.argmax(0)
    left=m[np.arange(len(u)),best];right=m[rev,np.arange(len(z))]
    idx=np.where(rev[best]==np.arange(len(u)))[0]
    strength=.72*left.mean()+.28*right.mean()
    # Strong reciprocal matches, with spatial diversity, are also used as visual witnesses.
    hits=idx[np.argsort(-left[idx],kind='stable')]
    p=GRID[a];q=GRID[b]
    chosen=[]
    for i in hits:
        if len(chosen)>=7 or left[i]<.36:break
        if not any((p[i,0]-p[j,0])**2+(p[i,1]-p[j,1])**2<.022 for j in chosen):chosen.append(i)
    pairs=[[float(p[i,0]),float(p[i,1]),float(q[best[i],0]),float(q[best[i],1])] for i in chosen]
    return float(strength),len(idx),pairs
def refine(old,order,values):
    # Write a strict ordering for all entries while preserving score values for display separately.
    fresh=old.astype("f8").copy()
    ix=np.asarray(order,dtype=int)
    if len(ix):
        lo=float(old[ix[-1]])
        vs=np.asarray(values,dtype=float)
        fresh[ix]=lo+(vs-vs.min())+.000001
    return fresh
def visible_mask(r,points):
    masks=[(j,bitmap(z)) for j,z in enumerate(r['regions'])]
    if not masks:return None
    def quality(m):
        j,b=m
        z=r['regions'][j]
        density=sum(bool(b[min(127,int(v*128)),min(127,int(u*128))]) for u,v in points)/max(len(points),1)
        return (.70*density+.20*z['area']+.1*z['quality'],z['area'])
    return max(masks,key=quality)[0]
def short_scores(sig,order,ids,n=5):
    return [{'id':ids[j],'score':round(float(sig[j]),6)} for j in order[:n]]
class Retrieval:
    def __init__(self,matcher=None):
        self.base=matcher or Matcher();self.bank=Bank();self.keys=Keys()
        self.ids=self.bank.ids;self.rows=check();self.idx=self.base.clip.idx
        assert list(self.rows)==self.ids==self.base.clip.ids.tolist()
        self.high=hi_bank(self.ids)
        masks=[];features=[]
        for j,i in enumerate(self.ids):
            w,m=descriptors(self.rows[i],self.bank.patches[j])
            masks.append(w);features.append(m)
        self.w=np.stack(masks);self.locations=np.stack(features)
    def score(self,raw,regions,signals,scope,uses,compare=True):
        im=rgb(raw)
        with np.errstate(all="ignore"):tiles,patches=self.bank.query(im)
        w,features=descriptors(regions,patches)
        keys=keypoints(im);res={}
        valid=np.array([i in scope for i in self.ids])
        def ranking(values):
            if not np.isfinite(values).all():raise ValueError('特征不完整')
            r=np.argsort(-values,kind='stable')
            return r[valid[r]].tolist()
        root=signals['score'].astype('f8')
        orders={BASE:ranking(root)}
        if not orders[BASE]:raise ValueError('无候选')
        levels=matrix_similarity(tiles,self.bank.tiles)
        # Keep the older global features as the largest contributor. One shared policy for all views.
        scale=.75*root+.25*levels
        orders['scale']=ranking(scale)
        if regions.get('view') and regions.get('id') in self.idx and photo_id(raw)==regions['sha256']:
            fine=self.high[self.idx[regions['id']]]
        else:fine=uses.fine(raw,regions)
        global_hd=np.einsum('ij,j->i',self.high[:,0],fine[0],optimize=False)
        high=.66*scale+.34*global_hd
        orders['high']=ranking(high)
        hd=view_repr(fine[1:2],self.high[:,1:])[:,0]
        centroid=view_repr(features[:1],self.locations)[:,0]
        spatial=.65*hd[:,0]+.35*hd.max(1)
        foreground=.65*spatial+.35*(.65*centroid[:,0]+.35*centroid.max(1))
        pre=.90*high+.10*foreground
        subset=ranking(pre)[:K]
        region=pre.copy();geo=pre.copy();details={}
        for j in subset:
            i=self.ids[j]
            token,rec,points=mutual(patches,self.bank.patches[j],w,self.w[j])
            rf=.80*high[j]+.10*foreground[j]+.10*token
            put,inliers,geo_points=align(keys,self.keys.index[i])
            boost=0 if inliers<4 else min(.26,.018*(inliers-3))*(.5+.5*inliers/max(put,1))
            region[j]=rf;geo[j]=rf+boost
            links=geo_points or points
            pos=visible_mask(self.rows[i],[t[2:] for t in links])
            details[i]=dict(coarse=round(float(root[j]),6),scale=round(float(scale[j]),6),high=round(float(high[j]),6),fine=round(float(spatial[j]),6),foreground=round(float(foreground[j]),6),
                 match=round(token,6),reciprocal=rec,putative=put,inliers=inliers,region=round(float(rf),6),
                 geometric=round(float(geo[j]),6),boost=round(boost,6),pairs=links,source='SIFT' if geo_points else 'DINOv2',
                 match_region=pos)
        orders['regions']=ranking(refine(pre,subset,region[subset]))
        ordered=refine(pre,subset,geo[subset])
        orders['geometry']=ranking(ordered)
        top=orders['geometry'][:3]
        candidate=[self.ids[j] for j in top]
        verdict={};additions={}
        if compare and len(candidate)==3:
            try:additions,verdict=rerank(raw,candidate,self.rows,uses)
            except VisionError:
                if uses.folder:raise
                verdict=dict(decisions=[],reason='本机视觉比较暂不可用，保留特征顺序',selected=None)
        else:verdict=dict(decisions=[],reason='仅进行特征检索' if not compare else '候选不足三件',selected=None)
        final=geo.copy()
        for i,v in additions.items():
            j=self.idx[i]
            if j in top:final[j]+=GAIN*v
        scores=refine(pre,subset,final[subset])
        orders['review']=ranking(scores)
        annotated={BASE:root,'scale':scale,'high':high,'regions':region,'geometry':geo,'review':final}
        for j in top:details[self.ids[j]]['vision_vote']=additions.get(self.ids[j],0.)*GAIN
        table={}
        for key in ARMS:
            o=orders[key]
            table[key]=short_scores(annotated[key],o,self.ids,5)
        return dict(orders=orders,details=details,decision=verdict,ranks=scores,raw=annotated,top=table,shortlist=len(subset),total=int(valid.sum()),
                    query_keys=len(keys[0]),local_patches=int((w>=.25).sum()))
    def query(self,raw,uses=None,scope=None,obs=None,regions=None,compare=True,caption=''):
        service=uses or Calls()
        observation=obs or service.observation(raw)
        location=regions or service.regions(raw)
        # Exact stage-11 baseline with its own inputs and validated CC0 observations.
        signals=Matcher.signals(self.base,photo=raw,obs=observation,caption=caption)
        v=self.score(raw,location,signals,set(self.ids) if scope is None else scope,service,compare)
        return dict(v,observed=observation,location=location)

