"""Post-evaluation exclusions for serving; the held-out scores and imported graph stay frozen."""
from .phase3_sample import source,BASE,sha
from .phase3_extract import write,OUT
import json,re
from collections import Counter
EXCLUDE={
"Person":"""Erlang Shen|Bodhisattava of Compassion|Chang E|Dark Warrior|Director of Destiny|Director of Emolument|Director of Office|Eccentrics from Yangzhou|Father|Father of the East|Field Marshal|Field Marshal Gao|Five Emperors|Hehe Grand Guardian|Green Dragon|He Qiong|Jade|Lieutenant General|Marshal Tianpeng|Mother of the West|Noble Minister|Pine Planter|Poetic Pattern of Song Ware|Red Bird|Superior General|True Lords|Weaving Maid|White Tiger|Xin Jiang|Xuanwu|Yellow|Zhao Gongming|Zhong Kui|king of Joseon|of Hell|of Qin|of Wu|Chairman Mao|Tenth Karmapa|Ziwei|Du [Fu]""",
"Place":"""Central Asian|Chang Gate|Chu|Diao bridge|Forbidden City|Goryeo|Goldwater Bridge|Guanghan gong|Han China|Hemudu culture|Joseon|MFA Boston|Manpukuji|Milky Way|Nine Territories|Persian|Qingbai|Roman|Sassanian|Sogdian|Southern Tang|Tang China|Thousand Acres of Clouds|Topkapi Saray|Veltrusy castle|Wu Liang shrine|Xiudingsi|Xiuneisi|Xu Gate|Yongning gong|mainland China|moon|part of China|Yangzi delta|Gansu corridor|Guangxi provinces|Xingjiang""",
"Story":"Central Documents|Lady of Literary Propagation|Ten Stages of Enlightenment"}
EXCLUDE={k:set(v.split('|')) for k,v in EXCLUDE.items()}
def reason(f):
    w=f['surface']
    if w in EXCLUDE.get(f['kind'],set()):return "类型或边界待核"
    if f['kind']=='Place' and re.search(r'\b'+re.escape(w)+r'\s+(?:Museum|Gallery|University|Institute|Foundation|painting|version|scroll)',f['quote'],re.I):
        return "机构名称中的地名"
    return ''
def main():
    docs={r['id']:r for r in source()}
    facts=OUT/'facts.jsonl'
    rows=list(map(json.loads,facts.read_text(encoding='utf-8').splitlines()))
    seen=set();hold=[]
    for f in rows:
        i,k,r=f["artwork_id"],f["key"],f["rel"]
        if (i,k,r) in seen:raise ValueError('重复边')
        seen.add((i,k,r))
        m=re.fullmatch(r'culture\[(\d+)\]',f["field"])
        text=docs[i]["culture"][int(m[1])] if m else docs[i][f["field"]]
        a=f["start"];w=f["surface"]
        if text[a:a+len(w)]!=w or f["quote"] not in text or w not in f['quote']:raise ValueError('未能回指原文')
        issue=reason(f)
        if issue:hold.append(dict(artwork_id=i,rel=r,key=k,reason=issue))
    write(OUT/'withheld.json',hold)
    stats=dict(facts_sha256=sha(facts),withheld_sha256=sha(OUT/'withheld.json'),total=len(seen),withheld=len(hold),published=len(seen)-len(hold),
               by_rel=dict(Counter(h['rel'] for h in hold)),checks="id,field,surface,start,quote,unique triple")
    write(OUT/'publication.json',stats)
    print(stats)
if __name__=='__main__':main()
