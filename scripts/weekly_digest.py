#!/usr/bin/env python3
"""
Weekly digest agent for the China Semiconductor Tracker
(live at https://fabs-china.pranaykotas.com).

Ported from the India tracker's weekly_digest.py. Architecture is identical:
  1. Python fetches search snippets via Bing + Google News RSS (free, no API key)
  2. Claude synthesizes the snippets against the live data/facilities.yml
     state into a structured digest (no search tools — cheap, bounded)
  3. Output is written as HTML for readable email delivery by the workflow

Key differences from the India version:
  - Queries run in CHINESE against Google News' zh-CN edition (the sources
    that actually cover fab construction on time: 集微网 reprints, 财联社,
    新浪/搜狐 finance, 东方财富, EET-China, 观察者网) plus a handful of
    English queries for the foreign-invested fabs and BIS designations.
  - Facility summary is built from the China YAML schema (name_en/name_zh,
    investment.total_rmb_100m, entity_list{...}, etc).

Run from the repo root:
    ANTHROPIC_API_KEY=... python scripts/weekly_digest.py
"""

import json
import os
import sys
import time
from datetime import date, datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote, quote_plus, urlparse

import re
import xml.etree.ElementTree as ET

import anthropic
import markdown
import requests
import yaml

# ---------------------------------------------------------------------------
# Search queries — (query, locale) pairs.
#   locale "zh" -> Google News zh-CN (ceid=CN:zh-Hans)
#   locale "en" -> Google News en-US
# ---------------------------------------------------------------------------
QUERIES = [
    # Domestic foundries, tracked company by company
    ("中芯国际 扩产 OR 晶圆厂 OR 投产", "zh"),
    ("中芯北方 OR 中芯南方 OR SN2 增资 OR 收购", "zh"),
    ("华虹 无锡 OR 12英寸 OR 华力", "zh"),
    ("晶合集成 四期 OR 扩产", "zh"),
    ("粤芯半导体", "zh"),
    ("芯联集成 碳化硅 OR 四期", "zh"),
    ("积塔半导体 临港", "zh"),
    ("华润微 重庆 OR 深圳 OR 功率半导体", "zh"),
    ("士兰微 碳化硅 OR 12英寸 OR 集华", "zh"),
    ("燕东微电子 OR 北电集成 28纳米", "zh"),
    ("万国半导体 重庆", "zh"),
    ("和舰 苏州 晶圆", "zh"),
    ("罕王微电子 OR 臻芯微", "zh"),
    ("芯恩 青岛", "zh"),
    # Memory
    ("长江存储", "zh"),
    ("长鑫存储 OR 长鑫科技 DRAM", "zh"),
    ("福建晋华", "zh"),
    ("武汉新芯 OR 新芯股份", "zh"),
    ("昇维旭 存储", "zh"),
    # OSAT / advanced packaging
    ("长电科技 封测 OR 临港", "zh"),
    ("通富微电 HBM OR 先进封装", "zh"),
    ("华天科技 先进封装", "zh"),
    ("盛合晶微 2.5D OR 先进封装", "zh"),
    # Compound semiconductors
    ("英诺赛科 氮化镓", "zh"),
    ("三安光电 碳化硅 OR 湖南三安", "zh"),
    ("安意法半导体 重庆", "zh"),
    ("长飞先进 碳化硅", "zh"),
    # Foreign-invested fabs in China
    ("台积电 南京 OR 上海 fab", "zh"),
    ("三星 西安 半导体", "zh"),
    ("SK海力士 无锡 OR 大连 OR 重庆", "zh"),
    ("德州仪器 成都 工厂", "zh"),
    ("三安集成 OR 泉州三安 化合物", "zh"),
    # Enumeration sources — the class of report that lists ALL fabs,
    # which is how the October 2026 completeness audit was actually done
    ("芯思想 OR icview 中国 晶圆厂 统计 OR 产能调查", "zh"),
    ("site:icviews.cn 晶圆厂 OR 产线 OR 投产", "zh"),
    ("集微咨询 OR JW 中国晶圆厂 产能 排名", "zh"),
    ("SEMI 晶圆厂 报告 中国大陆", "zh"),
    ("site:semi.org.cn 晶圆厂 OR 产线 OR 通线", "zh"),
    ("中国半导体行业协会 集成电路 制造 数据", "zh"),
    # Science and Technology Daily (科技日报), the Ministry of Science and
    # Technology's paper: the official line on equipment and lithography
    # progress, useful for checking claims that circulate on social media
    ("site:stdaily.com 光刻机 OR 晶圆 OR 芯片 OR 半导体", "zh"),
    # Catch-all: new fab projects this tracker may not have yet
    ("晶圆厂 开工 OR 通线 OR 投产 项目", "zh"),
    ("12英寸 生产线 启动 投资", "zh"),
    ("碳化硅 产线 通线 OR 投产", "zh"),
    ("先进封装 基地 开工 OR 投产", "zh"),
    # English: designations + cross-checks on the big stories
    ("SMIC fab construction China", "en"),
    ("YMTC OR CXMT NAND DRAM expansion", "en"),
    ("China semiconductor Entity List", "en"),
    ("Federal Register Entity List additions China", "en"),
    # Listings and filings: the strongest sources for design-firm facts
    ("科创板 IPO 受理 OR 过会 OR 注册生效 芯片", "zh"),
    ("港交所 递表 OR 招股 芯片 OR GPU OR 半导体", "zh"),
    ("site:stcn.com 芯片 OR 半导体 年报 OR 招股书", "zh"),
]

# Legal-entity suffixes stripped from company_zh to get a searchable short
# name: "芯恩（青岛）集成电路有限公司" -> "芯恩"
ZH_SUFFIXES = [
    "股份有限公司", "有限责任公司", "有限公司", "集成电路制造", "集成电路",
    "半导体制造", "半导体技术", "半导体科技", "半导体", "微电子", "科技", "技术",
    "电子", "制造", "集团",
]


# Place-name prefixes on legal names ("江苏长电" -> "长电")
ZH_PLACE_PREFIXES = [
    "福建省", "厦门市", "深圳市", "江苏", "天水", "杭州", "北京", "安徽",
    "陕西", "上海", "重庆", "武汉", "深圳", "厦门", "福州", "珠海市", "珠海",
    "南京", "长沙", "苏州",
]

# Legal names that differ from the short-form the press actually uses
ZH_ALIASES = {
    "台湾积体电路": "台积电", "联华": "联电", "电子芯业时代": "芯业时代",
    "壁仞智能": "壁仞科技", "摩尔线程智能": "摩尔线程",
    "地平线机器人技术研发": "地平线机器人",
    "瑞芯": "瑞芯微", "景嘉": "景嘉微", "卓胜": "卓胜微", "纳芯": "纳芯微",
    "复旦": "复旦微", "安路信息": "安路科技", "紫光国芯": "紫光国微",
    "飞腾信息": "飞腾", "国民": "国民技术", "乐鑫信息": "乐鑫",
    "思瑞浦微": "思瑞浦",
}


def short_zh_name(name: str) -> str:
    """Shorten a Chinese legal name to the brand used in news headlines."""
    name = name.split("；")[0]
    name = re.sub(r"[（(].*?[）)]", "", name)  # drop (城市) / (华虹五厂) etc.
    for _ in range(3):  # suffixes can stack: 集成电路 + 股份有限公司
        for suffix in sorted(ZH_SUFFIXES, key=len, reverse=True):
            if name.endswith(suffix) and len(name) > len(suffix) + 1:
                name = name[: -len(suffix)]
    for prefix in ZH_PLACE_PREFIXES:
        if name.startswith(prefix) and len(name) > len(prefix) + 1:
            name = name[len(prefix):]
            break
    name = name.strip()
    return ZH_ALIASES.get(name, name)


def build_auto_queries(facilities: list[dict], curated: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """
    One query per tracked company not already covered by a curated query, so
    a facility added to the YAML is searched from its first Monday onward
    without anyone editing QUERIES by hand. Cancelled projects are skipped.
    """
    curated_text = " ".join(q for q, _ in curated)
    seen, auto = set(), []
    for f in facilities:
        if f.get("status") == "Cancelled" or not f.get("company_zh"):
            continue
        short = short_zh_name(f["company_zh"])
        # Covered already if a curated query names it (match on the first
        # 4 characters, since curated queries use headline short-forms)
        if len(short) < 2 or short in seen or short[:4] in curated_text:
            continue
        seen.add(short)
        auto.append((f"{short} 晶圆 OR 产线 OR 投产 OR 扩产", "zh"))
    return auto


def build_design_queries(firms: list[dict], curated: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """
    One query per tracked design firm, so a firm added to data/design.yml is
    swept from the next run onward. Skips names already named in curated
    queries. Legal suffixes are stripped to the headline short name
    (海思技术有限公司 -> 海思, 兆易创新科技集团股份有限公司 -> 兆易创新).
    """
    curated_text = " ".join(q for q, _ in curated)
    seen, auto = set(), []
    for f in firms:
        name_zh = f.get("name_zh")
        if not name_zh:
            continue
        short = short_zh_name(name_zh)
        if len(short) < 2 or short in seen or short[:4] in curated_text:
            continue
        seen.add(short)
        auto.append((f"{short} 芯片 OR 财报 OR 上市 OR 发布 OR 流片", "zh"))
    return auto


def build_designations_summary() -> str:
    """
    Current US designations for design and equipment/materials firms, so the
    digest can flag Entity List / 1260H changes beyond the fabs too.
    """
    lines = []
    for path, key in (("data/design.yml", "design_firms"), ("data/materials.yml", "materials_firms")):
        try:
            entries = load_yaml(path).get(key, [])
        except FileNotFoundError:
            continue
        for e in entries:
            el = e.get("entity_list") or {}
            status = f"{el.get('list')} since {el.get('date_added')}" if el.get("status") else "not designated"
            lines.append(f"- {e.get('name_en')} ({e.get('name_zh') or ''}): {status}")
    return "\n".join(lines)


SYNTHESIS_PROMPT = """\
You are the editor of the China Semiconductor Tracker weekly digest
(live at https://fabs-china.pranaykotas.com, maintained by Pranay
Kotasthane, Takshashila Institution).

## Current state of tracked facilities

```yaml
{facilities_summary}
```

## All tracked facility names (every facility must appear in the digest)

{facility_names}

## Current US designations of tracked design and equipment/materials firms

{designations_summary}

## Tracked design firms (data/design.yml)

{design_names}

## Search results from the past fortnight

{search_results}

## Your task

Compare the search results against the current YAML state and write the
weekly digest. Only include updates that represent a CHANGE from what is
already in the YAML. Before flagging anything, check the facility's FULL
milestones[] list above (not just the most recent entry) — outlets
frequently re-report an old groundbreaking, line-out (通线), or
inauguration days or weeks later with a fresh publish date. If the event,
investment figure, or partner in a result already appears anywhere in that
facility's milestones/investment/partners, it is NOT an update — put it
under "Confirmed: no news", not "Likely updates needed".

Chinese-language snippets may name facilities by company short-name (e.g.
中芯西青 = SMIC Tianjin, 长存 = YMTC, 长鑫 = CXMT, 华力 = HLMC, 新芯 = XMC) —
map them to the right facility before deciding whether it is new.

Every facility listed above must appear in exactly one section of the digest.

Use exactly this format:

---

### Likely updates needed

For each high-confidence update (clear source URL, clear change from YAML state):

**[Facility name]**
- What changed: 1-2 sentences
- Source: [URL] (date)
- Suggested YAML edit:
  ```yaml
  <show only the changed fields, and ALWAYS include sources[] and milestones[] entries>
  ```

### Possibly relevant (lower confidence)

Short bullets for items with weaker sources or unclear relevance. Include source URL.

### New facilities / expansions not yet tracked

Announcements for facilities NOT currently in the YAML. If a big named
expansion phase of an existing site (e.g. a new 期 phase) is reported and
the tracker splits phases into separate entries, flag it here.

### Designation changes (design and equipment/materials firms)

Only if a search result reports a NEW Entity List or 1260H designation (or a
removal) for a firm listed under "Current US designations" above, or for an
untracked Chinese chip firm. Cite the Federal Register or BIS/DoD source if
the results include it. Write "None this week." if there are none.

### Design firm updates

For firms in the tracked design list: earnings (季报/年报/中报), IPO or
listing progress (受理/过会/注册/上市, HK A+H), placement/acquisition closing,
first shipments of new chips, funding rounds. 1-2 sentences per firm with
source URL + date, plus a suggested YAML edit against data/design.yml using
its fields: narrative.significance, what_it_designs, node_sophistication,
design_scope, entity_list.{{status,date_added,list}}, sources[].{{url,
title,date}}. Skip routine stock-price moves with no underlying news. Do NOT
list design firms with no news — silence is fine here (unlike facilities).

### Confirmed: no news

List every facility from "All tracked facility names" that does not appear
in any section above. Every facility must be accounted for — do not leave
any out.

---

Rules:
- Every claim must cite a URL from the search results above. No invented sources.
- Do not infer updates that aren't in the results.
- A search snippet alone is weak evidence for a STATUS change: if a result
  suggests SMIC/ YMTC/ CXMT etc. reached a new node or was (de)listed, mark
  it "Possibly relevant" and say it needs verification against a primary
  source, not "Likely updates needed", unless the snippet is from the
  company's own disclosure (年报/公告/上交所/深交所 filing).
- YAML schema: id, name_en, name_zh, company_en, partners[],
  location{{city,province}}, type (Fab|Memory|Assembly & Packaging|Compound
  Semiconductor|Research Fab), category (State-Backed|Private|JV|
  Foreign-Invested), capability, investment.{{total_rmb_100m,
  total_usd_million,source}}, status (Announced|Approved|Under Construction|
  Operational|On Hold|Cancelled), entity_list.{{status,date_added,list}},
  milestones[].date+event, dates.{{announced,approved,construction_start,
  original_expected_completion,date_completion}},
  sources[].{{url,title,date}}
- Every "Suggested YAML edit" MUST include both:
  1. A milestones[] entry for the new event (if applicable)
  2. A sources[] entry with the article URL, title, and date — like this:
     milestones:
       - date: "YYYY-MM-DD"
         event: "Description of what happened"
     sources:
       - url: <copy the URL exactly as given in the search results; Google News links are resolved to publisher URLs after you write>
         title: <article headline>
         date: "YYYY-MM-DD"
- Today's date: {today}
"""

HTML_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{ font-family: Arial, Helvetica, sans-serif; max-width: 680px; margin: 0 auto;
          padding: 20px; color: #222; line-height: 1.5; }}
  h2   {{ color: #620d3c; border-bottom: 2px solid #620d3c; padding-bottom: 6px; }}
  h3   {{ color: #620d3c; border-bottom: 1px solid #ddd; padding-bottom: 4px; margin-top: 28px; }}
  code {{ background: #f4f4f4; padding: 2px 5px; border-radius: 3px; font-size: 0.88em; }}
  pre  {{ background: #f4f4f4; padding: 12px; border-radius: 6px; overflow-x: auto;
          font-size: 0.85em; border-left: 3px solid #f1a222; }}
  pre code {{ background: none; padding: 0; }}
  a    {{ color: #1565C0; }}
  hr   {{ border: none; border-top: 1px solid #eee; margin: 24px 0; }}
  ul   {{ padding-left: 20px; }}
  li   {{ margin-bottom: 6px; }}
  strong {{ color: #111; }}
  p    {{ margin: 8px 0; }}
</style>
</head>
<body>
<h2>{subject}</h2>
{content}
</body>
</html>"""

LOCALE_PARAMS = {
    "zh": "hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
    "en": "hl=en-US&gl=US&ceid=US:en",
}


def load_yaml(path: str) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def build_facilities_summary(facilities_yaml: str) -> str:
    """Extract only the comparison-relevant fields from the full YAML."""
    data = yaml.safe_load(facilities_yaml)
    summary = []
    for f in data.get("facilities", []):
        milestones = f.get("milestones") or []
        # Send the FULL milestone history, not just the last one — otherwise
        # the synthesis step can't tell an already-logged event apart from
        # genuine news and re-flags recycled articles as "new" updates.
        milestone_log = [
            f"{m.get('date', '')} — {m.get('event', '')}" for m in milestones
        ]
        dates = f.get("dates") or {}
        investment = f.get("investment") or {}
        entity = f.get("entity_list") or {}
        summary.append({
            "id": f.get("id"),
            "name_en": f.get("name_en"),
            "name_zh": f.get("name_zh"),
            "company_en": f.get("company_en"),
            "type": f.get("type"),
            "status": f.get("status"),
            "capability": f.get("capability"),
            "investment_rmb_100m": investment.get("total_rmb_100m"),
            "investment_usd_m": investment.get("total_usd_million"),
            "partners": f.get("partners") or [],
            "entity_list": f"{entity.get('status')} ({entity.get('date_added')}, {entity.get('list')})",
            "original_expected_completion": dates.get("original_expected_completion", ""),
            "date_completion": dates.get("date_completion", ""),
            "milestones": milestone_log,
        })
    return yaml.dump(summary, allow_unicode=True, sort_keys=False)


GN_UA = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}


def decode_google_news_url(url: str) -> str | None:
    """
    Decode the current (2024+) Google News link format. The article id no longer
    embeds the URL, so: fetch the article page for its signature and timestamp,
    then ask Google's batchexecute endpoint for the publisher URL.
    Returns None if anything fails.
    """
    # Primary: googlenewsdecoder (pinned in weekly-digest.yml, as in the India
    # tracker); maintained upstream when Google changes the format again.
    try:
        from googlenewsdecoder import gnewsdecoder
        result = gnewsdecoder(url, interval=1)
        if result.get("success") and str(result.get("decoded_url", "")).startswith("http"):
            return result["decoded_url"]
    except Exception:
        pass
    # Fallback: same mechanism, done directly
    m = re.search(r"news\.google\.com/(?:rss/)?articles/([^?&/]+)", url)
    if not m:
        return None
    aid = m.group(1)
    try:
        page = requests.get(f"https://news.google.com/articles/{aid}", headers=GN_UA, timeout=10).text
        sig = re.search(r'data-n-a-sg="([^"]+)"', page)
        ts = re.search(r'data-n-a-ts="([^"]+)"', page)
        if not (sig and ts):
            return None
        inner = (
            '["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
            '"X","X",1,[1,1,1],1,1,null,0,0,null,0],"%s",%s,"%s"]' % (aid, ts.group(1), sig.group(1))
        )
        body = "f.req=" + quote(json.dumps([[["Fbv4je", inner, None, "generic"]]]))
        r = requests.post(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            data=body, timeout=10,
            headers={**GN_UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
        )
        payload = json.loads(r.text.split("\n\n", 1)[1])[0][2]
        decoded = json.loads(payload)[1]
        return decoded if decoded.startswith("http") else None
    except Exception:
        return None


BING_MARKETS = {"zh": "zh-HK", "en": "en-US"}  # zh-CN redirects to cn.bing.com (no RSS)


def _rss_items(url: str) -> list:
    """GET an RSS feed and return its <item> elements; retry non-XML replies."""
    for attempt in range(3):
        try:
            resp = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            return ET.fromstring(resp.content).findall(".//item")
        except (requests.RequestException, ET.ParseError):
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"RSS fetch failed after 3 attempts: {url[:80]}")


def _anchor_terms(query: str) -> list[str]:
    """
    First term group of a query: "中芯北方 OR 中芯南方 OR SN2 增资" -> [中芯北方, 中芯南方, SN2].
    Bing matches OR queries loosely, so its headlines must contain one of these.
    """
    tokens = [t.strip('"()') for t in query.split() if ":" not in t]
    group = tokens[:1]
    i = 1
    while i + 1 < len(tokens) and tokens[i] == "OR":
        group.append(tokens[i + 1])
        i += 2
    return [g.lower() for g in group if g and g != "OR"]


def _bing_items(query: str, locale: str) -> list[tuple[datetime, str, str]]:
    """Bing News RSS, newest first. Links carry the publisher URL in ?url=."""
    anchors = _anchor_terms(query)
    # Bing handles OR loosely; ask it for the firm/topic terms only, newest first
    bing_q = " OR ".join(f'"{t}"' for t in anchors) if anchors else query
    url = (
        f"https://www.bing.com/news/search?q={quote_plus(bing_q)}&format=rss"
        f"&setmkt={BING_MARKETS[locale]}&qft=sortbydate%3d%221%22"
    )
    out = []
    for item in _rss_items(url):
        link = item.findtext("link") or ""
        real = parse_qs(urlparse(link).query).get("url", [link])[0]
        title = (item.findtext("title") or "").strip()
        if anchors and not any(t in title.lower() for t in anchors):
            continue  # off-topic match
        out.append((parsedate_to_datetime(item.findtext("pubDate")), (item.findtext("title") or "").strip(), real))
    return out


def _google_items(query: str, locale: str) -> list[tuple[datetime, str, str]]:
    """Google News RSS. when:15d restricts to recent items (default is relevance-ranked)."""
    q = query if "when:" in query else f"{query} when:15d"
    url = f"https://news.google.com/rss/search?q={quote_plus(q)}&{LOCALE_PARAMS[locale]}"
    out = []
    for item in _rss_items(url):
        out.append((parsedate_to_datetime(item.findtext("pubDate")), (item.findtext("title") or "").strip(),
                    (item.findtext("link") or "").strip()))
    return out


# Daily trading chatter: no information about fabs, firms or policy
MARKET_NOISE = re.compile(
    r"主力资金|资金净流|融资融券|融资买入|融券|换手率|ETF|涨停|跌停|盘中|收盘|龙虎榜|股价|市值|"
    r"大宗交易|北向资金|目标价|评级"
)


def fetch_snippets(queries: list[tuple[str, str]], max_results: int = 5) -> str:
    """
    Fetch news for each query from Bing News and Google News RSS (both free,
    no key), keep items from the past 15 days, drop duplicate headlines.
    Google items come first (better topical matching); Bing adds recent
    items with direct publisher URLs. Google links are resolved later, only
    for items the digest cites. Stock-trading chatter is dropped.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=15)
    lines = []

    for query, locale in queries:
        lines.append(f"\n### Query: {query} [{locale}]")
        items, errors = [], []
        for source in (_google_items, _bing_items):
            try:
                items += source(query, locale)
            except Exception as e:
                errors.append(f"{source.__name__}: {e}")
        seen, found = set(), 0
        for pub, title, link in items:
            key = re.sub(r"\W+", "", title.split(" - ")[0])[:30]
            if pub < cutoff or key in seen or MARKET_NOISE.search(title):
                continue
            seen.add(key)
            lines.append(f"  - {title} ({pub.strftime('%Y-%m-%d')})")
            lines.append(f"    URL: {link}")
            found += 1
            if found >= max_results:
                break
        if found == 0:
            lines.append("  (no results in past 15 days)" + (f" [errors: {'; '.join(errors)}]" if errors else ""))
        time.sleep(0.5)

    return "\n".join(lines)

def to_html(subject: str, digest_md: str) -> str:
    """Convert markdown digest to a styled HTML email body."""
    content = markdown.markdown(
        digest_md,
        extensions=["fenced_code"],
    )
    return HTML_TEMPLATE.format(subject=subject, content=content)


def generate_digest(facilities_yaml: str, today: str) -> str:
    data = yaml.safe_load(facilities_yaml)
    try:
        design_firms = load_yaml("data/design.yml").get("design_firms", [])
    except FileNotFoundError:
        design_firms = []
    auto_queries = build_auto_queries(data.get("facilities", []), QUERIES)
    design_queries = build_design_queries(design_firms, QUERIES)
    queries = QUERIES + auto_queries + design_queries
    print(f"  Fetching search snippets via Bing + Google News RSS ({len(QUERIES)} curated + {len(auto_queries)} facility + {len(design_queries)} design queries)...")
    search_results = fetch_snippets(queries)

    facilities_summary = build_facilities_summary(facilities_yaml)

    facility_names = [f.get("name_en", "") for f in data.get("facilities", [])]
    names_list = "\n".join(f"- {name}" for name in facility_names)

    design_lines = [
        f"- {f.get('name_en')} ({short_zh_name(f.get('name_zh') or '')} / {f.get('name_zh') or ''}): "
        f"{f.get('category')}, entity list: {(f.get('entity_list') or {}).get('status')}"
        for f in design_firms
    ]

    prompt = SYNTHESIS_PROMPT.format(
        facilities_summary=facilities_summary,
        facility_names=names_list,
        design_names="\n".join(design_lines),
        search_results=search_results,
        designations_summary=build_designations_summary(),
        today=today,
    )

    print(f"  Sending to Claude for synthesis (~{len(prompt.split()):,} words)...")
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    # Streamed so a long digest (every facility must be listed) doesn't hit
    # the HTTP timeout. fallbacks="default" re-runs the request on Anthropic's
    # recommended fallback model if a safety classifier declines it.
    with client.beta.messages.stream(
        model="claude-sonnet-5-5",
        # Thinking shares this budget. With ~15k words of snippets, effort "high"
        # (the default) spent all 32k tokens thinking and wrote no digest.
        max_tokens=64000,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        response = stream.get_final_message()

    if response.stop_reason == "refusal":
        return "The model declined to generate this week's digest. Re-run the workflow manually."
    if response.stop_reason == "max_tokens":
        print("  WARNING: digest hit max_tokens and may be cut off.", file=sys.stderr)

    text_blocks = [b.text for b in response.content if b.type == "text" and b.text]
    if text_blocks:
        return text_blocks[-1]
    u = response.usage
    print(f"  No text returned: stop_reason={response.stop_reason}, "
          f"input_tokens={u.input_tokens}, output_tokens={u.output_tokens}", file=sys.stderr)
    return (f"No digest generated (stop reason: {response.stop_reason}; "
            f"{u.output_tokens} output tokens). Re-run the workflow; if it repeats, "
            "the search results are too long for the token budget.")


def resolve_digest_links(text: str) -> str:
    """
    Replace the Google News links the digest cites with publisher URLs.
    Paced, with one back-off retry on rate limiting; unresolved links are kept
    and flagged so they are not merged as sources by mistake.
    """
    links = sorted(set(re.findall(r"https://news\.google\.com/rss/articles/[^\s)\]>\"']+", text)))
    unresolved = 0
    for link in links:
        real = decode_google_news_url(link)
        if real is None:
            time.sleep(30)  # back off once if Google is throttling
            real = decode_google_news_url(link)
        if real:
            text = text.replace(link, real)
        else:
            unresolved += 1
        time.sleep(2)
    print(f"Resolved {len(links) - unresolved} of {len(links)} Google News links.")
    if unresolved:
        text += (f"\n\n*{unresolved} Google News link(s) could not be resolved to the publisher's page; "
                 "open them before using them as sources.*")
    return text


# ---------------------------------------------------------------------------
# Source quality: deterministic (no LLM) list of entries that still rest on
# weak sources or have gone stale, so they get re-sourced deliberately.
# ---------------------------------------------------------------------------
WEAK_SOURCE_PATTERNS = [
    "wikipedia.org", "baike.baidu.com", "zhihu.com", "163.com/dy/", "sohu.com/a/",
    "k.sina.com.cn", "k.sina.cn", "toutiao.com", "baijiahao.baidu.com",
    "androidauthority.com", "medium.com", "reddit.com",
]
STALE_DAYS = 270


def build_source_quality() -> str:
    files = [("data/facilities.yml", "facilities", "name_en"),
             ("data/design.yml", "design_firms", "name_en"),
             ("data/materials.yml", "materials_firms", "name_en")]
    weak_only, has_weak, stale = [], [], []
    cutoff = date.today() - timedelta(days=STALE_DAYS)
    for path, key, name_key in files:
        try:
            entries = load_yaml(path).get(key) or []
        except FileNotFoundError:
            continue
        for e in entries:
            label = f"{e.get(name_key)} (`{e.get('id')}`)"
            srcs = e.get("sources") or []
            weak = [s for s in srcs if any(p in (s.get("url") or "") for p in WEAK_SOURCE_PATTERNS)]
            if srcs and len(weak) == len(srcs):
                weak_only.append(label)
            elif weak:
                has_weak.append(f"{label}: {len(weak)} of {len(srcs)}")
            dates = []
            for s in srcs:
                try:
                    dates.append(date.fromisoformat(str(s.get("date"))[:10]))
                except ValueError:
                    pass
            # Cancelled projects are expected to have old sources
            if dates and max(dates) < cutoff and e.get("status") != "Cancelled":
                stale.append(f"{label}: newest source {max(dates).isoformat()}")
    lines = ["### Source quality (automatic check)", ""]
    lines.append(f"**Only weak sources** (Wikipedia, Baidu Baike, Zhihu, self-media reposts): {len(weak_only)}")
    lines += [f"- {x}" for x in weak_only] or ["- None"]
    lines += ["", f"**Some weak sources to replace with filings or press**: {len(has_weak)}"]
    lines += [f"- {x}" for x in has_weak] or ["- None"]
    lines += ["", f"**No source newer than {STALE_DAYS} days**: {len(stale)}"]
    lines += [f"- {x}" for x in stale] or ["- None"]
    return "\n".join(lines)


def main():
    try:
        with open("data/facilities.yml") as f:
            facilities_yaml = f.read()
    except FileNotFoundError:
        print("ERROR: data/facilities.yml not found. Run from repo root.", file=sys.stderr)
        sys.exit(1)

    today = date.today().isoformat()
    subject = f"[China Semi Tracker] Biweekly digest — {today}"

    print(f"Generating weekly digest for {today}...")
    digest = generate_digest(facilities_yaml, today)
    digest = resolve_digest_links(digest)
    digest += "\n\n---\n\n" + build_source_quality()

    os.makedirs("data", exist_ok=True)

    # Plain text file: subject on line 1 (workflow extracts it for email header)
    with open("data/digest.txt", "w") as f:
        f.write(subject + "\n")

    # HTML file: full styled email body
    with open("data/digest.html", "w") as f:
        f.write(to_html(subject, digest))

    print(f"Done. Written to data/digest.html ({len(digest):,} chars)")


if __name__ == "__main__":
    main()
