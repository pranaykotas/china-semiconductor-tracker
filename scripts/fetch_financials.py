#!/usr/bin/env python3
"""
Fetch headline financials for listed firms and write data/financials.yml.

For every firm in data/design.yml and data/materials.yml with a `ticker`
(e.g. "688256.SH", "300782.SZ", "9660.HK"), this pulls, for FY2023-FY2025 and
the latest interim period plus the same period a year earlier:

  revenue, net profit attributable to shareholders, R&D expense, gross margin

Figures come from Eastmoney's F10 data service, which transcribes the
exchange filings. Each period cites the filing itself: the annual / interim /
quarterly report PDF on cninfo (A shares) or HKEXnews (H shares). A period is
dropped if its filing cannot be found, so every number on the site points to
a primary document.

Usage:
  python3 scripts/fetch_financials.py            # all firms with a ticker
  python3 scripts/fetch_financials.py cambricon  # selected ids

data/financials.yml is generated: re-run this script rather than editing it.
"""

import json
import re
import sys
import time
from datetime import date

import requests
import yaml

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
FY_YEARS = [2023, 2024, 2025]
OUT = "data/financials.yml"


def get_json(url, method="get", **kw):
    """HTTP with two retries; returns parsed JSON."""
    for attempt in range(3):
        try:
            r = requests.request(method, url, headers=UA, timeout=15, **kw)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def mn(x):
    """Yuan -> millions, 1 decimal (None stays None)."""
    return None if x is None else round(float(x) / 1e6, 1)


# ---------------------------------------------------------------------------
# A shares (SSE / SZSE / BSE): figures from Eastmoney, filings from cninfo
# ---------------------------------------------------------------------------

def a_share_figures(code, exch, ends):
    """{period_end: {...}} for the given report dates (YYYY-MM-DD)."""
    em = f"{exch}{code}"
    out = {}
    # Main indicators: revenue, attributable profit, gross margin (report-period basis)
    # type=0: recent report periods (last ~9 quarters); type=1: annual series
    ind = []
    for t in ("0", "1"):
        ind += get_json("https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/ZYZBAjaxNew",
                        params={"type": t, "code": em}).get("data") or []
    for r in ind:
        end = r["REPORT_DATE"][:10]
        if end in ends:
            out[end] = {"revenue": mn(r.get("TOTALOPERATEREVE")), "net_profit": mn(r.get("PARENTNETPROFIT")),
                        "gross_margin": None if r.get("XSMLL") is None else round(r["XSMLL"], 1),
                        "currency": r.get("CURRENCY") or "CNY"}
    # Income statement: expensed R&D (capitalised development costs are not included)
    lrb = get_json("https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/lrbAjaxNew",
                   params={"companyType": "4", "reportDateType": "0", "reportType": "1",
                           "dates": ",".join(ends), "code": em}).get("data") or []
    for r in lrb:
        end = r["REPORT_DATE"][:10]
        if end in out:
            out[end]["rd_expense"] = mn(r.get("RESEARCH_EXPENSE"))
    return out


def cninfo_filings(code, exch):
    """{(year, kind): {url, title, date}} for annual / half-year / Q3 reports."""
    org = get_json("http://www.cninfo.com.cn/new/information/topSearch/query", method="post",
                   data={"keyWord": code, "maxNum": 5})
    org_id = next(o["orgId"] for o in org if o["code"] == code)
    column = "sse" if exch == "SH" else "szse"
    res = {}
    for page in (1, 2):
        q = get_json("http://www.cninfo.com.cn/new/hisAnnouncement/query", method="post", data={
            "stock": f"{code},{org_id}", "tabName": "fulltext", "pageSize": 30, "pageNum": page,
            "column": column, "category": "category_ndbg_szsh;category_bndbg_szsh;category_sjdbg_szsh",
            "seDate": "2023-10-01~" + date.today().isoformat(), "isHLtitle": "true"})
        for a in q.get("announcements") or []:
            t = a["announcementTitle"].replace("<em>", "").replace("</em>", "")
            if any(w in t for w in ("摘要", "英文", "取消", "提示")):
                continue
            # "2025年年度报告", "2024年度报告", "2025年度报告全文", "2025年半年度报告", "2025年第三季度报告"
            m = re.search(r"(20\d\d)\s*年\s*(半年度|年度|度|第?三季度)报告", t)
            if m:
                kind = {"半年度": "H1", "年度": "FY", "度": "FY"}.get(m.group(2), "9M")
                if True:
                    key = (int(m.group(1)), kind)
                    filed = time.strftime("%Y-%m-%d", time.localtime(a["announcementTime"] / 1000))
                    # keep the latest version (更正后 / 修订版 supersede the original)
                    if key not in res or filed > res[key]["date"]:
                        res[key] = {"url": "https://static.cninfo.com.cn/" + a["adjunctUrl"],
                                    "title": t + " (cninfo)", "date": filed}
        if not q.get("hasMore"):
            break
    # IPO prospectus: the only filing for pre-listing years
    q = get_json("http://www.cninfo.com.cn/new/hisAnnouncement/query", method="post", data={
        "stock": f"{code},{org_id}", "tabName": "fulltext", "pageSize": 30, "pageNum": 1,
        "column": column, "searchkey": "招股说明书", "seDate": "2018-01-01~" + date.today().isoformat(),
        "isHLtitle": "true"})
    for a in q.get("announcements") or []:
        t = a["announcementTitle"].replace("<em>", "").replace("</em>", "")
        if t.endswith("招股说明书") and "意向" not in t:
            filed = time.strftime("%Y-%m-%d", time.localtime(a["announcementTime"] / 1000))
            res["prospectus"] = {"url": "https://static.cninfo.com.cn/" + a["adjunctUrl"],
                                 "title": t + " (cninfo)", "date": filed}
            break
    return res


# ---------------------------------------------------------------------------
# H shares (HKEX): figures from Eastmoney, filings from HKEXnews
# ---------------------------------------------------------------------------

HK_ITEMS = {"营业额": "revenue", "毛利": "gross_profit", "研发费用": "rd_expense", "股东应占溢利": "net_profit"}


def hk_figures(code):
    secu = f"{int(code):05d}.HK"
    d = get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
        "reportName": "RPT_HKF10_FN_INCOME", "columns": "ALL", "filter": f'(SECUCODE="{secu}")',
        "pageNumber": 1, "pageSize": 500})
    out = {}
    for r in (d.get("result") or {}).get("data") or []:
        end = r["REPORT_DATE"][:10]
        f = out.setdefault(end, {"currency": {"人民币": "CNY", "港币": "HKD", "美元": "USD"}.get(r.get("CURRENCY"), r.get("CURRENCY")),
                                 "date_type": r.get("DATE_TYPE_CODE"), "start": (r.get("START_DATE") or "")[:10]})
        name = r.get("STD_ITEM_NAME") or r.get("ITEM_NAME")
        if name in HK_ITEMS:
            f[HK_ITEMS[name]] = mn(r.get("AMOUNT"))
    for f in out.values():
        gp, rev = f.pop("gross_profit", None), f.get("revenue")
        f["gross_margin"] = round(gp / rev * 100, 1) if gp is not None and rev else None
    return out


def hkex_filings(code):
    t = requests.get("https://www1.hkexnews.hk/search/prefix.do", headers=UA, timeout=15, params={
        "callback": "cb", "lang": "EN", "type": "A", "name": f"{int(code):05d}", "market": "SEHK"}).text
    sid = json.loads(t[t.index("(") + 1:t.rindex(")")])["stockInfo"][0]["stockId"]
    d = get_json("https://www1.hkexnews.hk/search/titleSearchServlet.do", params={
        "sortDir": "0", "sortByOptions": "DateTime", "category": "0", "market": "SEHK", "stockId": sid,
        "documentType": "-1", "fromDate": "20240101", "toDate": date.today().strftime("%Y%m%d"),
        "title": "", "searchType": "1", "t1code": "40000", "t2Gcode": "-2", "t2code": "-2",
        "rowRange": "100", "lang": "E"})
    res = {}
    for x in json.loads(d["result"]):
        title = x["TITLE"].strip()
        dd, mm, yy = x["DATE_TIME"][:10].split("/")
        doc = {"url": "https://www1.hkexnews.hk" + x["FILE_LINK"], "title": title + " (HKEXnews)",
               "date": f"{yy}-{mm}-{dd}"}
        low = title.lower()
        yr = next((int(w) for w in low.replace("/", " ").split() if w.isdigit() and len(w) == 4), None)
        if yr is None:
            continue
        if "annual report" in low:
            res.setdefault((yr, "FY"), doc)
        elif "interim report" in low:
            res.setdefault((yr, "H1"), doc)
    # IPO prospectus ("GLOBAL OFFERING", listing documents) for pre-listing years
    d = get_json("https://www1.hkexnews.hk/search/titleSearchServlet.do", params={
        "sortDir": "0", "sortByOptions": "DateTime", "category": "0", "market": "SEHK", "stockId": sid,
        "documentType": "-1", "fromDate": "20180101", "toDate": date.today().strftime("%Y%m%d"),
        "title": "", "searchType": "1", "t1code": "30000", "t2Gcode": "-2", "t2code": "-2",
        "rowRange": "100", "lang": "E"})
    for x in json.loads(d["result"]):
        if x["TITLE"].strip().upper() == "GLOBAL OFFERING":
            dd, mm, yy = x["DATE_TIME"][:10].split("/")
            res["prospectus"] = {"url": "https://www1.hkexnews.hk" + x["FILE_LINK"],
                                 "title": "Prospectus: Global Offering (HKEXnews)", "date": f"{yy}-{mm}-{dd}"}
            break
    return res


# ---------------------------------------------------------------------------

def periods_for(ticker):
    code, exch = ticker.split(".")
    today = date.today()
    if exch == "HK":
        figs, docs = hk_figures(code), hkex_filings(code)
        interim_kind, interim_md = "H1", "06-30"
    else:
        # latest interim already published: Q3 from November, else H1 from September
        interim_kind, interim_md = ("9M", "09-30") if today.month >= 11 else ("H1", "06-30")
        y = today.year if today.month >= 9 else today.year - 1
        ends = [f"{yr}-12-31" for yr in FY_YEARS] + [f"{y}-{interim_md}", f"{y - 1}-{interim_md}"]
        figs, docs = a_share_figures(code, exch, ends), cninfo_filings(code, exch)

    wanted = [(yr, "FY", f"{yr}-12-31") for yr in FY_YEARS]
    interim_years = sorted({int(e[:4]) for e in figs if e.endswith(interim_md)}, reverse=True)[:2]
    wanted += [(yr, interim_kind, f"{yr}-{interim_md}") for yr in sorted(interim_years)]

    periods, skipped = [], []
    for yr, kind, end in wanted:
        f, doc = figs.get(end), docs.get((yr, kind))
        prosp = docs.get("prospectus")
        if not doc and prosp and end < prosp["date"]:
            doc = prosp  # pre-listing period: figures come from the IPO prospectus
        if not f or f.get("revenue") is None:
            continue
        if not doc:
            skipped.append(f"{kind}{yr} (no filing found)")
            continue
        periods.append({
            "period": f"{kind}{yr}" if kind == "FY" else f"{yr} {kind}",
            "period_end": end,
            "months": {"FY": 12, "H1": 6, "9M": 9}[kind],
            "revenue": f.get("revenue"),
            "net_profit": f.get("net_profit"),
            "rd_expense": f.get("rd_expense"),
            "gross_margin": f.get("gross_margin"),
            "source": doc,
        })
    currency = next((figs[p["period_end"]].get("currency") for p in periods), "CNY")
    return periods, currency, skipped


def main():
    only = set(sys.argv[1:])
    firms = []
    for path, top, kind in (("data/design.yml", "design_firms", "design"),
                            ("data/materials.yml", "materials_firms", "materials")):
        for e in yaml.safe_load(open(path, encoding="utf-8"))[top]:
            if e.get("ticker") and (not only or e["id"] in only):
                firms.append((e["id"], e["ticker"], kind))

    try:
        existing = yaml.safe_load(open(OUT, encoding="utf-8")) or {}
    except FileNotFoundError:
        existing = {}
    result = existing.get("firms", {}) if only else {}

    for fid, ticker, kind in firms:
        try:
            periods, currency, skipped = periods_for(ticker)
        except Exception as e:  # one firm failing should not stop the run
            print(f"  !! {fid} ({ticker}): {e}")
            continue
        result[fid] = {"ticker": ticker, "tracker": kind, "currency": currency, "periods": periods}
        note = f"; skipped {', '.join(skipped)}" if skipped else ""
        print(f"  {fid:32s} {ticker:10s} {currency} {len(periods)} periods{note}")
        time.sleep(0.5)

    header = (
        "# GENERATED by scripts/fetch_financials.py: do not edit by hand; re-run the script.\n"
        "# Amounts in millions of the reporting currency. net_profit = attributable to\n"
        "# shareholders of the parent; rd_expense = R&D expensed in the income statement\n"
        "# (capitalised development costs excluded); gross_margin in per cent.\n"
        "# Figures transcribed from exchange filings via Eastmoney F10; each period\n"
        "# cites the filing (cninfo / HKEXnews).\n"
    )
    body = {"generated": date.today().isoformat(), "firms": dict(sorted(result.items()))}
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(header)
        yaml.safe_dump(body, fh, allow_unicode=True, sort_keys=False, width=1000)
    print(f"Wrote {OUT}: {len(result)} firms.")


if __name__ == "__main__":
    main()
