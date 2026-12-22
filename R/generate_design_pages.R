source("R/helpers.R")
library(yaml)
library(glue)

firms <- load_design_firms("data/design.yml")
raw_firms <- yaml::read_yaml("data/design.yml")$design_firms

if (!dir.exists("design-firms")) dir.create("design-firms")
remove_orphan_pages("design-firms", firms$id)

SITE_URL <- "https://fabs-china.pranaykotas.com"
yaml_safe <- function(s) gsub('"', "", s)

template <- '---
title: "{title}"
subtitle: "{category}"
description: "{description}"
date: last-modified
format:
  html:
    open-graph:
      image: "{image}"
    twitter-card:
      card-style: summary_large_image
      image: "{image}"
---

{zh_name_block}

::: {{.callout-tip}}
## Why This Matters
{significance}
:::

## What does this firm design?

{what_it_designs}

## Key Facts

| | |
|---|---|
| **Category** | {category} |
| **Founded** | {founded_text} |
| **Location** | {city}, {province} |
| **Product Focus** | {product_focus} |
| **Node Sophistication** | {node_sophistication} |
| **Listing Stage** | {listing_text} |
| **Entity List** | {entity_list_text} |
| **Last Verified** | {last_verified_text} |

### Design Scores

{score_block}

{score_notes_block}

{financials_block}

## Sources

{source_links}

---

::: {{.callout-note}}
## Have an update about this firm?
Spotted something wrong or out of date? [**Suggest a correction for {name_en}**]({correction_url}) (opens a short GitHub form with this firm filled in).
:::

<a href="../design.html" class="btn btn-primary">Back to Design Tracker</a>
'

fin <- load_financials()  # data/financials.yml (listed firms only)

for (i in 1:nrow(firms)) {
  f <- firms[i, ]
  this_firm <- Filter(function(x) x$id == f$id, raw_firms)[[1]]

  zh_name_block <- if (!is.na(f$name_zh)) glue("**Chinese name:** {f$name_zh} ({f$name_pinyin})") else "*Chinese name not yet verified.*"
  founded_text <- if (!is.na(f$founded)) as.character(f$founded) else "Unknown"
  entity_list_text <- if (isTRUE(f$entity_list_flagged)) paste0("Yes — ", f$entity_list_name) else "No"
  listing_text <- if (!is.na(f$listing_stage)) f$listing_stage else "Not recorded"
  # Listed firms: board, date, and a pre-profit flag (net loss in the last full year before listing)
  if (!is.na(f$listed_date)) {
    listing_text <- paste0("Listed on the ", f$listing_board, ", ", paste(as.integer(format(f$listed_date, "%d")), format(f$listed_date, "%B %Y")),
                           if (isTRUE(f$pre_profit_listing)) " — **pre-profit listing** (net loss in the last full financial year before listing)" else "")
  }

  # Two scores (see design.qmd): Ambition = what the firm attempts; Progress = what it has delivered.
  # Each row shows the bar, the score and the two dimensions it averages.
  score_row <- function(label, score, parts) {
    paste0("| **", label, "** | ", design_score_bar_html(score, label), " ", score, "/5 | ", parts, " |")
  }
  score_block <- if (is.na(f$ambition) || is.na(f$progress)) "*Not yet scored.*" else paste(
    "| | Score | Made up of |", "|---|---|---|",
    score_row("Ambition", f$ambition, paste0("Domain difficulty ", f$domain_difficulty, ", IP ownership ", f$ip_ownership)),
    score_row("Progress", f$progress, paste0("Design completeness ", f$design_completeness, ", market readiness ", f$market_readiness)),
    sep = "\n")

  # One-line reason behind each score (score_notes in design.yml), shown under the score table
  notes <- this_firm$score_notes
  note_labels <- c(domain_difficulty = "Domain difficulty", ip_ownership = "IP ownership",
                   design_completeness = "Design completeness", market_readiness = "Market readiness")
  score_notes_block <- if (length(notes) > 0) {
    keys <- names(note_labels)[names(note_labels) %in% names(notes)]
    paste0("**Why these scores**\n\n", paste0("- **", note_labels[keys], " ",
      unlist(this_firm$design_score[keys]), "/5:** ", unlist(notes[keys]), collapse = "\n"))
  } else ""

  # Pre-filled GitHub issue form for corrections (template: .github/ISSUE_TEMPLATE/design-firm-update.yml)
  enc <- function(x) utils::URLencode(x, reserved = TRUE)
  correction_url <- paste0(
    "https://github.com/pranaykotas/china-semiconductor-tracker/issues/new?template=design-firm-update.yml",
    "&title=", enc(paste0("[Design]: Correction for ", f$name_en)),
    "&firm-name=", enc(paste0(f$name_en, if (!is.na(f$name_zh)) paste0(" ", f$name_zh) else "")),
    "&category=", enc(f$category),
    "&update-type=", enc("Correction to existing data"))
  significance <- if (nchar(f$significance) > 0) f$significance else "Details coming soon."
  what_it_designs <- if (nchar(f$what_it_designs) > 0) f$what_it_designs else "*Details coming soon.*"

  # Freshness: an explicit last_verified date (set when the entry was checked
  # against filings) wins; otherwise show the newest cited source, labelled as such.
  last_verified_text <- if (!is.na(f$last_verified)) {
    paste0(format(f$last_verified, "%d %b %Y"), " (", f$n_sources, " sources)")
  } else if (!is.na(f$latest_source_date)) {
    paste0("Newest source dated ", format(f$latest_source_date, "%d %b %Y"), " (", f$n_sources, " sources)")
  } else "Not recorded — no dated sources yet"
  title <- if (!is.na(f$name_zh) && nchar(f$name_zh) > 0) paste0(f$name_en, " · ", f$name_zh) else f$name_en

  source_links <- if (!is.null(this_firm$sources) && length(this_firm$sources) > 0) {
    # Omit the date suffix when a source has no known publication date
    paste(sapply(this_firm$sources, function(s) {
      if (is.null(s$date)) return(paste0("- [", s$title, "](", s$url, ")"))
      paste0("- [", s$title, "](", s$url, ") (", format(as.Date(s$date), "%d %b %Y"), ")")
    }), collapse = "\n")
  } else "*No sources linked yet.*"

  financials_block <- financials_md(fin, f$id, paste0("../images/financials/", f$id, ".png"))

  page_content <- glue(template,
    financials_block = financials_block,
    title = yaml_safe(title),
    description = yaml_safe(social_description(f$significance)),
    image = paste0(SITE_URL, "/images/cards/design-", f$id, ".png"),
    name_en = f$name_en, category = f$category, zh_name_block = zh_name_block,
    founded_text = founded_text, city = f$city, province = f$province,
    product_focus = f$product_focus, node_sophistication = f$node_sophistication,
    last_verified_text = last_verified_text,
    entity_list_text = entity_list_text, score_block = score_block,
    score_notes_block = score_notes_block, correction_url = correction_url, significance = significance, what_it_designs = what_it_designs,
    source_links = source_links
  )

  writeLines(page_content, paste0("design-firms/", f$id, ".qmd"))
}

cat("Successfully generated", nrow(firms), "design firm pages.\n")
