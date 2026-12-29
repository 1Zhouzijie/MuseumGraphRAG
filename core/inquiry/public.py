"""Public view models. Never serialize an internal turn or an internal history entry to a browser."""
import re
from urllib.parse import urlsplit
from scripts.clean_text import clean
from advanced.planning import norm
LINKS={'EXHIBITED_IN':'参展','CREDITS_CREATOR':'署名','PART_OF':'所属整套','HAS_TYPE':'类别','USES_TECHNIQUE':'技法',
 'HAS_TITLE':'题名','HAS_ALIAS':'别名','IN_COLLECTION':'收藏','MENTIONS_PERSON':'提及人物','MENTIONS_PLACE':'提及地点',
 'MENTIONS_STORY':'提及典故','MENTIONS_CONCEPT':'相关概念','CREDITED_TO':'署名','AT_VENUE':'地点','HAS_PERIOD':'时期',
 'CATALOG_PERIOD':'时期','CATALOG_PLACE':'地域','CATALOG_THEME':'主题','HAS_COLLECTION':'收藏'}
KINDS={'Artwork':'藏品','Creator':'创作者','Exhibition':'展览','Technique':'技法','ObjectType':'类别','Collection':'收藏',
       'TextPerson':'人物','TextPlace':'地点','TextStory':'典故','TextConcept':'主题','VenueName':'场馆','TitleAlias':'题名'}
REF=re.compile(r'\[S(\d+)\]')
INTERNAL=re.compile(r'(?i)TuGraph|cma_(?:catalogue|identity|regions|visual|curated)|api[_ ]?key|DeepSeek|Qwen3?|Cypher|GraphRAG|BM25|OpenCC|DINOv2|Rerank|PPR\b|Top-?\d|NLI\b|\.sqlite3|EXHIBITED_IN|PART_OF|CREDITS_CREATOR|HAS_TYPE|USES_TECHNIQUE|[a-z]+\.each\b|模型(?:调用|概括|计划|暂|预算)|检索上限|后台|提示词|接口调用|本机模式|[A-Za-z]+:[0-9]{4,}|费用上限|会话存储')
def language(s):
    s=clean(s)
    s=s.replace('TuGraph 结果与馆方原始记录不一致，已停止给出相关结论，请复核来源。','查到的资料与馆方原始记录不一致，暂时无法确认。')
    s=s.replace('本数据集中','现有馆藏记录中').replace('模型输出','回答')
    s=s.replace('本轮安全上限','可核对的范围').replace('当前数据快照','现有馆藏资料').replace('当前快照','现有资料').replace('编目字段','编目记录')
    s=s.replace('创作者字段','创作者一栏').replace('缺证，未作推断','缺少资料，暂时无法确认').replace('缺证','缺少资料')
    s=s.replace('馆方原始快照','馆方原始记录').replace('证据不足，拒绝断言','现有资料不足，暂时无法确认')
    s=re.sub(r'([为是])(?=[a-zA-Z0-9])',r'\1 ',s)
    s=re.sub(r' 年 至 (?!公元前)',' 年至 ',s)
    return '' if INTERNAL.search(s) else s
def link(url):
    try:
        p=urlsplit(url)
        return url if p.scheme=='https' and p.netloc in ('www.clevelandart.org','clevelandart.org') and p.path.startswith('/art/') else ''
    except (ValueError,TypeError):return ''
def title(r):
    s=clean(r.get('title_in_original_language'))
    return norm(s) if re.search('[一-鿿]',s) else clean(r.get('title')) or r['accession_number']
def reference(i,e):
    if i not in e.records:return
    r=e.records[i];url=link(r.get('url'))
    if not url:return
    return dict(name=title(r),number=r['accession_number'],url=url,
                image='/api/art/'+str(i)+'.jpg' if i in e.vision.files else '')

def diagram(t,e):
    """Replace database labels and primary keys with catalogue terms and local array positions."""
    graph=t.get('graph',{});items={};links=[]
    for n in graph.get('nodes',[]):
        k=n['label']
        if k not in KINDS:continue
        kind=KINDS[k];name=clean(n.get('name'));code='';url=''
        if k=='Artwork':
            try:r=e.records[int(n['id'].split(':')[-1])]
            except (ValueError,KeyError):continue
            kind={'cover':'整套','part':'部件','component':'部件'}.get(r['record_type'],'藏品')
            code=r['accession_number'];name=title(r);url=link(r.get('url'))
        if k=='Exhibition' and n['id'].split(':')[-1].isdigit():code='展号 '+n['id'].split(':')[-1]
        if name and not INTERNAL.search(name):items[n['id']]=dict(name=name,kind=kind,code=code,url=url)
    seen=set();order={}
    for edge in graph.get('edges',[]):
        a,b,rel=edge['source'],edge['target'],edge['label']
        if a not in items or b not in items or rel not in LINKS or (a,b,rel) in seen:continue
        seen.add((a,b,rel))
        for x in (a,b):order.setdefault(x,len(order))
        links.append([order[a],order[b],LINKS[rel]])
    return dict(points=[items[k] for k in order],links=links) if links else None

def present(t,e):
    refs=[];by={};ev={};src=t.get('facts',[])
    for j,f in enumerate(src,1):
        ids=[]
        for s in f.get('sources',[]):
            i=s.get('id');card=reference(i,e)
            if not card or not link(s.get('url')) or link(s['url'])!=card['url']:continue
            if i not in by:by[i]=len(refs)+1;refs.append(card)
            ids.append(by[i])
        ev[j]=list(dict.fromkeys(ids))
    def indices(keys):return list(dict.fromkeys(i for x in keys for i in ev.get(x,())))
    blocks=[]
    def add(s,keys=(),lead=False):
        text=language(REF.sub('',s))
        if text and all(text!=p['text'] for p in blocks):
            blocks.append(dict(text=text,cites=indices(keys),lead=lead))
    # Prefer individually cited catalogue statements for compact answers. Avoid two paraphrases of the same fact.
    if t.get('research') and src:
        lines=t['answer'].splitlines()
        ismodel=t.get('model',{}).get('generator')=='model'
        if ismodel and len(src)>=3:
            brief=lines[0];keys=[int(k) for k in REF.findall(brief)]
            if 0<len(brief)<150 and not any(language(REF.sub('',brief)) in f['text'] for f in src):
                add(brief,keys,True)
        for j,f in enumerate(src,1):
            add(f['text'],[j])
        if t.get('collaboration'):
            c=t['collaboration']
            for row in c['ledger']:
                if not row['missing']:continue
                names='、'.join(c['numbers'].get(str(j),'') for j in row['missing'])
                add(names+' 的部分要求缺少可核实的记录。')
    else:
        for line in t.get('answer','').splitlines():add(line,[int(k) for k in REF.findall(line)])
    if not blocks:add('现有馆藏资料暂时无法确认。请补充作品名称或馆藏号。')
    # Only issue reference numbers for sources used in visible paragraphs.
    used=list(dict.fromkeys(k for block in blocks for k in block['cites']))
    entries=[refs[j-1] for j in used];order={j:k for k,j in enumerate(used,1)}
    for row in blocks:row['cites']=[order[j] for j in row['cites']]
    if (not entries and not src and t.get('research',{}).get('reason') in ('no_joint','unrecorded','no_route','no_parts','no_data','no_parent','not_spatiotemporal','incomplete','no_sibling') and t.get('cypher')):
        entries=[c for i in t.get('ids',[]) for c in [reference(i,e)] if c]
    choices=[]
    if t.get('visual_lab') or t.get('status')=='clarify' or t.get('intent') in ('find','related'):
        for r in (t.get('retrieval') or {}).get('candidates',[])[:8]:
            item=reference(r.get('id'),e)
            if item and item not in choices:choices.append(item)
    return dict(question=t['question'],passages=blocks,sources=entries,diagram=diagram(t,e) if src else None,
          choices=choices,session_id=t['session_id'],turn=t['turn_id'])
