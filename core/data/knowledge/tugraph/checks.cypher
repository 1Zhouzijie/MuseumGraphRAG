// MENTIONS_PERSON 原文证据回查
MATCH (a:Artwork)-[r:MENTIONS_PERSON]->(t:TextPerson) WHERE a.id=83458 RETURN t.id,r ORDER BY t.id;
// MENTIONS_PLACE 原文证据回查
MATCH (a:Artwork)-[r:MENTIONS_PLACE]->(t:TextPlace) WHERE a.id=75573 RETURN t.id,r ORDER BY t.id;
// HAS_CONTEXT 原文证据回查
MATCH (a:Artwork)-[r:HAS_CONTEXT]->(t:TextConcept) WHERE a.id=75575 RETURN t.id,r ORDER BY t.id;
// MENTIONS_STORY 原文证据回查
MATCH (a:Artwork)-[r:MENTIONS_STORY]->(t:TextStory) WHERE a.id=95096 RETURN t.id,r ORDER BY t.id;
// CATALOG_PLACE 原文证据回查
MATCH (a:Artwork)-[r:CATALOG_PLACE]->(t:TextPlace) WHERE a.id=75573 RETURN t.id,r ORDER BY t.id;
// CATALOG_PERIOD 原文证据回查
MATCH (a:Artwork)-[r:CATALOG_PERIOD]->(t:TextConcept) WHERE a.id=75573 RETURN t.id,r ORDER BY t.id;
// 两件作品经相同词项关联
MATCH (a:Artwork)-[:MENTIONS_STORY]->(t:TextStory)<-[:MENTIONS_STORY]-(b:Artwork) WHERE a.id=137217 AND b.id<>a.id RETURN b.id AS other,t.id AS term ORDER BY other,term LIMIT 8;
