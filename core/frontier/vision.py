"""Live regional search: apply hard graph filters before every ranking, and validate image witnesses."""
from .research import Desk
from .matching import Retrieval
from .regions import RegionDB,LOCK,read
from .roi import masks,RegionFailure
from .sampling import patch
from .comparator import Calls,photo_id
from studio.vision import SIMILAR,VisionError
from advanced.images import image_path
from advanced.engine import elapsed
from advanced.planning import unique
from contextvars import ContextVar
from collections import Counter
import re,time

_REQUEST=ContextVar('museum_view_request',default=None)
SELECT=re.compile(r'【局部\s*([1-4])】')
TAG=re.compile(r'【目标\s*([一-鿿]{1,6})】')
class InvalidRegion(ValueError):pass

def bounds(z):
    # Apply a small margin around the actual segmentation extent, including small pieces.
    u,v,x,y=[a/128 for a in z['bounds']]
    pad=lambda a,b:max(.034,.12*(b-a))
    return [max(0,u-pad(u,x)),max(0,v-pad(v,y)),min(1,x+pad(u,x)),min(1,y+pad(v,y))]

def public_region(r):
    return dict(id=r['id'],view=r['view'],width=r['width'],height=r['height'],sha256=r['sha256'],
                detected=r['detected'],omitted=r['omitted'],
                regions=[dict({k:v for k,v in z.items() if k!='mask'},crop=bounds(z),number=j+1) for j,z in enumerate(r['regions'])])

def filter_tag(db,rows,tag,log):
    # This never inserts user text into Cypher. Keep exact matches on the controlled vocabulary.
    q='MATCH (w:WorkRef)-[v:HAS_VIEW]->(p:ViewAsset)-[r:HAS_REGION]->(b:VisualRegion)-[t:DETECTS]->(d:RegionTag) RETURN w.artid,b.uid,d.title'
    found=db.query(q)
    expected=[[i,z['uid'],z['label']] for i,r in rows.items() for z in r['regions'] if z['score'] is not None]
    if sorted(found)!=sorted(expected):raise ValueError('标签来源不完整')
    log.append(dict(graph=db.graph,script=q,rows=len(found)))
    group={i for i,_,name in found if name==tag}
    if not group:raise InvalidRegion('没有这个检测词对应的图像。请从区域档案选择目标。')
    return group

class MatcherProxy:
    def __init__(self,base,ranker,db):
        self.base=base;self.ranker=ranker;self.db=db
    def __getattr__(self,k):return getattr(self.base,k)
    def signals(self,photo=None,source=None,caption='',obs=None):
        state=_REQUEST.get()
        if state is None or (photo is None and source is None):
            if state is not None and (state['part'] or state['tag']):raise InvalidRegion('局部检索需要明确的图片或馆藏号。')
            return self.base.signals(photo,source,caption,obs)
        raw=photo
        local=None;box=None;entry=None
        if source is not None:
            raw=image_path(source).read_bytes()
            if photo_id(raw)!=self.ranker.rows[source]['sha256']:raise ValueError('图像来源不一致')
            local=self.ranker.rows[source]
            if state['part']:
                if len(local['regions'])<state['part']:raise InvalidRegion('该图像没有选定的区域，请重新选择。')
                entry=local['regions'][state['part']-1];box=bounds(entry)
                raw=patch(raw,box);local=None
                obs=state['uses'].observation(raw)
                photo=raw
        if local is None:local=state['uses'].regions(raw)
        sig=self.base.signals(photo,source if photo is None else None,caption,obs)
        state.update(source=source,raw=raw,box=box,location=local,focus=entry and entry['uid'],signals=sig)
        return sig
    def ranked(self,values,exclude=(),allowed=None,n=6):
        state=_REQUEST.get()
        if not state or 'raw' not in state:return self.base.ranked(values,exclude,allowed,n)
        scope=(set(allowed) if allowed is not None else set(self.ranker.ids))-set(exclude)
        if state['tag']:
            scope&=filter_tag(self.db,self.ranker.rows,state['tag'],state['queries'])
        if not scope:
            if state['tag']:raise InvalidRegion('目标标签和其他条件没有交集，未放宽筛选。')
            return []
        out=self.ranker.score(state['raw'],state['location'],state['signals'],scope,state['uses'])
        state['signals']['score']=out['raw']['review'];state['result']=out
        chosen=[self.ranker.ids[j] for j in out['orders']['review'][:n]]
        if not set(chosen)<=scope:raise ValueError('候选范围异常')
        return chosen

def project(graph,rows,indices):
    ns={z['id']:z for z in graph['nodes']};es=graph['edges']
    def put(label,uid,title,**attrs):
        key=label+':'+uid
        ns.setdefault(key,dict(id=key,label=label,name=title,**attrs))
        return key
    def edge(a,b,k,field):es.append(dict(source=a,target=b,label=k,field=field))
    for i,seq in indices.items():
        row=rows[i];view='ViewAsset:'+row['view']
        if view not in ns:raise ValueError('未能对齐馆方公开图像')
        for j in seq:
            z=row['regions'][j]
            key=put('VisualRegion',z['uid'],'局部 '+str(j+1)+' · '+z['label'],work=i,seq=j+1,
                    area=z['area'],score=z['score'],mask=z['mask_sha'],origin='SAM 2.1')
            edge(view,key,'HAS_REGION','同一图片 · '+row['sha256'][:12])
            if z['score'] is not None:
                tag=put('RegionTag',z['word'],z['label'],origin='Grounding DINO')
                edge(key,tag,'DETECTS','检测置信分 '+str(z['score']))
            for t in z['agreement']:
                cue=put('VisualCue',t['uid'],t['title'],kind='整图视觉线索')
                edge(key,cue,'AGREES_WITH','同一照片的外观标签一致')
    graph['nodes']=list(ns.values())
    if not all(e['source'] in ns and e['target'] in ns for e in es):raise ValueError('不完整的区域图')
    assert len({(e['source'],e['label'],e['target']) for e in es})==len(es)

class RegionalDesk(Desk):
    def __init__(self,gw=None):
        super().__init__(gw,inspector=bool(gw and gw.enabled))
        self.ranker=Retrieval(self.matcher);self.regional=RegionDB()
        self.matcher=MatcherProxy(self.matcher,self.ranker,self.regional)
        self.info.update(phase=14,region_graph=self.regional.graph,regions=read(LOCK)['stats']['masks'])
    def region(self,i):
        row=self.ranker.rows[i];log=[]
        self.regional.lookup([i],self.ranker.rows,log)
        rec=self.records[i];obs=self.matcher.rows[i]
        return dict(public_region(row),title=self.search.pool.data[i]['title'],original_title=rec['title'],number=rec['accession_number'],url=rec['url'],
                    observed={k:obs[k] for k in ('color','shape','motif','kind','detail')},queries=log)
    def image_turn(self,q,ctx,photo):
        start=time.monotonic();part=SELECT.findall(q);tag=TAG.findall(q)
        if ('【局部' in q or '【目标' in q) and (
            len(part)+len(tag)!=q.count('【局部')+q.count('【目标') or len(part)>1 or len(tag)>1 or
            not (photo is not None or SIMILAR.search(q)) or (part and photo is not None)):
            raise InvalidRegion('请选择一处有效区域，并通过以图搜图提交。')
        prompt=TAG.sub('',SELECT.sub('',q)).strip()
        state=dict(part=int(part[0]) if part else 0,tag=tag[0] if tag else '',uses=Calls(),queries=[])
        token=_REQUEST.set(state)
        try:
            turn=super().image_turn(prompt,ctx,photo)
            if not turn or turn['status']!='answered':return turn
            turn['question']=q
            obs=turn['visual_lab'];results=turn['retrieval']['candidates']
            keys=unique([o['id'] for o in obs['observations']]+[r['id'] for r in results])
            rows=self.ranker.rows;log=turn['cypher']
            log.extend(state['queries']);looked=self.regional.lookup(keys,rows,log)
            data=dict(verified=keys,queries=[len(v) for v in looked],graph=self.regional.graph,version=14,
                      count=sum(len(rows[i]['regions']) for i in keys),focus=state.get('focus'),tag=state['tag'],
                      anchor=state.get('source'),box=state.get('box'),part=state['part'])
            output=state.get('result')
            if (part or tag) and not output:raise InvalidRegion('需指定一张可读图像及一个检索起点。')
            indices={}
            if output:
                chosen=[r['id'] for r in results]
                info={str(i):output['details'][i] for i in chosen}
                loc=state['location']
                data.update(candidates=output['total'],shortlist=output['shortlist'],pools=output['top'],
                    decision=output['decision'],details=info,query=dict(keys=output['query_keys'],
                    patches=output['local_patches'],detected=loc['detected'],masks=len(loc['regions']),
                    labels=[z['label'] for z in loc['regions'] if z['score'] is not None]))
                obs['total']=output['total']
                if state['source']:
                    i=state['source'];pos=state['part']-1 if state['part'] else 0
                    if rows[i]['regions']:indices[i]=[pos]
                if chosen:
                    i=chosen[0];pos=info[str(i)]['match_region']
                    if pos is not None:indices[i]=[pos]
                turn['retrieval'].update(method='图条件先筛选，再按多尺度、前景和局部对应匹配，前三名在本机匿名比图。',total=output['total'])
            elif keys:
                for i in keys[:2]:indices[i]=list(range(min(4 if len(keys)==1 else 1,len(rows[i]['regions']))))
            project(turn['graph'],rows,indices)
            data['shown']={str(i):[rows[i]['regions'][j]['uid'] for j in v] for i,v in indices.items()}
            turn['region_lab']=data
            turn['elapsed_ms']=elapsed(start)
            return turn
        finally:_REQUEST.reset(token)
