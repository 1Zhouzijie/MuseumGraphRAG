// 1. 简体题名能否定位馆藏原题与馆藏号？
MATCH (a:Artwork {title_simplified:'银槎杯'})
RETURN a.id, a.title_original, a.accession_number, a.url;

// 2. 朱碧山的署名是否有限定语？
MATCH (a:Artwork {accession_number:'1977.7'})-[r:CREDITS_CREATOR]->(c:Creator)
RETURN c.name_simplified, r.role, r.qualifier, r.source_path;

// 3. 双仙人耳杯的分类和馆方断代为何需要复核？
MATCH (a:Artwork {accession_number:'1952.510'})-[:IN_COLLECTION]->(g:Collection)
RETURN g.name, a.culture, a.creation_date, a.period_review, a.description;

// 4. 八仙纹碗有几条署名边？返回零时不能推断作者。
MATCH (a:Artwork {accession_number:'1989.304.1'})-[r:CREDITS_CREATOR]->(c:Creator)
RETURN count(r) AS credits;

// 5. 仅按独立藏品统计，数量最多的三类是什么？
MATCH (a:Artwork {record_type:'object'})-[:HAS_TYPE]->(t:ObjectType)
RETURN t.name_zh AS category, count(a) AS amount
ORDER BY amount DESC, category LIMIT 3;

// 6. 两件杯子参加过哪些相同展览？
MATCH (a:Artwork {accession_number:'1977.7'})-[:EXHIBITED_IN]->(e:Exhibition)
      <-[:EXHIBITED_IN]-(b:Artwork {accession_number:'1952.510'})
RETURN e.id AS show_id, e.title, a.url, b.url ORDER BY show_id;

// 7. 江山秋霁图和青弁图的绘画署名是否相同？
MATCH (a:Artwork {accession_number:'1959.46'})-[r:CREDITS_CREATOR]->(c:Creator)
      <-[s:CREDITS_CREATOR]-(b:Artwork {accession_number:'1980.10'})
WHERE r.role = 'artist' AND s.role = 'artist'
RETURN c.id, c.name_simplified, r.qualifier, s.qualifier;

// 8. 何仙姑雕像的主体和什么部件同属一套？
MATCH (a:Artwork {accession_number:'1976.60.a'})-[:PART_OF]->(g:Artwork)
      <-[:PART_OF]-(b:Artwork)
WHERE a.id <> b.id
RETURN g.accession_number, b.accession_number, b.title;

// 9. 指定展览中的独立藏品按作品类型如何分布？
MATCH (e:Exhibition {id:395234})<-[:EXHIBITED_IN]-(a:Artwork)-[:HAS_TYPE]->(t:ObjectType)
WHERE a.record_type = 'object'
RETURN t.name_zh AS category, count(DISTINCT a.id) AS amount
ORDER BY amount DESC, category;

// 10. 在独立藏品中，推荐三件与银槎杯共展次数最多的作品。
MATCH (a:Artwork {accession_number:'1977.7'})-[:EXHIBITED_IN]->(e:Exhibition)
      <-[:EXHIBITED_IN]-(b:Artwork)
WHERE a.id <> b.id AND b.record_type = 'object'
RETURN b.accession_number AS accession, b.title_simplified AS simplified_title,
       count(DISTINCT e.id) AS shared_shows
ORDER BY shared_shows DESC, accession LIMIT 3;
