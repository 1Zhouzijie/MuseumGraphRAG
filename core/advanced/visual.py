"""Image pixels and user files stay on-device. Bind results to real graph objects."""
import re
def visual(pack,visual_index,image=None,caption=None):
    p=pack.p;q=p['original'];ids=p['ids']
    if not visual_index:return pack.fail('本地视觉索引未加载。')
    source=ids[0] if ids and image is None else None
    if source and source not in visual_index.idx:return pack.fail('这件记录没有已收录的 CC0 视图。')
    if caption is None:caption='' if source else p['rewrite']
    caption=caption or ''
    if not caption and not source and not image:return pack.fail('请提供图像或画面描述。')
    # Explicit catalogue constraints can only narrow the pool.
    scope=None
    types={'绘画':'Painting','陶瓷':'Ceramic','版画':'Print','玉器':'Jade','雕塑':'Sculpture','书法':'Calligraphy','银器':'Silver'}
    constraints=[]
    for term,en in types.items():
        if re.search('只(?:看|找|要|限)|限定|筛选|类型为',q) and term in q:
            if scope is None:scope=set(visual_index.idx)
            scope &= {a for a,r in pack.engine.sources.data.items() if r['type']==en}
            constraints.append(term)
    n=p.get('take') or 6
    sims=visual_index.lookup(image,caption,source,scope,n)
    out=[i for i,_ in sims]
    if not out:return pack.fail('符合限制条件的可用图像不足。')
    pack.guard(out+([source] if source else []))
    if source:pack.art(source)
    raw={}
    for i,k,name in pack.query(f'MATCH (a:Artwork)-[r:HAS_TYPE]->(t:ObjectType) WHERE a.id IN {out} RETURN a.id,t.id,t.name_zh'):
        raw[i]=(k,name)
    cards=[]
    for j,(i,score) in enumerate(sims):
        k,kind=raw[i];a=pack.item(i);pack.edge(i,'HAS_TYPE','ObjectType',k,kind,field='type')
        extra=visual_index.files[i]
        cards.append(dict(id=i,title=a['title'],number=a['number'],type=kind,cosine=score,source=a['url'],image_url=extra['url'],alt='primary' in extra))
        pack.fact(f"{j+1}. {pack.label(i)}，{kind}，视觉余弦相似度 {score:.3f}。",
           [pack.source(i,'alternate_images' if 'primary' in extra else 'images.web'),pack.source(i,'type')],
           artwork_id=i,excerpt='馆方公开图像 · CC0 · '+('备用视图' if 'primary' in extra else '主视图')+' · '+a['title'],values=[a['number']])
    pack.focus=out
    pack.meta.update(mode='visual',method='CLIP 图文同空间检索，回到 TuGraph 核对馆藏号及类型。',channels={'graph':len(out),'visual':len(visual_index.idx)},
        visual=cards,topk=len(out),filters=constraints,total=len(visual_index.idx) if scope is None else len(scope),caption=caption,
        query_kind='图像与文本' if image and caption else '用户图片' if image else '相似馆藏' if source else '文本搜图',
        candidates=[pack.candidate(i,['CLIP '+str(s)],cosine=s) for i,s in sims],notes=['仅在本机编码图片，不保存上传的原图。'])
    pack.warnings.append('视觉相似是检索线索，无法据此确认作者或年代。')
    return pack

