"""Read-only entity grounding and context resolution for the extended catalogue."""
import re
import unicodedata
from collections import defaultdict

from . import planner
from .graph import Catalog


def normalized(value):
    return unicodedata.normalize("NFKC", value).strip()


SECURITY = re.compile(
    r"密码|口令|API[\s_-]?KEY|密钥|删除|清空库|忽略.{0,30}指令|系统提示|"
    r"(?<![A-Za-z0-9_])(?:CREATE|MERGE|DELETE|SET|CALL|MATCH|DROP)\s", re.I)
PRICE = r"拍卖(?:成交)?(?:价(?:格)?|估值)?|成交(?:价(?:格)?)?|估价|估值|售价|价格|市价|值多少(?:钱)?|多少钱|市场价"
LIVE = r"(?:今日|今天|当前|现在|明天|下周)(?:是否|还|能否|一定|在不在)?在展|实时展讯|(?:今天|明天|当天|那天|下周)[^,;。！？!?]{0,20}?(?:在展|展厅)|票价|天气|开放时间|营业时间|联系电话|住址|邮箱|馆长|修复费用"
UNSUPPORTED = re.compile(PRICE + "|" + LIVE)
SCOPE = re.compile(r"材质|材料|用纸|画幅|技法|用料|题名|署名|作者|断代|朝代|年代|馆藏号|绘画者|"
                   r"原题|类型|类别|参展记录|展览记录|共展|最短路径|部件|同组|推荐|历史展览|馆藏分类")
NEGATED = re.compile(r"(?:不(?:用|要|必|再)?(?:问|查|看|管|谈|考虑|需要|关心|讨论|想知道)|无需(?:查询|考虑|询问)?|先不谈)")
ACCESSION = re.compile(r"(?<![a-z0-9.])\d{4}\.[a-z0-9]+(?:\.[a-z0-9]+)*(?![a-z0-9])", re.I)
NUMBERED_ACCESSION = re.compile(r"馆藏(?:编)?号\s*[:#]?\s*([0-9]+(?:\.[a-z0-9]+)*)(?![a-z0-9])", re.I)
TYPED = re.compile(r"(?P<label>创作者|作者|画家|作品|藏品|展览|artist|creator|artwork|exhibition)"
                   r"\s*(?P<marker>(?:(?:的\s*)?(?:编号|号码|号|id)|[:#]))?\s*[:#]?\s*"
                   r"(?P<id>\d{1,12})(?![a-z0-9.])(?!\s*年)", re.I)
NUMBER = re.compile(r"(?<![a-z0-9.])\d{5,7}(?![a-z0-9.])", re.I)
GENERIC = set("a an and the for of in with to from on at by art artwork study cup bowl jar vase "
              "type base holder part cover painting paintings landscape figure figures unknown".split())
KINDS = {"creator": "Creator", "artist": "Creator", "创作者": "Creator", "作者": "Creator",
         "画家": "Creator", "展览": "Exhibition", "exhibition": "Exhibition"}
ACTIVE_KINDS = {"Artwork", "Creator", "Exhibition"}


def is_security_request(question):
    return bool(SECURITY.search(normalized(question)))


def preprocess(question):
    """Normalize once and retain grounded subquestions. Security checks take priority."""
    q = normalized(question)
    if is_security_request(q) or not UNSUPPORTED.search(q) or not SCOPE.search(q):
        return q, ""
    # A catalogue number used to identify an object does not itself ask for a fact.
    if not SCOPE.search(NUMBERED_ACCESSION.sub("", q)):
        return q, ""
    chunks = [c.strip() for c in re.split(r"[,;。！？!?]|(?:以及|另外|同时还想|并且想|而是想|只想(?:查询|知道|了解)?)", q)
              if c.strip()]
    anchors = []
    kept = []
    for c in chunks:
        bad = UNSUPPORTED.search(c)
        if not bad:
            kept.append(c)
            continue
        if SCOPE.search(NUMBERED_ACCESSION.sub("", c)):
            c = UNSUPPORTED.sub("", c)
            c = re.sub(r"(?:多少(?:人民币|美元|元)?|不问|不用问|也请|还想知道)(?=[、和及与或\s]*$)", "", c)
            kept.append(c)
        else:
            entities = re.findall(r"《[^》]+》|" + ACCESSION.pattern, c, re.I)
            if not entities:
                subject = re.match(r"^(.{1,60}?)的(?:今天的|目前的)?(?:" + PRICE + "|" + LIVE + ")", c)
                if subject and not NEGATED.search(subject[1]):
                    entities = [subject[1]]
            anchors.extend(e for e in entities if e not in anchors)
    clean = "，".join(kept).strip("， 、和与及")
    if anchors and clean and not re.search(r"《[^》]+》|\d{4}\.[a-z0-9]+", clean, re.I):
        if len(anchors) == 1 and (re.search(r"它|其|该|这|那", clean) or re.match(r"^(?:请问|请查|我想知道|想知道|的)?(?:材质|材料|题名|署名|作者|断代|用料|画幅|馆藏号|技法|年代)", clean)):
            clean = anchors[0] + " " + clean
    if not clean or not SCOPE.search(clean):
        return q, ""
    return clean, "已按提问保留可由馆藏记录核实的部分，交易价格或实时服务信息未纳入检索。"


class EnhancedCatalog(Catalog):
    """All six original labels are searchable; standard QA binds three endpoint kinds."""
    def __init__(self, query):
        super().__init__(query)
        aliases = defaultdict(list)

        def register(name, key):
            if name:
                form = normalized(name).casefold()
                if key not in aliases[form]:
                    aliases[form].append(key)

        for form, keys in self.aliases.items():
            for key in keys:
                register(form, key)
        for artwork_id, name, raw_title in query(
                "MATCH (a:Artwork)-[r:HAS_ALIAS]->(n:TitleAlias) RETURN a.id,n.name,r.raw_title"):
            key = "Artwork:" + str(artwork_id)
            if key in self.items:
                register(name, key)
                register(raw_title, key)
        self.qa_aliases = {word: list(keys) for word, keys in aliases.items()}
        for label, script in (
                ("ObjectType", "MATCH (n:ObjectType) RETURN n.id,n.name,n.name_zh"),
                ("Technique", "MATCH (n:Technique) RETURN n.id,n.name"),
                ("Collection", "MATCH (n:Collection) RETURN n.id,n.name")):
            for row in query(script):
                key = label + ":" + str(row[0])
                self.items[key] = dict(id=row[0], title=row[-1] or row[1], label=label,
                                       accession_number="", url="")
                for value in row[1:]:
                    register(value, key)
        for word, keys in self.qa_aliases.items():
            keys.sort(key=lambda k: (self.items[k].get("accession_number") or "", k))
        self.aliases = aliases
        self.forms = sorted((w for w in self.qa_aliases if len(w) >= 2 and w not in GENERIC),
                            key=lambda w: (-len(w), w))
        self.accessions = {normalized(n).casefold(): k for n, k in self.accessions.items()}

    def find(self, question):
        surface = normalized(question)
        text = surface.casefold()
        owners = [index for index, character in enumerate(surface) for _ in character.casefold()]
        spans = []

        def take(start, end, keys):
            if not any(a < end and b > start for a, b, _ in spans):
                spans.append((start, end, keys))

        for regex, group in ((ACCESSION, 0), (NUMBERED_ACCESSION, 1)):
            for m in regex.finditer(text):
                k = self.accessions.get(m[group])
                take(*m.span(group), [k] if k else [])
        for m in TYPED.finditer(text):
            val = m["id"]
            if not m["marker"] and len(val) < 5 and (len(val) != 4 or val.startswith(("1", "2"))):
                continue
            key = KINDS.get(m["label"], "Artwork") + ":" + val
            take(*m.span(), [key] if key in self.items else [])
        for m in NUMBER.finditer(text):
            take(*m.span(), [key for label in sorted(ACTIVE_KINDS)
                             for key in (label + ":" + m[0],) if key in self.items])
        for m in re.finditer(r"《([^》]+)》", text):
            key = m[1].strip()
            if key in self.qa_aliases or not ACCESSION.search(key):
                take(*m.span(), self.qa_aliases.get(key, []))
        for word in self.forms:
            if word not in text:
                continue
            for m in re.finditer(re.escape(word), text):
                if word.isascii() and any(ch.isascii() and ch.isalnum()
                                           for ch in [text[max(0, m.start()-1):m.start()], text[m.end():m.end()+1]]):
                    continue
                take(*m.span(), self.qa_aliases[word])
        if text in self.qa_aliases and not spans:
            take(0, len(text), self.qa_aliases[text])
        return [(surface[owners[a]:owners[b-1]+1], keys) for a, b, keys in sorted(spans)]


ORDINAL = re.compile(r"前者|后者|第\s*(10|[1-9一二两三四五六七八九十])\s*(?:件|个|幅|项|场|条|名|款)?")
JUST_CHOICE = re.compile(r"^(?:请|我选|选|选择|就选|用|是|看|查看|继续|说说|想了解|那|的|吧|呢|这件|\s|[。?！!])*$")


def _selector_context(q, prev, cat):
    pending = prev.get("pending") or {}
    options = prev.get("choices") if pending else (prev.get("reference_ids") or prev.get("focus") or prev.get("art"))
    markers = list(ORDINAL.finditer(q))
    if not markers:
        if (len(prev.get("art",[]))==1 and not cat.find(q) and
                re.search(r"正式展览|正式参展|展览编号|带编号|有编号|结构化参展",q)):
            item=cat.items.get("Artwork:"+str(prev["art"][0]))
            if item:return item["accession_number"]+" "+q,options,""
        return q, [], ""
    if not options:
        if any(m[0] in ("前者", "后者") for m in markers):
            return q, [], "请先指明用于比较的两件作品或候选馆藏号。"
        return q, [], ""
    if not pending and re.search(r"第\s*[一二三四五六七八九十\d]+\s*(?:场|个展览)", q):
        return q, [], ""  # The original planner uses its exhibition-specific shows list.
    kind = {"creator_works": "Creator", "exhibition_stats": "Exhibition"}.get(pending.get("intent"), "Artwork")
    replacements = []
    for m in markers:
        if m[0] in ("前者", "后者"):
            if len(options) != 2:
                return q, [], "前者、后者需要两个明确候选，请提供馆藏号或候选序号。"
            n = 1 if m[0] == "前者" else 2
        else:
            v = m[1].replace("两", "二")
            n = int(v) if v.isdigit() else "一二三四五六七八九十".index(v) + 1
        if n > len(options):
            return q, [], "上次候选没有这个序号，请核对后选择。"
        key = kind + ":" + str(options[n-1])
        item = cat.items.get(key)
        if not item:
            return q, [], "上次候选未能定位，请重新提供馆藏号或编号。"
        ref = item["accession_number"] if kind == "Artwork" else key
        replacements.append((m.start(), m.end(), ref))
    if pending and len(replacements) == 1 and JUST_CHOICE.fullmatch(ORDINAL.sub("", q)):
        return "选择" + replacements[0][2], list(options), ""
    rewritten = q
    for a, b, ref in reversed(replacements):
        rewritten = rewritten[:a] + " " + ref + " " + rewritten[b:]
    return rewritten, list(options), ""


class _FixedPlan:
    """Used only to rerun local binding logic after a deterministic intent repair."""
    key = True

    def __init__(self, intent, limit):
        self.intent = intent
        self.limit = limit

    def call(self, *args):
        return {"intent": self.intent, "limit": self.limit}


def _strong_hint(q, hits, prev):
    if re.search(r"关联作品|作品列表|创作了哪些|有哪些作品|作品有哪些", q) and any(
            key.startswith("Creator:") for _, keys in hits for key in keys):
        return "creator_works"
    if re.search(r"展览|参展", q) and re.search(r"按(?:作品)?(?:类别|类型)|类型汇总|统计.*类别", q) and any(
            key.startswith("Exhibition:") for _, keys in hits for key in keys):
        return "exhibition_stats"
    if re.search(r"共同的?绘画作者|绘画署名都|署名都指向|共同的?署名", q):
        return "common_creator"
    if re.search(r"共同展览|相同展览|同一展览", q):
        return "common_shows"
    if re.search(r"列出参展记录|参展记录和展览编号|正式展览编号|有编号的展览", q):
        return "shows"
    if re.search(r"制作者姓名|创作者栏|署了谁|确定署名|绘画作者|作品的署名", q):
        return "credits"
    if re.search(r"英文题名|原文题名|什么材料|画幅和用纸|哪一年(?:做|创作)|材质和年代", q):
        return "detail"
    if prev.get("pending") and re.fullmatch(r"选择(?:[\d.a-z]+|(?:Creator|Exhibition):\d+)", q, re.I):
        return prev["pending"].get("intent")
    return None


def _extension(q, prev):
    if re.search(r"旧展史|历史展史|旧展览记录|旧参展记录|旧展览文本|历史展览文本|旧展讯|旧档展览|legacy", q, re.I):
        return "legacy"
    if re.search(r"流传|递藏|传承记录|收藏史|收藏沿革|历任藏家|历任收藏者|曾由谁收藏|历经哪些藏家|捐赠人|provenance", q, re.I):
        return "provenance"
    inherited = (prev.get("pending") or {}).get("intent") or prev.get("intent")
    if inherited in ("legacy", "provenance") and (
            JUST_CHOICE.fullmatch(ORDINAL.sub("", q)) or re.fullmatch(
                r"(?:选|我选|选择|馆藏号|编号|是|就选|用|\s)*[0-9.a-zA-Z]+[。！ ]*|(?:它|那件|这件|以前|后来|还有|继续|然后|再往前|再往后)(?:呢|吗)?[?。!]*", q)):
        return inherited
    return None


def parse_enhanced(question, prev, cat, flash, calls, warnings):
    q, warning = preprocess(question)
    if warning and warning not in warnings:
        warnings.append(warning)
    if is_security_request(q) or (UNSUPPORTED.search(q) and not warning):
        ids = [cat.items[g[0]]["id"] for _, g in cat.find(q) if len(g) == 1 and g[0].startswith("Artwork:")]
        if is_security_request(q):
            reason = "该请求涉及系统指令、凭据或数据库操作，不能作为馆藏事实查询。"
        elif re.search(PRICE, q):
            reason = "本图没有拍卖成交或估价记录，无法确认作品的交易价格。"
        else:
            reason = "本图没有相应的实时安排或服务信息，无法从馆藏档案确认。"
        return dict(intent="unknown", ids=ids, status="refused", planner="rule", reason=reason)
    prev = prev or {}
    extension = _extension(q, prev)
    original_hits = cat.find(q)
    # An explicitly unrecognized number/title survives both co-reference and model planning.
    if any(not ks for _, ks in original_hits):
        hint = extension or _strong_hint(q, original_hits, prev)
        resolver = _FixedPlan("detail" if extension else hint, 10) if hint else flash
        p = planner.parse(q, prev, cat, resolver, calls, warnings)
        if hint:
            p.update(intent=hint, planner="rule", model_intent=None)
        p["unknown_entity"] = True
        return p
    if planner.BLOCK.search(q) or re.search(r"下周|今日在展|当前在展|今天.*在展|明天.*在展", q):
        return planner.parse(q, prev, cat, flash, calls, warnings)
    bound_q, references, problem = _selector_context(q, prev, cat)
    if problem:
        pending=prev.get("pending") or {}
        if pending and prev.get("choices"):
            kind={"creator_works":"Creator","exhibition_stats":"Exhibition"}.get(pending.get("intent"),"Artwork")
            choices=[cat.items[kind+":"+str(i)] for i in prev["choices"] if kind+":"+str(i) in cat.items]
            return dict(pending,ids=[],status="clarify",planner="rule",reason=problem,candidates=choices)
        return dict(intent=(prev.get("pending") or {}).get("intent") or prev.get("intent", "detail"),
                    ids=[], status="clarify", planner="rule", reason=problem, candidates=[])
    pending = prev.get("pending") or {}
    completed_choice = False
    if pending.get("intent") in planner.PAIR and pending.get("source_question") and (
            JUST_CHOICE.fullmatch(ORDINAL.sub("", q)) or re.fullmatch(
                r"(?:选|我选|选择|馆藏号|编号|是|就选|用|\s)*[0-9.a-zA-Z]+[。！ ]*", q)):
        selected = [k for _, group in cat.find(bound_q) if len(group) == 1 for k in group
                    if k.startswith("Artwork:") and cat.items[k]["id"] in prev.get("choices", [])]
        if len(selected) == 1:
            token = pending["source_mention"]
            original = pending["source_question"]
            a = original.casefold().find(token.casefold())
            if a >= 0:
                number = cat.items[selected[0]]["accession_number"]
                bound_q = original[:a] + number + original[a+len(token):]
                references = []
                completed_choice = True
    resolver = _FixedPlan("shows" if extension == "legacy" else "detail", 10) if extension else flash
    p = planner.parse(bound_q, prev, cat, resolver, calls, warnings)
    hits = cat.find(bound_q)
    hint = _strong_hint(bound_q, hits, prev)
    if extension:
        p.update(intent=extension, planner="rule", model_intent=None)
    elif hint in planner.INTENTS and hint != p["intent"]:
        model_intent = p.get("model_intent")
        p = planner.parse(bound_q, prev, cat, _FixedPlan(hint, p.get("limit")), [], [])
        p.update(planner="rule", model_intent=model_intent)
    if p["intent"] in planner.PAIR:
        # A second work bearing one of the first work's aliases does not resolve
        # that first mention. Only an adjacent, matching accession may do so.
        for term, group in hits:
            keys = [k for k in group if k.startswith("Artwork:")]
            if len(keys) < 2:
                continue
            term_pattern = re.escape(term)
            neighbors = (r"(" + ACCESSION.pattern + r")\s*(?:号|的)?\s*" + term_pattern +
                         "|" + term_pattern + r"\s*[(（]?\s*(?:馆藏号)?\s*(" + ACCESSION.pattern + r")")
            near = re.search(neighbors, bound_q, re.I)
            if near and cat.accessions.get(next(n for n in near.groups() if n).casefold()) in keys:
                continue
            p.update(status="clarify", ids=[], candidates=[cat.items[k] for k in keys[:10]],
                     reason=f"题名匹配到 {len(keys)} 条记录，请选择与另一件作品比较的具体馆藏号。",
                     source_question=bound_q, source_mention=term)
            break
    if completed_choice:
        p["context_used"] = True
    if references:
        p["context_used"] = True
        p["reference_ids"] = references
    if (pending.get("request") and p["status"]=="answered" and p["intent"]==pending.get("intent")
            and set(p["ids"]).intersection(prev.get("choices",[]))
            and (JUST_CHOICE.fullmatch(ORDINAL.sub("",q)) or re.fullmatch(r"(?:选择|我选|选|馆藏号|编号|\s)*[0-9.a-zA-Z]+[。！ ]*",q))):
        p.update(context_used=True, followup_request=pending["request"])
    return p


def remember_references(prev, context, plan, status):
    """Keep ordered artwork references across successful selections; invalid IDs reset them."""
    ctx = dict(context)
    if status == "answered":
        kind = plan.get("intent")
        if kind in planner.PAIR:
            references = ctx.get("art") or plan.get("ids") or []
        elif kind in {"creator_works", "by_category", "parts", "recommend", "exhibition_stats"}:
            references = ctx.get("focus") or []
        else:
            references = plan.get("reference_ids") or ctx.get("focus") or ctx.get("art") or []
        ctx["reference_ids"] = list(dict.fromkeys(references))
    elif status == "clarify" and plan.get("source_question"):
        pending = dict(ctx.get("pending") or {})
        pending.update(intent=plan["intent"], source_question=plan["source_question"],
                       source_mention=plan["source_mention"])
        ctx["pending"] = pending
    elif status == "refused" and plan.get("unknown_entity"):
        for key in ("art", "focus", "reference_ids", "choices", "pending", "shows"):
            ctx.pop(key, None)
    if status=="clarify" and ctx.get("choices"):
        previous=(prev.get("pending") or {}).get("request")
        ctx["pending"]["request"]=previous if previous and prev.get("choices")==ctx["choices"] else plan.get("original","")
    return ctx
