# Precos historicos de opcoes para o buscador (opcoes.html).
# Uso: Rscript jobs/export_opcoes_web.R [cache_dir] [dias]

options(vol_implicita.limpar_sessao = FALSE)
options(vol_implicita.autorun = FALSE)

JOB_DIR <- local({
  f <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
  if (length(f)) dirname(normalizePath(sub("^--file=", "", f[[1]]))) else file.path(getwd(), "jobs")
})
source(file.path(JOB_DIR, "_job_common.R"), local = FALSE)
source(file.path(job_root, "busca_opcoes.R"), local = FALSE)

if (!requireNamespace("jsonlite", quietly = TRUE)) stop("jsonlite necessario")

args <- commandArgs(trailingOnly = TRUE)
cache_dir <- if (length(args) >= 1 && nzchar(args[[1]])) args[[1]] else DEFAULT_RB3_CACHE
dias <- if (length(args) >= 2 && nzchar(args[[2]])) as.integer(args[[2]]) else 365L
if (!is.finite(dias) || dias < 30L) dias <- 365L

tickers_env <- Sys.getenv("MR_DERIVS_WEB_TICKERS", unset = "")
tickers <- if (nzchar(tickers_env)) {
  unique(trimws(strsplit(tickers_env, ",", fixed = TRUE)[[1]]))
} else {
  TICKERS_WEB_20
}

out_dir <- file.path(job_root, "data", "web-opcoes")
if (!dir.exists(out_dir)) dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)

periodo_fim <- Sys.Date()
periodo_inicio <- periodo_fim - dias
cal <- "Brazil/ANBIMA"
bizdays::load_builtin_calendars()

exportar_ticker <- function(tk) {
  dados <- carregar_spot_opcoes(
    ticker_spot = tk,
    periodo_inicio = periodo_inicio,
    periodo_fim = periodo_fim,
    cache_dir = cache_dir,
    cal = cal
  )
  spot <- dados$spot
  if (is.null(spot) || !nrow(spot)) {
    return(list(ticker = tk, n = 0L, erro = "sem spot"))
  }
  spot <- spot[order(spot$refdate), , drop = FALSE]
  spot <- spot[!duplicated(spot$refdate), , drop = FALSE]
  op <- dados$opcoes
  series <- list()
  if (!is.null(op) && nrow(op)) {
    if (!"maturity_date" %in% names(op)) op$maturity_date <- as.Date(NA)
    op$type <- tipo_opcao_symbol(op$symbol)
    op <- op[!is.na(op$type) & is.finite(op$close) & op$close > 0 &
               is.finite(op$strike_price) & op$strike_price > 0, , drop = FALSE]
    if (nrow(op) && nrow(spot)) {
      spot_key <- format(as.Date(spot$refdate), "%Y-%m-%d")
      spot_px <- setNames(as.numeric(spot$close), spot_key)
      op$spot_dia <- unname(spot_px[format(as.Date(op$refdate), "%Y-%m-%d")])
      op <- op[is.finite(op$spot_dia) & op$spot_dia > 0 &
                 abs(op$strike_price / op$spot_dia - 1) <= 0.20, , drop = FALSE]
    }
    if (nrow(op)) {
      op <- op[order(op$symbol, op$refdate), , drop = FALSE]
      partes <- split(op, op$symbol)
      series <- lapply(partes, function(df) {
        df <- df[!duplicated(df$refdate), , drop = FALSE]
        ult <- df[nrow(df), , drop = FALSE]
        venc <- as.Date(ult$maturity_date[1])
        du <- NA_integer_
        if (!is.na(venc)) {
          du <- as.integer(bizdays::bizdays(
            as.Date(ult$refdate[1]),
            bizdays::following(venc, cal),
            cal
          ))
        }
        list(
          s = as.character(ult$symbol[1]),
          t = as.character(ult$type[1]),
          k = round(as.numeric(ult$strike_price[1]), 4),
          venc = if (is.na(venc)) NA_character_ else format(venc, "%Y-%m-%d"),
          du = du,
          d = format(as.Date(df$refdate), "%Y-%m-%d"),
          p = round(as.numeric(df$close), 4),
          v = round(as.numeric(df$volume), 0)
        )
      })
      series <- unname(series)
    }
  }
  payload <- list(
    ticker = tk,
    atualizado_em = format(Sys.time(), "%Y-%m-%dT%H:%M:%S%z", tz = "America/Sao_Paulo"),
    spot_d = format(as.Date(spot$refdate), "%Y-%m-%d"),
    spot_p = round(as.numeric(spot$close), 4),
    series = series
  )
  jsonlite::write_json(
    payload,
    file.path(out_dir, paste0(tk, ".json")),
    auto_unbox = TRUE,
    na = "null",
    digits = 6
  )
  list(ticker = tk, n = length(series), erro = NULL)
}

manifest <- list(
  atualizado_em = format(Sys.time(), "%Y-%m-%dT%H:%M:%S%z", tz = "America/Sao_Paulo"),
  periodo_dias = dias,
  tickers = list(),
  erros = list()
)

for (tk in tickers) {
  tk <- toupper(trimws(tk))
  if (!nzchar(tk)) next
  message(">>> opcoes ", tk)
  one <- tryCatch(exportar_ticker(tk), error = function(e) {
    list(ticker = tk, n = 0L, erro = conditionMessage(e))
  })
  if (!is.null(one$erro)) {
    message("  ERRO ", one$erro)
    manifest$erros[[length(manifest$erros) + 1L]] <- list(ticker = tk, mensagem = one$erro)
  } else {
    manifest$tickers[[length(manifest$tickers) + 1L]] <- list(ticker = tk, n_series = one$n)
  }
}

jsonlite::write_json(
  manifest,
  file.path(out_dir, "manifest.json"),
  auto_unbox = TRUE,
  na = "null",
  pretty = TRUE
)
message(">>> opcoes publicadas em ", out_dir)
