"""Conservative candidate extraction from a single legacy exhibition note.

All returned values are strings. Offsets and dates refer only to this note.
A candidate is an aid to review, never a new exhibition or participation edge.
"""
import re
from datetime import date

YEAR = r"(?:18|19|20)\d{2}"
MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")
MONTH = r"\b(?:" + "|".join(m + "|" + m[:3] for m in MONTHS) + r"|Sept)\b\.?"
MONTH_RE = re.compile(MONTH, re.I)
YEAR_RE = re.compile(r"(?<![\d.])(" + YEAR + r")(?![\d.])")
NUM_DATE = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(" + YEAR + r"|\d{2})(?!\d)")
YEAR_LEAD = re.compile(r"^(" + YEAR + r")\s+")
QUOTES = re.compile(r'["“]([^"“”]+)["”]')
VENUE = re.compile(
    r"\b(?:museums?|musées?|museo|galler(?:y|ies)|universit\w*|"
    r"academ\w+|institut\w*|college|library|society|centre|center|bunkakan|palazzo|"
    r"haus|trust|council|school|house|club|hall|foundation|biennale|fine art|"
    r"art collection|CMA|LACMA|Ltd|Inc|Co|sons?|Eskenazi)\b|(?:美術館|博物館)", re.I)
ABBR = re.compile(r"(?:\b[A-Z]|\b(?:ca|dr|mr|mrs|st|no|vol|inc|ltd|cat|exh|pl|fig|repr|pp|p))\.$", re.I)
CITATION = re.compile(r"\b(?:bull(?:etin)?\.|bulletin\b|exh\.?\s*cat\b|exhib\.?\s*cat\b|catalogue raisonné)", re.I)
NOTE = re.compile(r"\b(?:not (?:exhibited|shown|on view)|(?:photo[- ]?)?reproduction only|cancel[el]+d|listed only)\b", re.I)
CONTINUATION = re.compile(r"^(?:(?:also|and)\s+to|travel(?:l?ed|ing)\s+to|then\s+(?:at|to))\s*[:,]?\s*", re.I)
TOUR_WORD = re.compile(r"\b(?:travel(?:l?ed|l?ing) to|toured to|subsequent venues?|also shown at|then (?:to|at))\b", re.I)
REF_TAIL = re.compile(r"[,;:]?\s*(?:\bcat(?:alogu?e)?\.?\s*(?:no|#)|\bexh\.?\s*cat\b|\bno\.?\s+(?:catalog|\d)|\brepr\.|\bp{1,2}\.\s*\d|#\s*\d).*$", re.I)


def trim(s):
    return s.strip(" \t\r\n.,;:\"“”")


def is_venue(s):
    # A title can mention its lender or collection; such mentions are not venues.
    return bool(VENUE.search(s) and not re.search(r"\brotation\b", s, re.I) and not re.search(
        r"\b(?:from|lent by|masterpieces of|treasures of|exhibition of|arts of)\b", s, re.I))


def venue_in(s):
    """Select the first institution segment. Keep source spelling and leading The."""
    cells = re.split(r"\s*[,;]\s*|\s*\((?:organizer|organiser)\)\s*", s, flags=re.I)
    for i, raw in enumerate(cells):
        cell = re.sub(r"^\s*(?:" + YEAR + r"\s+|and\s+)", "", raw, flags=re.I)
        cell = re.split(r"\s*[:(]|" + MONTH, cell, maxsplit=1, flags=re.I)[0].strip(" .,;")
        cell = re.sub(r"\s+" + YEAR + r"$", "", cell)
        cell = re.sub(r"^Gallery\s+(?:[IVXLCDM]+|\d+)\.\s+", "", cell, flags=re.I)
        cell = re.sub(r"^(?:(?:exhibition|exhibited|shown|held|on view)\s+at\s+)", "", cell, flags=re.I)
        cell = re.split(r"\s+(?=\d{1,2}/\d{1,2})", cell, maxsplit=1)[0].strip()
        if re.search(r"\b(?:department|dept|press|catalog(?:ue)?|exhibition|loan periods?|biennale)\b", cell, re.I):
            continue
        if not is_venue(cell) or len(cell) > 160:
            continue
        if i + 1 < len(cells) and re.fullmatch(r"(?:Inc|Ltd|Co)\.?", cells[i + 1], re.I):
            return cell + ", " + cells[i + 1]
        return cell
    return ""


def get_fields(s):
    """Resolve boundaries before looking for years so dates in titles stay titles."""
    quoted = QUOTES.search(s)
    if quoted:
        title = trim(quoted[1])
        sides = (s[:quoted.start()], s[quoted.end():])
        venue = ""
        for side in sides:
            for part in re.split(r":|[()]", CONTINUATION.sub("", side)):
                venue = venue_in(part)
                if venue:
                    break
            if venue:
                break
        return title, venue, s[:quoted.start()] + " " + s[quoted.end():], "quoted_title"

    # Take the first actual sentence boundary; protect initials and abbreviations.
    for boundary in re.finditer(r"\.(?=\s+[^\W\d_])", s):
        head = s[:boundary.end()]
        if ABBR.search(head) or MONTH_RE.fullmatch(head.split()[-1]):
            continue
        tail = s[boundary.end():].lstrip()
        if not tail or re.match(r"(?:cat\.|no\.|p\.|lent by|reproduced|photo-reproduction)", tail, re.I):
            break
        if MONTH_RE.match(tail) or YEAR_LEAD.match(head):
            break
        # The tail can start with the dealer's initials or with a city only.
        venue_text = re.split(r"(?<!\b[A-Z])\.\s+(?=[A-Z][a-z]+,)", tail, maxsplit=1)[0]
        if is_venue(trim(head)) and not venue_in(venue_text) and not re.search(r"[,()]\s*" + YEAR, tail):
            break
        return trim(head), venue_in(venue_text), tail, "title_then_venue"

    prefix = YEAR_LEAD.match(s)
    if prefix:
        fields = s[prefix.end():].split(",", 2)
        if len(fields) >= 2 and is_venue(fields[0]) and not re.search(r"^(?:#|no\.\s*\d)", fields[1].strip(), re.I):
            return trim(fields[1]), trim(fields[0]), s, "year_venue_title"

    # Rotation headings can be followed by a comma, colon or semicolon, often
    # without any venue; the numbered gallery in that heading is not a host.
    rotation = re.match(r"^(.{1,100}?\bRotation(?:\s*\(Gallery [^()]+\))?)\s*[,;:]\s*(.+)", s, re.I)
    if rotation:
        return trim(rotation[1]), venue_in(rotation[2]), rotation[2], "rotation_heading"

    # Typical catalogue shorthand: Institution, city, 1974: Author, title, cat. no.
    dated_colon = re.search(r"(?<!\d)(" + YEAR + r")\s*:\s*", s)
    if dated_colon:
        left, right = s[:dated_colon.start()], trim(REF_TAIL.sub("", s[dated_colon.end():]))
        venue = venue_in(left)
        if venue:
            # Drop a short cataloguer surname only where another title follows.
            right = re.sub(r"^(?:\d{1,2}\s+)?" + MONTH + r"[^:]{1,28}:\s*", "", right, flags=re.I)
            right = re.sub(r"^[A-Z][a-z'-]{1,15},\s+(?=\S)", "", right)
            return right, venue, s[:dated_colon.end()], "venue_year_title"

    items = [trim(x) for x in s.split(",")]
    leading = YEAR_LEAD.match(s)
    if len(items) >= 2:
        first = YEAR_LEAD.sub("", items[0])
        if is_venue(first):
            if len(items)>=4 and re.match(r"^(?:University of|College of)\s",items[1],re.I):
                end=next((i for i in range(3,len(items)) if MONTH_RE.match(items[i])),None)
                if end:
                    return ", ".join(items[2:end]),venue_in(first),", ".join(items[end:]),"campus_venue"
            if MONTH_RE.search(items[1]) or re.match(r"^(?:[A-Z]{2}|\d{4})$", items[1]):
                return "", venue_in(first), s, "venue_only"
            # A venue followed by a city/state has no explicit exhibition title.
            if (len(items) >= 3 and re.match(r"^(?:[A-Z]{2}\b|\()", items[2])
                    or re.search(r"\(\s*(?:" + MONTH + "|" + YEAR + ")", items[1], re.I)):
                return "", venue_in(first), s, "venue_only"
            if leading or (len(items) >= 3 and MONTH_RE.search(items[2])):
                return items[1], first, s if leading else ",".join(items[2:]), "venue_then_title"
        if not is_venue(first) and is_venue(items[1]):
            return first, venue_in(items[1]), ",".join(items[1:]), "title_comma_venue"
    return "", venue_in(s), s, "unresolved"


def date_info(s):
    """Find the first contextual date, with day precision only when recoverable."""
    candidates = []
    # In archive shorthand the institution immediately precedes the event year.
    # This rejects a title-only range such as "Chinese Mirrors 1900–1950".
    for m in re.finditer(r"\b(?:CMA|LACMA)\s*,?\s*(" + YEAR + r")\b", s, re.I):
        candidates.append((m.start(1), m[1], m[1], 0, 0))
    # 2/27-4/10/1983 gives the end year. Only compare the start month/day
    # if it is a same-year range, never substitute the end date for the start.
    for m in re.finditer(r"(?<!\d)(\d{1,2})/(\d{1,2})\s*[-–—]\s*(\d{1,2})/\d{1,2}/("+YEAR+r")\b",s):
        md=(int(m[1]),int(m[2])) if int(m[1])<=int(m[3]) else (0,0)
        candidates.append((m.start(),m[0],m[4],*md))
    for m in NUM_DATE.finditer(s):
        yyyy = m[3] if len(m[3]) == 4 else ""
        candidates.append((m.start(), m[0], yyyy, int(m[1]), int(m[2])))
    for m in MONTH_RE.finditer(s):
        # Only cross calendar tokens, never prose or a venue boundary.
        rest = re.match(r"(?:[\s\d,./–—-]|\b(?:to|through)\b|" + MONTH + r")*",
                        s[m.end():], re.I)[0]
        y = YEAR_RE.search(rest)
        if not y:
            continue
        end = m.end() + y.end()
        day = re.match(r"^\s*(\d{1,2})(?!\d)", rest)
        month = next(i for i, name in enumerate(MONTHS, 1) if m[0][:3].lower() == name[:3].lower())
        # Dec–Jan 1981 names the end year only. Do not assign it to December.
        later_month = MONTH_RE.search(rest[:y.start()])
        if later_month and MONTHS.index(next(n for n in MONTHS if n[:3].lower() == later_month[0][:3].lower())) + 1 < month:
            candidates.append((m.start(), s[m.start():end], y[0], 0, 0))
        else:
            candidates.append((m.start(), s[m.start():end], y[0], month, int(day[1]) if day else 0))
    # Standalone years require venue/date syntax, never a naked historical year in prose.
    for m in re.finditer(r"(?:^|[(,;:]\s*)(" + YEAR + r")(?=\s*(?:[-–—),:;.]|$)|\s+[A-Z])", s):
        candidates.append((m.start(1), m[1], m[1], 0, 0))
    for m in re.finditer(r"\b(?:spring|summer|autumn|fall|winter)\s+(" + YEAR + r")\b", s, re.I):
        candidates.append((m.start(), m[0], m[1], 0, 0))
    if not candidates:
        return "", "", 0, 0
    _, basis, year, month, day = min(candidates, key=lambda x: x[0])
    return basis, year, month, day


def tour_risk(s):
    if CONTINUATION.search(s) or TOUR_WORD.search(s):
        return True
    # A semicolon alone can precede a catalogue reference. Require dates AND a
    # venue on the subsequent leg, as well as a dated first leg.
    for m in re.finditer(r";|\)\s*[,;]\s*|\)\s+and\s+|\)\.\s+", s, re.I):
        after = s[m.end():]
        if not date_info(s[:m.start()])[0]:
            continue
        # A previously closed quote, caption or bibliographic reference is not a stop.
        next_clause = after.split(";")[0]
        if re.search(r"^\s*(?:pp?\.|repr\.|cat\.|exh\.\s*cat|#)", next_clause, re.I):
            continue
        basis = date_info(next_clause)[0]
        if basis and (venue_in(next_clause.split(basis)[0]) or venue_in(next_clause.split(basis)[-1])
                      or NUM_DATE.match(next_clause.lstrip()) and re.search(r"\bshowings\s*:", s, re.I)):
            return True
    return False


def extract(text, opening_date):
    """Extract first-mentioned venue and explicit body year, independent of source date."""
    s = " ".join((text or "").split())
    result = dict(title="", venue="", year="", status="empty", reason="正文为空", rule="empty",
                  date_conflict="unknown", tour_risk="no", year_basis="")
    if not s:
        return result
    title, venue, date_part, rule = get_fields(s)
    if re.fullmatch(r"\?+\s*(?:exhibition|show)?",title,re.I) or re.match(r"^During\b.+\bperiod$",title,re.I):
        title=""
    if rule=="title_then_venue":
        title=re.sub(r"^.{2,80}\b(?:society|council|committee)\s*,\s+","",title,flags=re.I)
    if rule=="venue_year_title":
        title=re.split(r",\s*\d{1,2}\s+"+MONTH,title,maxsplit=1,flags=re.I)[0].strip()
    tour = bool(CONTINUATION.search(s) or TOUR_WORD.search(s) or tour_risk(date_part))
    basis, year, month, day = date_info(date_part)
    month_tokens = [m[0][:3].lower() for m in MONTH_RE.finditer(basis)]
    months = [m[:3].lower() for m in MONTHS]
    end_year_only = len(month_tokens) >= 2 and months.index(month_tokens[0]) > months.index(month_tokens[-1])
    negative = NOTE.search(s)
    reason = []
    if re.search(r"(?:\b\d{3}\s+"+MONTH+r"|\b"+MONTH+r"\s+\d{3}\b)",s,re.I):
        reason.append("疑似日期中的日数异常")
    if end_year_only:
        reason.append("跨年日期仅明示结束年份，无法判断开幕年份")
    if negative:
        reason.append("原文注明未展出或仅展示复制品")
    if tour:
        reason.append("存在巡展或续站记载，正文只取首个明示场馆与日期")
    if CITATION.search(s) and rule != "title_then_venue":
        reason.append("含图录或期刊引文，展讯与书目信息需区分")
    if not title or not venue or not year:
        reason.append("缺少可确认的" + "、".join(k for k, v in (("展名", title), ("场馆", venue), ("正文年份", year)) if not v))
    ref = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?(?=$|T|\s)", opening_date or "")
    comparison = "unknown"
    if year and ref and not end_year_only:
        ry, rm, rd = (int(v or 0) for v in ref.groups())
        try:
            date(ry, rm or 1, rd or 1)
            date(int(year), month or 1, day or 1)
            mismatch = int(year) != ry or bool(month and rm and month != rm) or bool(day and rd and day != rd)
            comparison = "unknown" if tour and mismatch else "yes" if mismatch else "no"
            if comparison == "yes":
                reason.append("正文首个明确日期与来源开幕日期在可比较精度上不一致")
        except ValueError:
            reason.append("日期格式需复核")
    result.update(title=title, venue=venue, year=year, rule=rule, year_basis=basis,
                  date_conflict=comparison, tour_risk="yes" if tour else "no",
                  status="review" if reason else "candidate",
                  reason="。".join(reason) if reason else "已定位展名、首个场馆及正文明示年份")
    return result
