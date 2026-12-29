"""Build traceable relations. Reading annotations is deliberately outside this module."""
import csv, json, re, hashlib
from collections import Counter,defaultdict
from .phase3_sample import source,BASE,ROOT,norm,sha
from .phase3_llm import known,token,CACHE,batches,path_for,PROMPT
OUT=BASE/'records'
KINDS={'P':'Person','L':'Place','C':'Concept','S':'Story'}
REL={'Person':'MENTIONS_PERSON','Place':'MENTIONS_PLACE','Concept':'HAS_CONTEXT','Story':'MENTIONS_STORY'}
def write(path,obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def lines(path,rows):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n' for x in rows),encoding='utf-8')
def mapping(pairs):
    return dict(pair.split('=') for pair in pairs.split('|'))
GEO=mapping("Beijing=北京|Peking=北京|Nanjing=南京|Nanking=南京|Shanghai=上海|Suzhou=苏州|Hangzhou=杭州|Guangzhou=广州|Wuhan=武汉|Canton=广州|Xi’an=西安|Xi'an=西安|Jingdezhen=景德镇|Yangzhou=扬州|Chengdu=成都|Luoyang=洛阳|Changsha=长沙|Jiangnan=江南|Mount Ji=箕山|Mount Sumeru=须弥山|Mount Huang=黄山|Mount Hua=华山|Mount Tai=泰山|West Lake=西湖|Lake Tai=太湖|Taihu=太湖|Yellow River=黄河|Yangtze River=长江|Yangzi River=长江|Taiwan=台湾|Tibet=西藏|Jiangxi=江西|Zhejiang=浙江|Jiangsu=江苏|Shanxi=山西|Shaanxi=陕西|Shandong=山东|Hebei=河北|Henan=河南|Hunan=湖南|Hubei=湖北|Anhui=安徽|Guangdong=广东|Guangxi=广西|Fujian=福建|Gansu=甘肃|Sichuan=四川|Yunnan=云南|Liaoning=辽宁|Xinjiang=新疆|Hong Kong=香港|Japan=日本|Korea=朝鲜半岛|India=印度|France=法国|Italy=意大利|Germany=德国|England=英格兰|United States=美国|Europe=欧洲|Asia=亚洲|Central Asia=中亚|East Asia=东亚|Persia=波斯|Mongolia=蒙古|Vietnam=越南|Cleveland=克利夫兰|London=伦敦|Paris=巴黎|New York=纽约|Tokyo=东京|Kyoto=京都")
NAMES=mapping("Xu You=许由|Yao=尧|Bo Ya=伯牙|Zhong Ziqi=钟子期|Ji Kang=嵇康|Tao Yuanming=陶渊明|Tao Qian=陶潜|Li Bai=李白|Li Po=李白|Du Fu=杜甫|Su Shi=苏轼|Su Dongpo=苏东坡|Wang Wei=王维|Confucius=孔子|Laozi=老子|Zhuangzi=庄子|Qianlong=乾隆|Kangxi=康熙|Huizong=徽宗|Yongzheng=雍正|Shun=舜")
BOOKS=mapping("Peach Blossom Spring=桃花源记|The Peach Blossom Spring=桃花源记|Lotus Sutra=法华经|Journey to the West=西游记|Songs of the South=楚辞|Chuci=楚辞|The Tale of Genji=源氏物语|Guangling San=广陵散|Melody from Guangling=广陵散|Romance of the Three Kingdoms=三国演义|Dream of the Red Chamber=红楼梦|Rites of Zhou=周礼|Book of Songs=诗经|Classic of Poetry=诗经|Analects=论语")
DYNS=mapping("Ming=明代|Qing=清代|Song=宋代|Southern Song=南宋|Northern Song=北宋|Tang=唐代|Yuan=元代|Jin=晋或金|Western Jin=西晋|Eastern Jin=东晋|Sui=隋代|Shang=商代|Zhou=周代|Western Zhou=西周|Eastern Zhou=东周|Han=汉代|Western Han=西汉|Eastern Han=东汉|Liao=辽代|Qin=秦代|Northern Wei=北魏|Northern Qi=北齐|Eastern Wei=东魏|Western Wei=西魏|Xin=新朝|Warring States=战国|Neolithic=新石器时代|Republican=民国|Five Dynasties=五代|Six Dynasties=六朝|Northern Dynasties=北朝|Southern Dynasties=南朝|Spring and Autumn=春秋")
CONCEPTS=[(r'Buddhis(?:m|ts?)','Buddhism','佛教'),(r'Chan|Zen','Chan','禅宗'),(r'(?:Dao|Tao)is(?:m|ts?)','Daoism','道教'),
          (r'Confucian(?:ism|s)?','Confucianism','儒家'),(r'literati','Literati','文人文化'),
          (r'hermits?|recluses?|reclusion|seclusion|retreats?','Reclusion','隐逸文化')]
CONCEPT_LOOKUP={n:z for _,n,z in CONCEPTS}
def concept(w):
    return next((n for p,n,z in CONCEPTS if re.fullmatch(p,w,re.I)),None)
def rx(words,flags=0):
    return re.compile(r"(?<!\w)(?:"+"|".join(map(re.escape,sorted(words,key=lambda s:(-len(s),s))))+r")(?!\w)",flags)
def creators():
    d=defaultdict(set)
    with (ROOT/'data/curation/records/graph/vertices/Creator.csv').open(encoding='utf-8') as f:
        for a in csv.DictReader(f):
            name=a['name']
            if a['name_simplified'] and ' ' in name and not re.search(r'[?()&,]|unknown|studio|workshop',name,re.I):
                d[name].add(a['name_simplified'])
    return {k:next(iter(v)) for k,v in d.items() if len(v)==1}
GEO.update(mapping("Wuxing=吴兴|Jiaxing=嘉兴|Huzhou=湖州|Taipei=台北|Hangchow=杭州|Soochow=苏州|Yangzi=长江|Yangtze=长江|Yan’an=延安|Yan'an=延安|Tiger Hill=虎丘|Huangshan=黄山|Westlake=西湖|Tai Lake=太湖|Songjiang=松江|Wulin=武林|River Ying=颍水|Changxing=长兴|Detroit=底特律|Iran=伊朗|Yangzi delta=长江三角洲|Inner Mongolia=内蒙古"))
NAMES.update(mapping("Lu Xun=鲁迅|Käthe Kollwitz=珂勒惠支|Bai Juyi=白居易|Dong Yuan=董源|Zhu Da=朱耷|Zhongchang Tong=仲长统|Wang Xizhi=王羲之|Wang Xianzhi=王献之|Du Mu=杜牧|Qu Yuan=屈原|Li Qingzhao=李清照|Sima Qian=司马迁|Tu Fu=杜甫|Chuang Tzu=庄子|Lao Tzu=老子"))
BOOKS.update(mapping("Gui qu lai ci=归去来兮辞|Liexian Quanzhuan=列仙全传|Mudan yi jueju=牡丹一绝句"))
AUTH=creators()
AUTH.update(NAMES)
TITLE=r"(?:Emperor|Empress|King|Prince|Master|Duke|General|Princess|Queen|Monk|Lord|Lady)"
RULERS={'Yao','Shun','Qianlong','Kangxi','Yongzheng','Huizong'}
REGEX={'Person':rx(AUTH),'Place':rx(GEO),'Story':rx(BOOKS),
       'Concept':re.compile(r"\b(?:"+"|".join(p for p,n,z in CONCEPTS)+r")\b",re.I)}
DRX=rx(DYNS,re.I)
DKEY={norm(k):k for k in DYNS}
EQUIV={'Place':{'Peking':'Beijing','Nanking':'Nanjing','Xi’an':"Xi'an",'Yangzi River':'Yangtze River','Taihu':'Lake Tai','Canton':'Guangzhou'},
       'Person':{'Li Po':'Li Bai','Tao Qian':'Tao Yuanming','Su Dongpo':'Su Shi'},
       'Story':{'The Peach Blossom Spring':'Peach Blossom Spring','Chuci':'Songs of the South','Melody from Guangling':'Guangling San','Classic of Poetry':'Book of Songs'}}
EXCLUDE=rx(['dynasty','dynasties','Empire','century','kingdom','period','era','reign','court','state','periods','imperial','festival','style','school','movement','museum','academy','temple','palace','hall','pagoda','monastery','university','library','garden','society','collection','gallery','National','Republic','revolution','war','rebellion','wars','art','studio','inc.'],re.I)
STOP={norm(i) for i in ('China','Chinese','Emperor','Buddha','Buddhist','Guanyin','Avalokiteshvara','Sakyamuni','Shakyamuni','Bodhisattva','Amitabha','Manjushri','Maitreya','Samantabhadra','Vishnu','Khitan','Mongols','Tibetan','Asian','Manchu','the West','East','South','North','West','Japanese','India and China','Korean','Jade Emperor','Goddess','Heaven','Earth','Unknown','Shoulao','Eight Immortals','Pure Land','Arhat','Daoist','Bodhidharma','Bo','Zhang','Li','Wang','Xu','Zhu','Chen','He','Wu','Ding','Mi','Shen','Liu','Fan','Gao','Sun','Xia','Ma','Gu','Ni','Wen','Huang','Lan','Hu','Zhao','Cheng','Lu','Dong','Xie','Yang','Cao','Du','Lin','Dai','Guo','Fu','Su','Shi','Zhou','Yu','Yun','Qiu','Zheng','Song','Jin','Zhang','Zou','Cui','Weng','Leng','Deng','Cai','Gong','Zhen','Zhong','Xiao','Shou','Zuo','Zhan','Xue','Guangxu','Wanli','Jiajing','Yongle','Chongzhen','Xuande','Zhengde','Jiaqing','Daoguang')}|set(DKEY)
EQUIV['Place'].update({'Hangchow':'Hangzhou','Soochow':'Suzhou','Yangzi':'Yangtze River','Yangtze':'Yangtze River',
                       'Yan’an':"Yan'an",'Huangshan':'Mount Huang','Westlake':'West Lake','Tai Lake':'Lake Tai'})
EQUIV['Person'].update({'Tu Fu':'Du Fu','Chuang Tzu':'Zhuangzi','Lao Tzu':'Laozi'})
STOP.update(norm(s) for s in ['Erlang Shen','He Xiangu','Li Tieguai','Liu Haichan','Lü Dongbin','Lu Dongbin','Zhongli Quan',
                              'Lan Caihe','Han Xiangzi','Cao Guojiu','Zhang Guolao','Xi Wangmu','Queen Mother of the West'])
def rulers(text,word):
    return bool(re.search(r"\b(?:"+TITLE+r")\s+"+re.escape(word)+r"\b|\b"+re.escape(word)+r"\s+(?:emperor|king)\b",text,re.I))
def simple(text):
    out=set()
    for k,pat in REGEX.items():
        for m in pat.finditer(text):
            w=m[0]
            if k=='Person' and w in RULERS and not rulers(text,w):continue
            if k=='Concept' and w=='Chan' and re.search(r'\bChan [A-Z][a-z]+',text) and not re.search(r'Chan (?:Buddh|Zen)',text):continue
            if k=='Place' and text[m.end():].lstrip().startswith(('Museum','University','Gallery')):continue
            out.add((k,w))
    return out
def parse_llm(text,items):
    out=set()
    rejected=[]
    for row in items:
        if not isinstance(row,list) or len(row) not in (2,3) or not all(isinstance(s,str) for s in row[:2]) or row[0] not in KINDS:
            rejected.append([str(row)[:100],"返回格式不符"]);continue
        c,w=row[:2]
        if not w.strip() or w not in text:
            rejected.append([w,"证据未精确出现"]);continue
        out.add((KINDS[c],w))
    return out,rejected
def gate(k,w,text):
    if k=='Person':
        w=re.sub(r'^'+TITLE+r'\s+|\s+(?:Emperor|emperor|king)$','',w)
    if k=='Place':
        w=re.sub(r'^(?:the |The |northwestern |northeastern |southwestern |southeastern |southern |northern |eastern |western )|\s+(province|city|river)$','',w)
    w=w.strip()
    if not w or w not in text or any(c in w for c in '\r\n\t'):return '',"原词缺失或跨行"
    if k=="Concept":
        if not concept(w):return '',"超出主题词表"
        if w=='Chan' and not re.search(r'(?:Chan (?:Buddh|monk|master|meditation|school)|Zen|Buddhis)',text,re.I):return '',"禅宗语境不明"
        return w,''
    if k=='Story':
        if w not in BOOKS and not (re.search(r"\b(?:story of|tale of|novel|poem|legend of|literary work|classic|sutra|book|epic|opera)\b.{0,55}"+re.escape(w),text,re.I)
                and w[:1].isupper() and 2<=len(w.split())<=11 and not EXCLUDE.search(w)):
            return '',"篇名与作品名可能混淆"
        return w,''
    if len(w)<2 or len(w)>65 or norm(w) in STOP or EXCLUDE.search(w) or re.search(r'[\d,;()?]|\b(?:or|and)\b',w):
        return '',"非人地专名或简写有歧义"
    if k=='Person':
        if w in GEO:return '',"地名与人名冲突"
        if w in RULERS and not rulers(text,w):return '',"可能仅为年号"
        if ' ' not in w and w not in AUTH and not rulers(text,w) and not re.search(re.escape(w)+r"\s*\((?:c\. )?\d",text):
            return '',"单词人名待消歧"
        if re.search(r'buddha|bodhisattva|guanyin|immortal|shakyamuni|deity|god of|goddess|arhat|sakyamuni|avalokite|bodhisatva|amitabha|maitreya',w,re.I):
            return '',"宗教形象需单列"
    if k=='Place' and (w in AUTH or re.fullmatch(r'(?:north|south|east|west|central|modern|ancient|southeast|northeast|northwest|southwest)(?:ern)? China',w,re.I)):
        return '',"地点范围或类型待核"
    if k=='Place' and re.search(re.escape(w)+r'\s+(?:Museum|University|Gallery|Institute|Foundation)',text) and text.count(w)==1:
        return '',"机构中的地名"
    return w,''
def extract(text,items):
    rules=simple(text)
    model,reject=parse_llm(text,items)
    accepted=defaultdict(set)
    for source_code,mentions in [('rule',rules),('deepseek',model)]:
        for k,w in sorted(mentions):
            name,reason=gate(k,w,text)
            if not name:reject.append([w,reason]);continue
            accepted[k,name].add(source_code)
    for k,w in list(accepted):
        if any(k==k2 and len(v)>len(w) and w in v and w not in text.replace(v,'') for k2,v in accepted):
            del accepted[k,w]
            reject.append([w,"被更完整的同类名称覆盖"])
    return rules,model,{p:('both' if len(v)==2 else next(iter(v))) for p,v in accepted.items()},reject
def catalogue(row):
    for j,s in enumerate(row['culture']):
        if not s:continue
        field='culture[%d]'%j
        if len(row['culture'])>1 or re.search(r'\?|\bor\b|probably|possibly|attributed|reportedly|perhaps|\bto\b|uncertain|\bbut\b|likely|either|maybe',s,re.I):
            yield field,'','',s,'多值、区间或不确定归属'
            continue
        periods=[m for m in DRX.finditer(s) if re.match(r'\s+(?:dynast(?:y|ies)|period)\b',s[m.end():],re.I)]
        if len(periods)==1 and norm(periods[0][0])!='jin':
            yield field,'Concept','CATALOG_PERIOD',periods[0][0],''
        elif periods:yield field,'','',s,'多朝代或 Jin 音译歧义'
        for m in REGEX['Place'].finditer(s):
            yield field,'Place','CATALOG_PLACE',m[0],''
def canonical(k,surface,rel,aid):
    if rel=='CATALOG_PERIOD':
        name=DKEY[norm(surface)]
        return 'period:'+norm(name),name+' period' if name in {'Republican','Neolithic','Warring States','Spring and Autumn','Six Dynasties','Five Dynasties','Southern Dynasties','Northern Dynasties'} else name+' dynasty',DYNS[name]
    name=concept(surface) if k=='Concept' else EQUIV.get(k,{}).get(surface,surface)
    if k=='Place' and name.endswith(' Province') and name[:-9] in GEO:name=name[:-9]
    zh={'Place':GEO,'Person':AUTH,'Concept':CONCEPT_LOOKUP,'Story':BOOKS}[k].get(name,'')
    # Homographs outside controlled dictionaries stay local to each record.
    scope='' if zh else str(aid)+':'
    return k.lower()+':'+scope+norm(name),name,zh
def evidence(text,word):
    at=text.index(word)
    left=max([m.end() for m in re.finditer(r'(?<=[.?!])\s+|[\r\n]',text[:at])]+[0,at-155])
    end=at+len(word)
    m=re.search(r'(?<=[.?!])\s+|[\r\n]',text[end:])
    return at,text[left:end+min(m.start() if m else len(text),210)].strip()
def main():
    raw=source()
    response=known()
    OUT.mkdir(exist_ok=True,parents=True)
    hold=[]; analysis=[]; obs=[]; by_edge={}; count=Counter(); entities={}
    def add(r,kind,rel,field,s,text,how):
        i=r['id']
        k,name,zh=canonical(kind,s,rel,i)
        name,zh=entities.setdefault(k,(name,zh))
        at,quote=evidence(text,s)
        assert text[at:at+len(s)]==s and quote in text and s in quote
        item=dict(artwork_id=i,kind=kind,key=k,name=name,zh=zh,rel=rel,field=field,surface=s,quote=quote,method=how,start=at)
        obs.append(item)
        edge=i,rel,k
        if edge not in by_edge:by_edge[edge]=item
    for r in raw:
        i=r['id']
        for f,k,rel,s,err in catalogue(r):
            if err:hold.append(dict(id=i,field=f,surface=s,reason=err));continue
            add(r,k,rel,f,s,r['culture'][int(f.split('[')[1][:-1])],'rule')
        for field in ('description','did_you_know'):
            text=r[field]
            if not text:continue
            if text not in response:raise ValueError('未采集文本，请检查预算及批次')
            rules,model,combo,reject=extract(text,response[text])
            analysis.append(dict(id=i,field=field,text_sha256=token(text),rule=sorted(rules),model=sorted(model),hybrid=sorted(combo)))
            hold.extend(dict(id=i,field=field,surface=w,reason=reason) for w,reason in reject)
            for (kind,w),how in sorted(combo.items(),key=lambda x:(text.index(x[0][1]),x[0])):
                add(r,kind,REL[kind],field,w,text,how)
    facts=list(by_edge.values())
    lines(OUT/'facts.jsonl',facts);lines(OUT/'mentions.jsonl',obs);lines(OUT/'triage.jsonl',hold);lines(OUT/'predictions.jsonl',analysis)
    calls=[call for c in batches() for call in json.loads(path_for(c).read_text(encoding="utf-8"))["calls"]]
    def hist(data,key):return dict(sorted(Counter(t[key] for t in data).items()))
    stats=dict(works=len(raw),with_text=sum(bool(r['description'] or r['did_you_know']) for r in raw),
        culture_missing=sum(not r['culture'] for r in raw),fields=hist(analysis,'field'),unique=len(response),calls=len(calls),
        spend=round(sum(c['cost_upper_cny'] for c in calls),6),tokens=sum(c['input']+c['output'] for c in calls),
        model=sorted(set(c["model"] for c in calls)),prompt_sha256=token(PROMPT),
        mentions=len(obs),nodes=len(entities),relations=len(facts),by_kind=hist([dict(kind=k.split(':')[0]) for k in entities],'kind'),
        by_rel=hist(facts,'rel'),method=hist(facts,'method'),text_method=hist([a for a in facts if not a['rel'].startswith('CATALOG')],'method'),
        works_linked=len({f['artwork_id'] for f in facts}),text_linked=len({f['artwork_id'] for f in facts if f['field'] in ['description','did_you_know']}),
        queue=hist(hold,'reason'),files={f.name:sha(f) for f in sorted(OUT.glob('*.jsonl'))},code_sha256=sha(__import__('pathlib').Path(__file__)))
    write(OUT/'summary.json',stats);print(json.dumps(stats,ensure_ascii=False))
if __name__=='__main__':main()
