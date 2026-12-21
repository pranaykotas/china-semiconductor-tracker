# One small bar chart per listed firm: revenue and net profit by period,
# full years and the year-to-date comparison in separate panels so that
# 12-month and 9-month figures are never read against each other.
# Output: images/financials/<id>.png (embedded by the profile pages).
source("R/helpers.R")
library(ggplot2)
library(ragg)

fin <- load_financials()
dir.create("images/financials", showWarnings = FALSE, recursive = TRUE)
if (is.null(fin)) quit(save = "no")

for (fid in unique(fin$id)) {
  f <- fin[fin$id == fid, ]
  cur <- f$currency[1]
  f$label <- mapply(period_label, f$period, f$months, f$period_end)
  f$panel <- ifelse(f$months == 12, "Full year", "Year to date")
  f <- f[order(f$months != 12, f$period_end), ]
  f$label <- factor(f$label, levels = unique(f$label))

  long <- rbind(
    data.frame(label = f$label, panel = f$panel, measure = "Revenue", value = f$revenue / 1000),
    data.frame(label = f$label, panel = f$panel, measure = "Net profit", value = f$net_profit / 1000))
  long$measure <- factor(long$measure, levels = c("Revenue", "Net profit"))

  # Direct label only on the latest revenue bar of each panel (not every bar)
  lab <- do.call(rbind, lapply(split(long[long$measure == "Revenue", ], long$panel[long$measure == "Revenue"]),
                               function(d) d[nrow(d), ]))
  lab$text <- vapply(lab$value * 1000, fmt_money_m, character(1), cur = cur)

  p <- ggplot(long, aes(x = label, y = value, fill = measure)) +
    geom_hline(yintercept = 0, colour = "#8C8480", linewidth = 0.4) +
    # width < dodge width leaves a surface gap between adjacent bars
    geom_col(position = position_dodge(width = 0.78), width = 0.7) +
    geom_text(data = lab, aes(x = label, y = value, label = text), inherit.aes = FALSE,
              position = position_nudge(x = -0.2), vjust = -0.5, size = 3.2, colour = "#2b2b2b") +
    facet_grid(. ~ panel, scales = "free_x", space = "free_x") +
    scale_fill_manual(values = c("Revenue" = FIN_COLOURS[["revenue"]], "Net profit" = FIN_COLOURS[["net_profit"]]), name = NULL) +
    scale_y_continuous(paste0("Billions (", currency_symbol(cur), ")"),
                       expand = expansion(mult = c(0.05, 0.15))) +
    labs(x = NULL) +
    theme_minimal(base_size = 11) +
    theme(panel.grid.major.x = element_blank(), panel.grid.minor = element_blank(),
          panel.grid.major.y = element_line(colour = "#ece7e3", linewidth = 0.3),
          legend.position = "top", legend.justification = "left",
          strip.text = element_text(colour = "#5a524e", face = "bold", hjust = 0),
          axis.text = element_text(colour = "#5a524e"))

  agg_png(file.path("images/financials", paste0(fid, ".png")), width = 7.5, height = 3.4,
          units = "in", res = 150, background = "white")
  print(p)
  invisible(dev.off())
}
cat("Wrote", length(unique(fin$id)), "financial charts.\n")
