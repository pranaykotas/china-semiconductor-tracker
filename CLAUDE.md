# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Repository Overview

**China Semiconductor Tracker** (fabs-china.pranaykotas.com): a Quarto website tracking mainland China's fabs, OSAT and compound-semiconductor sites, chip design firms, and equipment/materials firms. Sibling of the India Semiconductor Tracker (`../techgeopolitics`); keep the two in step when a fix applies to both.

Maintained by Pranay Kotasthane, Takshashila Institution. Remote: `github.com/pranaykotas/china-semiconductor-tracker` (push as `pranaykotas`).

## Build

```bash
python3 scripts/validate_data.py      # always first; CI stops on errors
Rscript R/generate_facility_pages.R
Rscript R/generate_design_pages.R
Rscript R/generate_materials_pages.R
Rscript R/export_data.R
Rscript R/write_boundary_files.R
Rscript R/generate_social_cards.R
quarto render                         # pre-render runs R/write_data_date.R (footer date)
```

R packages: `yaml dplyr tidyr leaflet DT ggplot2 ggrepel scales glue htmltools sf rnaturalearth ragg jsonlite`.

After editing any `data/*.yml`, re-run the matching `R/generate_*_pages.R`; profile pages are generated, never hand-edited.

## Data files

- `data/facilities.yml`: fabs and back-end sites. Enums are in the file header. Cancelled projects stay on record but are excluded from investment totals.
- `data/design.yml`: chip design firms. `category`: `Fabless` | `State-Backed Design House` | `EDA & IP Provider`. `listing_stage`: `Unlisted` | `Tutoring filed` (CSRC 辅导备案) | `Application filed` (SSE/SZSE accepted, or HKEX A1 live) | `Listed`. Coverage = listed/pre-IPO firms, US-designated firms, plus a start-up cohort (added Nov 2026) on new architectures; start-up entries rest on announcements and press, not audited filings.
- `data/materials.yml`: equipment & materials chokepoint firms.
- `data/funding.yml`: Big Fund and other funding vehicles.

### Design scores

`design_score` has four keys (1–5): `domain_difficulty`, `ip_ownership`, `design_completeness`, `market_readiness`. The site shows two derived scores, never a single composite:
- **Ambition** = avg(domain_difficulty, ip_ownership)
- **Progress** = avg(design_completeness, market_readiness)

`score_notes` holds a one-line, evidence-based reason for each key (shown as "Why these scores" on profile pages). The validator rejects notes without a matching score. EDA & IP providers are scored on the same keys read for tools and are left out of the Ambition vs Progress chart.

### US designations

`entity_list: {status, date_added, list}`. Keep the Commerce/BIS Entity List, its Footnote 4 (FDPR) variant, and the DoD Section 1260H list distinct. Date = Federal Register publication/effective date of the rule that added the firm, cited from federalregister.gov, not a news report.

## Sourcing standard

Every claim cites a source that was actually opened. Strongest first:

1. **Exchange filings**: 招股说明书, annual/interim reports on 巨潮资讯 cninfo.com.cn, sse.com.cn / kcb.sse.com.cn, szse.cn, bse.cn, hkexnews.hk; CSRC 辅导备案.
2. **Company official sites** (Chinese pages: 公司简介, 投资者关系).
3. **Official/state media**: 科技日报 stdaily.com (check before trusting any technical-breakthrough claim), 新华社, 人民日报, MIIT notices, 证券时报, 上海证券报, 中国证券报.
4. **Financial/industry press**: 财联社, 第一财经, 21世纪经济报道, 界面, 集微网, 芯智讯, 电子工程专辑; Reuters, Bloomberg, Nikkei Asia, Caixin, SCMP.
5. **US designations**: Federal Register, defense.gov 1260H releases.

Replace when found: Wikipedia, Baidu Baike, Zhihu, 网易号/搜狐号/新浪看点 reposts, blogs, content farms. Drop unverified "first/only/largest" claims unless a filing or named ranking (Counterpoint, TrendForce, CSIA) supports them. Revenue: audited FY figure from the filing, in RMB.

## Automation

- `deploy.yml`: validate → generate pages → render → GitHub Pages.
- `weekly-digest.yml`: fortnightly (even ISO weeks) Chinese + English news trawl, emailed digest. Secrets listed in the workflow header.

## Conventions

- British/Indian English; "Indian subcontinent", "West Asia".
- Commit data changes separately from code changes where practical; data commit messages say what was corrected and against which source.
