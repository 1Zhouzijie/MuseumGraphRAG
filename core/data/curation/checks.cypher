// A1 通过馆方别名定位作品
MATCH (a:Artwork)-[r:HAS_ALIAS]->(n:TitleAlias {id:'wucai baluster jar and cover'})
RETURN a.id,a.accession_number,a.title,r.raw_title,r.source_path ORDER BY a.id;
// A2 同一别名的候选保留各自的馆藏号
MATCH (a:Artwork)-[r:HAS_ALIAS]->(n:TitleAlias {id:'black glazed tea bowl'})
RETURN a.id,a.accession_number,r.source_path ORDER BY a.id;
// A3 规范技法相同的作品仍能追溯原词
MATCH (a:Artwork)-[r:USES_TECHNIQUE]->(t:Technique)
WHERE t.id='hanging scroll; ink on paper'
RETURN t.name,r.raw_term,t.tags,count(a) ORDER BY r.raw_term;
// A4 从作品经旧展史文本走到候选场馆名
MATCH (a:Artwork {id:95094})-[r:HAS_HISTORY]->(h:HistoryMention)-[:NAMES_VENUE]->(v:VenueName)
RETURN a.accession_number,r.source_path,h.title,h.year,v.name,h.status;
// A5 对比日期矛盾的展史与来源字段
MATCH (a:Artwork {id:105954})-[r:HAS_HISTORY]->(h:HistoryMention)
RETURN a.accession_number,r.source_path,h.year,h.date_value,h.date_conflict,h.status;
// A6 检查同名创作者的独立编号和署名限定
MATCH (a:Artwork)-[r:CREDITS_CREATOR]->(c:Creator)
WHERE c.id=6269 OR c.id=31494
RETURN c.id,c.name_simplified,a.accession_number,r.qualifier ORDER BY c.id;
// A7 待复核记录不应连接场馆名
MATCH (h:HistoryMention)-[r:NAMES_VENUE]->(v:VenueName)
WHERE h.status='review'
RETURN count(r);
// A8 仅有展史原文的例子没有补造正式参展边
MATCH (a:Artwork {id:95094})-[r:EXHIBITED_IN]->(e:Exhibition)
RETURN count(r);
