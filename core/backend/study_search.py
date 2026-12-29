"""Phase 4 typed query planning and evidence retrieval. Only user text enters this module."""
from collections import defaultdict
from dataclasses import dataclass
import re
from .phase3 import TEXT, CATALOG, RELATIONS, art_groups
from .phase_plan import normalized, UNSUPPORTED, is_security_request, ACCESSION
from .study_index import Pool

SHOW='EXHIBITED_IN'
PERSON,PLACE,THEME,STORY=TEXT
PERIOD,REGION='CATALOG_PERIOD','CATALOG_PLACE'
CREDIT=re.compile('作者栏|创作者字段|署名|作者字段|作者是谁|哪位工匠|谁制作|谁创作|谁绘制|制作人|工匠姓名|创作人')
LABEL={**{r:zh for r,(_,zh) in RELATIONS.items()},SHOW:'正式展览'}
FILTERS={
    PERIOD:r"时期|朝代|断代|时代|哪个朝|哪个王朝|何朝|什么朝|哪一朝|朝名|年代|dynasty|period",
    PERSON:r"人名|姓名|姓氏|人物|谁|哪位|哪些人|哪[个些]名人|画家|诗人|艺术家|名人|君主|皇帝|文人名|提及的人|作者名",
    PLACE:r"地点|地名|地理|哪里|何地|哪[条座个片一处些]?(?:湖|山|河|地区|城市|江|省|地方|国|座城)|河流|所在地|产地|地标|山水名",
    STORY:r"典故|传说|曲名|曲目|故事|书名|经名|经文|经典|篇名|文献|著作|哪[本部篇首支]|诗名|名著|曲子|文本名",
    THEME:r"文化背景|文化语境|文化主题|文化传统|共同文化|思想|宗教|信仰|观念|思潮|文化概念|流派|教派|主题词|隐逸|文化关键词|概念|主题|传统用词",
    SHOW:r"参展|共展|展览|展出|展号|展会|同展"}
CAT=re.compile("culture|文化栏|编目|文化字段|分类字段|文化分类|文化项|文化信息|文化属性|著录",re.I)
NARR=re.compile(r"故事|简介|介绍|文本|解说|趣闻|提及|说明|提到|原文|文字|描述|记载|典故|谈到|讲到|点名|文中")
BACK=re.compile(r"馆藏(?:编)?号|登录号|入藏号|哪些(?:件|幅)?(?:藏品|作品|绘画|画作)|哪[件幅]|找出|反查|哪几件|哪些编号")
LACK=re.compile(r"保险|运费|票价|成交|修复[师费]|出借费|购入价|藏库|温湿度|寄存|海关|保险费|估值|展柜(?:号|编号)|楼层|购买金额")
COMPARE=re.compile(r"共有|共同|同时|交集|两(?:幅|件|者|处|边|个|张)|二者|相同|一同|都(?:写|有|出现|提|参加|涉及|说|点|用)|重合|共展|同一|均|都在")
ORD=re.compile(r"前者|后一件|前一件|前一幅|后一幅|上一个|前一个|后一个|头一件|最后一件|后者|第\s*([123456789一二两三四五六七八九])\s*[件幅个张项款]?")
ALIASES={'道家':'道教','隐居':'隐逸文化','隐士':'隐逸文化','儒学':'儒家','佛家':'佛教','禅学':'禅宗','文人传统':'文人文化'}
# General catalogue vocabulary is used only for lexical expansion, never as an answer.
TERM='松 pine pines|竹 bamboo|梅 plum|菊 chrysanthemum|莲 lotus|荷 lotus|龙 dragon|鸟 bird birds|凤 phoenix|鹤 crane|马 horse|鱼 fish|虎 tiger|鹰 eagle|牛 ox|鹿 deer|兔 rabbit|猴 monkey|花 flower flowers|柳 willow|牡丹 peony|山 mountain mountains|水 water|瀑 waterfall|舟 boat|船 boat|湖 lake|河 river|江 river|海 sea|雪 snow|月 moon|云 cloud|春 spring|秋 autumn|冬 winter|寺 temple|僧 monk|佛 buddhist buddha|仙 immortal|僧侣 monks|琴 qin|书法 calligraphy|瓷 porcelain|青铜 bronze|镜 mirror|玉 jade|丝 silk|金 gold|银 silver|酒 wine|杯 cup|壶 ewer|瓶 vase|碗 bowl|山水 landscape|皇帝 emperor|宫廷 court|文人 literati|隐居 recluse hermit|祭祀 ritual|画家 painter|战争 war|婚礼 wedding|孝 filial|永乐 Yongle|康熙 Kangxi|乾隆 Qianlong|宋代 Song|唐代 Tang|清代 Qing|元代 Yuan|明代 Ming|墓 tomb|故事 story|诗人 poet|园林 garden|园 garden|美人 beauty|长寿 longevity|童子 children|儿童 children|印章 seal|肖像 portrait|手卷 handscroll|商人 merchant|音乐 music|旅行 travel|乐器 instrument|友谊 friendship'
GLOSSARY={line.split()[0]:' '.join(line.split()[1:]) for line in TERM.split('|')}

@dataclass
class Request:
    question:str
    history:list
    ids:list
    rels:list
    reverse:bool
    common:bool
    groups:list
    blocked:str=''
    context:bool=False
    field:str=''
    keep:tuple=()

def unique(seq):
    return list(dict.fromkeys(seq))

def ranked(values):
    return sorted(values,key=lambda i:(-values[i],i))

def resolve(q,catalog):
    hits, groups=art_groups(q,catalog)
    exact=[catalog.items[catalog.accessions[m[0].lower()]]['id'] for m in ACCESSION.finditer(q) if m[0].lower() in catalog.accessions]
    ids=unique(catalog.items[g[0]]['id'] for _,g in groups if len(g)==1)
    ambiguous=any(len(g)>1 for _,g in groups)
    unknown=any(not keys and ACCESSION.fullmatch(w) for w,keys in hits)
    if exact and len(exact)>=len(groups):ids=unique(exact)
    return ids, ambiguous and not exact, unknown

def classify(q):
    query=re.sub(r'《[^》]+》','',q)
    out=[k for k,v in FILTERS.items() if re.search(v,query,re.I)]
    if CAT.search(query) and any(w in query for w in ['地域','地区','产地','地名','地点','区域','地理','著录地']):
        out=[REGION if k==PLACE else k for k in out]+[REGION]
    if not out and CAT.search(query):out=list(CATALOG)
    if not out and NARR.search(query):out=list(TEXT)
    return unique(out)

def order_index(token):
    if token[1]:
        v=token[1].replace('两','二')
        return int(v)-1 if v.isdigit() else '一二三四五六七八九'.index(v)
    return -1 if '后' in token[0] else 0

def key_groups(store,q):
    clean=q
    for a,b in ALIASES.items():clean=clean.replace(a,b)
    keys=store.find(clean)
    # If a romanized name has multiple local nodes, keep them as alternatives.
    groups=defaultdict(set)
    for k in keys:
        kind,name,zh=store.names[k]
        if k.startswith('period:'):continue
        groups[kind,name.casefold()].add(k)
    return list(groups.values())

def prepare(q,history,catalog,store,previous=()):
    q=normalized(q)
    ids,ambiguous,bad=resolve(q,catalog)
    has_id=bool(ids)
    context=False
    old=[]
    for turn in history:
        got,amb,unknown=resolve(normalized(turn),catalog)
        if got:old=got if len(got)>1 else unique(old+got)[-2:]
        elif amb or unknown:old=[]
    old=list(previous or old)
    rev=bool(not ids and BACK.search(q) and not (old and re.search("后者|前者|它|上述|第一件|第二件",q)))
    if rev and not ACCESSION.search(q):ambiguous=False
    if not ids and old and not rev and not (ambiguous or bad):
        markers=list(ORD.finditer(q))
        if markers:
            slots=[order_index(t) for t in markers]
            if any(n>=len(old) or (n==-1 and len(old)<2) for n in slots):bad=True
            else:ids=unique(old[n] for n in slots)
        elif len(old)==1 or COMPARE.search(q) or re.search("分别|各自|两件",q):ids=old
        else:ambiguous=True
        context=True
    if len(ids)==1 and old and has_id and re.search('加入|加上|对比它|与它|和它|上件|刚才|上一件',q):
        ids=unique([old[-1]]+ids);context=True
    groups=key_groups(store,q) if rev else []
    rels=classify(q)
    if CREDIT.search(q) and not rev:rels=['CREDITS_CREATOR']
    if rev:
        rels=list(TEXT)
    if re.search('仅(?:看|查|限)?趣闻|只查趣闻|did_you_know',q,re.I):field='did_you_know'
    elif re.search('仅限简介|只查简介|description',q,re.I):field='description'
    else:field=''
    common=len(ids)>=2 and (bool(re.search('共同|交集|共展|共有',q)) or not re.search('分别|各自|各是|各属|各为|分别属于',q))
    reason=''
    if bad or is_security_request(q):reason='无法确认作品编号或不属于可用查询。'
    elif ambiguous:reason='请补充馆藏号或说明所指的作品，避免混淆同名记录。'
    elif UNSUPPORTED.search(q) or LACK.search(q):reason='本批馆藏资料没有可核验的实时信息、交易金额或相关业务记录。'
    return Request(q,list(history),ids,rels,rev,common,groups,reason,context,field,tuple(old))

def fusion(ordered,graph,sparse,dense):
    ranks=[{i:p+1 for p,i in enumerate(a)} for a in (graph,sparse,dense)]
    def row(i):
        r=[m.get(i) for m in ranks]
        score=sum(w/(60+p) for w,p in zip((2.,1.,1.),r) if p is not None)
        return dict(id=i,graph_rank=r[0],bm25_rank=r[1],vector_rank=r[2],rrf=round(score,9))
    return sorted([row(i) for i in unique(ordered)],key=lambda a:(-a['rrf'],a['id']))

def abbreviate(text,limit=440):
    if len(text)<=limit:return text
    return text[:limit-1]+'…'

def raw_card(pool,i):
    d=pool.data[i];src=pool.index.docs[i]
    return ' | '.join(s for s in ('culture '+d['culture'] if d['culture'] else '',
        '展览ID '+' '.join(d['shows']) if d['shows'] else '',d['credits'],
        'description '+abbreviate(src['description']) if src['description'] else '',
        'did_you_know '+abbreviate(src['extra'],180) if src['extra'] else '') if s)

def show_rows(query,ids):
    if not ids:return {}
    rows=query(f'MATCH (a:Artwork)-[r:EXHIBITED_IN]->(e:Exhibition) WHERE a.id IN {sorted(set(ids))} RETURN a.id,e.id,e.title,r.source_path')
    shows=defaultdict(dict)
    for i,k,name,path in rows:shows[i][str(k)]=dict(id=k,title=name,field=path)
    return shows

class StudySearch:
    def __init__(self,engine):
        self.engine=engine
        self.pool=Pool(engine.index)
        self.cat=engine.catalog
        self.store=engine.passages

    def request(self,q,history=(),previous=()):
        return prepare(q,history,self.cat,self.store,previous)

    def search(self,mode,q,history,query,previous=(),limit=3):
        if mode not in 'ABCD' or len(mode)!=1:raise ValueError('未知组别')
        if mode=='A':return dict(cards=[],ranking=[])
        combined=' '.join([*history,q])
        dense=ranked(self.pool.dense(combined))[:60] if mode in ('B','D') else []
        def card(i,text,reason):
            d=self.pool.data[i]
            return dict(id=i,title=d['title'],num=d['number'],url=d['url'],text=text,reason=reason)
        if mode=='B':
            return dict(cards=[card(i,raw_card(self.pool,i),'E5 余弦排名 '+str(n+1)) for n,i in enumerate(dense[:limit])],ranking=[])
        req=self.request(q,history,previous)
        out=dict(req=req,cards=[],ranking=[],rows={},shows={},sparse=[],dense=dense,graph=[],total=0,terms='')
        if req.blocked:return out
        ids=list(req.ids)
        words=[self.pool.data[i]['number']+' '+self.pool.data[i]['title'] for i in ids]
        keys=set()
        pools=[]
        for group in req.groups:
            keys.update(group)
            pools.append(set.union(*(self.store.by_key[k] for k in group)))
            for k in sorted(group):words.append(self.store.names[k][1])
        if req.reverse:
            ids=sorted(set.intersection(*pools)) if pools else []
            if pools and not ids:
                req.blocked='给出的多个条件没有共同的可用记录。'
                return out
        expanded=[]
        if mode=='D':
            expanded=[v.lower().split() for k,v in GLOSSARY.items() if k in q]
            words.extend(v for k,v in GLOSSARY.items() if k in q)
            out['terms']=' '.join([q,*unique(words)])
            sparse=ranked(self.pool.bm.scores(out['terms']))[:60]
            out['sparse']=sparse
        else:sparse=[]
        linked=bool(ids)
        if not ids and req.reverse and mode=='D':
            ids=unique(sparse[:15]+dense[:15])
        if not ids:return out
        if any(type(i)!=int or i not in self.pool.data for i in ids):raise ValueError('无法定位作品')
        results={}
        for start in range(0,len(ids),100):
            subset=sorted(ids[start:start+100])
            for i,num,title in query(f"MATCH (a:Artwork) WHERE a.id IN {subset} RETURN a.id,'CMA ' + a.accession_number,a.title"):
                if i not in subset or 'CMA '+self.pool.data[i]['number']!=num:raise ValueError('作品编号与来源不一致')
                results[i]=title
        if set(results)!=set(ids):raise ValueError('图谱缺少候选作品')
        if req.rels==['CREDITS_CREATOR']:
            credit=defaultdict(list)
            for i,role,name,qual in query(f'MATCH (a:Artwork)-[r:CREDITS_CREATOR]->(n:Creator) WHERE a.id IN {sorted(ids)} RETURN a.id,r.role,n.name,r.qualifier'):
                credit[i].append(' '.join(str(w) for w in [role,qual,name] if w))
            out['cards']=[card(i,'馆方署名 '+'、'.join(credit[i]),'署名关系核对') for i in ids[:limit] if credit[i]]
            return out
        rels=[r for r in req.rels if r!=SHOW]
        if not rels and SHOW not in req.rels:rels=list(TEXT+CATALOG)
        rows=self.store.live(query,rels,ids,keys,req.field)
        if req.common:
            rows={k:vs for k,vs in rows.items() if set(ids)<=set(vs) or
                  (k[0] in CATALOG and re.search('分别|各自|各是|各属|各为',q))}
        if req.reverse and keys:
            ids=[i for i in ids if all(any(i in vs and key in group for (_,key),vs in rows.items()) for group in req.groups)]
        shows=show_rows(query,ids) if SHOW in req.rels else {}
        if shows and req.common:
            joint=set.intersection(*(set(shows.get(i,{})) for i in ids))
            shows={i:{k:v for k,v in shows.get(i,{}).items() if k in joint} for i in ids}
        by=defaultdict(list)
        for k,data in rows.items():
            for i,values in data.items():
                if i in ids:by[i].extend(values)
        if req.reverse and linked:
            graph=sorted(ids,key=lambda i:(-len(by[i]),self.pool.data[i]['number']))
        elif not linked:
            graph=sorted([i for i in ids if by[i]],key=lambda i:(-len({r['rel'] for r in by[i]}),i))
        else:graph=ids
        # Only graph-proven objects may enter a named lookup. For an unanchored
        # description, query the graph around the lexical and semantic seed union.
        rank=fusion(ids,graph,sparse,dense)
        if mode=='D' and req.reverse and expanded:
            for item in rank:
                i=item['id']
                tokens=set(re.findall(r'[a-z]+',self.pool.index.docs[i]['body'].lower()))
                covered=sum(bool(tokens.intersection(group)) for group in expanded)
                item.update(coverage=covered,score=round(item['rrf']+0.10*covered/len(expanded),7))
            rank.sort(key=lambda x:(-x['score'],x['id']))
        if mode=='C':rank.sort(key=lambda x:graph.index(x['id']))
        out.update(graph=graph,total=len(ids),ranking=rank[:limit],rows=by,shows=shows,linked=linked)
        for item in rank[:limit]:
            i=item['id']
            data=sorted(by[i],key=lambda row:(row['rel'],row['start']))
            parts=[]
            if shows.get(i):parts.append('展览ID '+' '.join(sorted(shows[i])))
            for r in unique(x['rel'] for x in data):
                terms=[x['surface'] for x in data if x['rel']==r]
                parts.append(LABEL[r]+' '+'、'.join(terms))
            for line in unique(r['field']+' '+r['quote'] for r in data):parts.append(abbreviate(line,245))
            if not linked:
                d=self.pool.index.docs[i]
                parts.insert(0,abbreviate(d['body'],520))
            if not parts:continue
            reason=' · '.join(v+str(item[k+'_rank']) for k,v in [('graph','图 '),('bm25','BM25 '),('vector','E5 ')] if item.get(k+'_rank'))
            if mode=='D':reason+=' · RRF %.5f'%item['rrf']
            if 'coverage' in item:reason+=f" · 线索 {item['coverage']}/{len(expanded)}"
            out['cards'].append(card(i,abbreviate(' | '.join(parts),820),reason))
        if req.common and len(out['cards'])!=len(req.ids):out['cards']=[]
        return out
