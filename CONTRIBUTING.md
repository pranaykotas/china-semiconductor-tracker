# Contributing to the China Semiconductor Tracker

Corrections and new entries are welcome from researchers, industry analysts and anyone reading Chinese-language sources closely.

## Quickest route

Every facility and firm page has a **Suggest a correction** link that opens a pre-filled GitHub issue. Add what is wrong and a source.

## Sources we accept

In order of preference:

1. **Exchange filings**: prospectuses (招股说明书), annual and interim reports on 巨潮资讯 (cninfo.com.cn), SSE/STAR Market, SZSE, BSE or HKEX.
2. **Company announcements** on the firm's own website.
3. **Official and financial press**: 科技日报, 新华社, 证券时报, 上海证券报, 财联社, 第一财经, 集微网, 芯智讯; Reuters, Bloomberg, Nikkei Asia, Caixin.
4. **US designations**: the Federal Register rule that added the firm, or the DoD's 1260H release.

We do not accept Wikipedia, Baidu Baike, Zhihu, or self-media reposts (网易号, 搜狐号) as the sole source for a claim. If the only source is one of these, say so in the issue and we will look for a stronger one.

## Editing the data directly

1. Edit `data/facilities.yml`, `data/design.yml` or `data/materials.yml`, following the existing entries.
2. Run `python3 scripts/validate_data.py` and fix any errors.
3. Run the matching `Rscript R/generate_*_pages.R` to regenerate profile pages.
4. Open a pull request saying what changed and citing the source.

For design firms, scores need a one-line reason per dimension in `score_notes` (see `CLAUDE.md` for the rubric).

## Licence

Data contributions are published under CC BY 4.0.
