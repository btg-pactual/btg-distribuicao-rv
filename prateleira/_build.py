# -*- coding: utf-8 -*-
"""Build Prateleira Tática hub + operation pages."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import ssl
import stat
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent


def write_out(path: Path, text: str) -> None:
    """Grava HTML por arquivo temporário. No Windows, abrir o destino direto
    devolve Errno 22 quando o editor ainda está com o arquivo."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    last: Exception | None = None
    for _ in range(8):
        try:
            if path.exists():
                try:
                    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
            os.replace(tmp, path)
            return
        except OSError as exc:
            last = exc
            time.sleep(0.35)
    try:
        tmp.unlink()
    except OSError:
        pass
    raise SystemExit(
        f"nao consegui gravar {path.name}: {last}. "
        "Feche essa aba no editor e rode .\\_pub.bat de novo."
    )
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
OPS = ROOT / "ops"
REF = date(2026, 10, 28)  # aba Excel 28.10.26 — PDF da semana ainda não publicado
PDF_NAME = ""  # remover PDF antigo; novo em breve
WEEK_MOVES: dict | None = None
SHOW_WEEK_MOVES = True

# Token público do snippet (Cloudflare Web Analytics). Não é chave de API.
CF_BEACON_TOKEN = "096e62b3e5ea470db235962b042382dd"


def _cf_beacon() -> str:
    return (
        "<!-- Cloudflare Web Analytics -->"
        "<script type='module' src='https://static.cloudflareinsights.com/beacon.min.js' "
        f"data-cf-beacon='{{\"token\": \"{CF_BEACON_TOKEN}\"}}'></script>"
        "<!-- End Cloudflare Web Analytics -->"
    )

# Operações em destaque no Overview — preencher quando pedido.
# href relativo à pasta prateleira (./ops/...).
OVERVIEW_OPS: list[dict] = [
    {
        "title": "Smart Up · DOLB11",
        "blurb": (
            "Piso de +10% na put de 110%. De 110% até 137%, a alta acima da put é dobrada (2×). "
            "Ganho máximo de +63,98%. Se a barreira for atingida, volta ao piso."
        ),
        "href": "./ops/smart-up-dolb11-ki137-25meses/index.html",
    },
    {
        "title": "Smart Hedge · ENEV3",
        "blurb": (
            "Smart Hedge sobre Eneva, 12 meses. Piso de 0% na put de 100%. "
            "Até a barreira de 152,14%, acompanha o ativo. Se a barreira for atingida, o retorno fica em +10%."
        ),
        "href": "./ops/smart-hedge-enev3-put100-12meses/index.html",
    },
    {
        "title": "Smart Coupon · ANTH34",
        "blurb": (
            "ANTH34 é o BDR da Anthropic, a empresa do Claude, que estreou na Nasdaq em 19/11. "
            "Cupom de +10%. Até a barreira de 190%, acompanha o ativo. Na barreira, volta ao cupom."
        ),
        "href": "./ops/smart-coupon-anth34-ki190-24meses/index.html",
        "report": "./leituras/Empiricus-Anthropic-da-origem-a-fronteira.pdf",
        "report_label": "Relatório Empiricus",
    },
]

# Leituras manuais do Overview — preencher quando pedido.
# Ex.: {"title": "…", "blurb": "…", "href": "https://…"}  (http → abre em nova aba)
OVERVIEW_DESTAQUES: list[dict] = [
    {
        "title": "Cenário Macro — apresentação mensal, novembro de 2026",
        "blurb": "Macro View do Brasil, Macroeconomic Research. Abrir PDF →",
        "href": "./leituras/Cenario-Macro-Novembro-2026.pdf",
    },
    {
        "title": "Estratégia: Correção do mercado — e agora?",
        "blurb": "Após o sell-off, o Research avalia até onde a correção pode ir e o que monitorar daqui pra frente. Abrir no Research →",
        "href": "https://content.btgpactual.com/research/home/relatorio/6ae1dbef29c4882ecd6c2b4b/Estrategia-Correcao-do-mercado-e-agora",
    },
    {
        "title": "Depois das urnas: onde investir e como posicionar a carteira",
        "blurb": "Empiricus — impactos pós-eleição, diversificação Brasil/exterior e ideias de carteira. Abrir PDF →",
        "href": "./leituras/Empiricus-Depois-das-urnas-onde-investir.pdf",
    },
]
RESEARCH_REC = "https://content.btgpactual.com/api/research/content-hub/recommendations/ticker/{ticker}?includeInstitutionalData=true"
RESEARCH_QUOTES = "https://content.btgpactual.com/api/research/research/public/asset/quotes"
RESEARCH_SUMMARY = "https://content.btgpactual.com/api/research/content-hub-assets/v1/asset/summary/{ticker}"
RESEARCH_INFO = "https://content.btgpactual.com/api/research/content-hub-assets/v1/assets/{ticker}/info"
RESEARCH_PAGE = "https://content.btgpactual.com/research/ativo/{ticker}"
RESEARCH_SNAP = ROOT / "research_targets.json"
SSL_CTX = ssl.create_default_context()
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://content.btgpactual.com",
    "Referer": "https://content.btgpactual.com/research/home/acoes",
    "Content-Type": "application/json",
}


def months_label(fixing: date) -> str:
    days = (fixing - REF).days
    if days <= 0:
        return "1 mês"
    m = max(1, math.floor(days / 30.44 + 0.5))
    return f"{m} mês" if m == 1 else f"{m} meses"


# Projeção Selic Research BTG (%, a.a.) — proxy de CDI no material
# Q4/26 → Q4/27 (tabela do banco)
SELIC_PROJ = [
    ("Q4/26", date(2026, 10, 1), date(2026, 12, 31), 13.75),
    ("Q1/27", date(2027, 1, 1), date(2027, 3, 31), 13.75),
    ("Q2/27", date(2027, 4, 1), date(2027, 6, 30), 13.50),
    ("Q3/27", date(2027, 7, 1), date(2027, 9, 30), 12.50),
    ("Q4/27", date(2027, 10, 1), date(2027, 12, 31), 12.50),
]


def selic_on(day: date) -> float:
    """Selic a.a. na data; antes da curva usa o 1º ponto, depois o último."""
    if day < SELIC_PROJ[0][1]:
        return SELIC_PROJ[0][3]
    for _lbl, a, b, r in SELIC_PROJ:
        if a <= day <= b:
            return r
    return SELIC_PROJ[-1][3]


def cdi_period_pct(start: date, end: date) -> float:
    """CDI acumulado no período (proxy Selic), capitalização Actual/365."""
    if end <= start:
        return 0.0
    cuts = {start, end}
    for _lbl, a, b, _r in SELIC_PROJ:
        if start < a < end:
            cuts.add(a)
        nxt = b + timedelta(days=1)
        if start < nxt < end:
            cuts.add(nxt)
    marks = sorted(cuts)
    factor = 1.0
    for i in range(len(marks) - 1):
        a, b = marks[i], marks[i + 1]
        days = (b - a).days
        if days <= 0:
            continue
        rate = selic_on(a)
        factor *= (1.0 + rate / 100.0) ** (days / 365.0)
    return (factor - 1.0) * 100.0


def selic_proj_html(cdi_period: float, venc_br: str) -> str:
    rows = "".join(
        f"<tr><td>{lbl}</td><td><strong>{fmt_br(r, 2)}</strong></td></tr>"
        for lbl, _a, _b, r in SELIC_PROJ
    )
    cdi_lbl = fmt_br(cdi_period, 2)
    return f"""
  <div class="selic-box" style="margin-top:16px">
    <h2>Projeção Selic BTG</h2>
    <table class="struct-table">
      <thead><tr><th>Trimestre</th><th>% a.a.</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
    <p class="legend-note">
      CDI estimado até {venc_br}: <strong>{cdi_lbl}%</strong> (proxy Selic Research BTG, Actual/365).
      No simulador, <strong>% do CDI</strong> = retorno da estrutura ÷ CDI do período.
    </p>
  </div>"""


def fmt_br(n: float, digits: int = 2) -> str:
    return f"{n:.{digits}f}".replace(".", ",")


def slugify(*parts: str) -> str:
    s = unicodedata.normalize("NFKD", "-".join(parts).lower().replace(" ", "-"))
    s = s.encode("ascii", "ignore").decode("ascii")
    return "".join(c if c.isalnum() or c == "-" else "-" for c in s).strip("-")


_BDR_SUFFIXES = {"31", "32", "33", "34", "35", "36", "39"}


def is_bdr(ticker: str) -> bool:
    t = (ticker or "").strip().upper()
    return len(t) >= 4 and t[-2:] in _BDR_SUFFIXES


def sector_slug(name: str) -> str:
    s = slugify(name or "")
    while "--" in s:
        s = s.replace("--", "-")
    return s or "outros"


def copy_pdf() -> bool:
    """Copia o PDF da semana (operacoes/ ou Downloads). Sem PDF atual, tira o antigo do hub."""
    if not PDF_NAME:
        for old in ROOT.glob("Material-Prateleira-Tatica-*.pdf"):
            old.unlink(missing_ok=True)
        return False
    ops_dir = ROOT / "operacoes"
    downloads = Path(r"C:\Users\PIMENTPA\Downloads")
    week_tag = REF.strftime("%d%m%Y")  # 20102026
    patterns = (
        f"*{week_tag}*Prateleira*.pdf",
        f"*Prateleira*{week_tag}*.pdf",
        f"Trade Ideas*{week_tag}*.pdf",
        f"Material Prateleira*{week_tag}*.pdf",
        "Material Prateleira*.pdf",
        "Trade Ideas*Prateleira*.pdf",
    )
    cands: list[Path] = []
    for folder in (ops_dir, downloads):
        if not folder.exists():
            continue
        for pat in patterns:
            cands.extend(folder.glob(pat))
    # Preferência: nome com a data da semana
    tagged = [p for p in cands if week_tag in p.name]
    pool = tagged or cands
    if not pool:
        for old in ROOT.glob("Material-Prateleira-Tatica-*.pdf"):
            old.unlink(missing_ok=True)
        return False
    src = sorted(pool, key=lambda p: p.stat().st_mtime, reverse=True)[0]
    dest = ROOT / PDF_NAME
    shutil.copy2(src, dest)
    if ops_dir.exists():
        arch = ops_dir / src.name
        try:
            if src.resolve() != arch.resolve():
                shutil.copy2(src, arch)
        except OSError:
            pass
    for old in ROOT.glob("Material-Prateleira-Tatica-*.pdf"):
        if old.name != PDF_NAME:
            old.unlink(missing_ok=True)
    return dest.exists()


def fmt_brl(n: float) -> str:
    s = f"{n:,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_pct(n: float) -> str:
    s = f"{n:.2f}".replace(".", ",")
    return f"+{s}%" if n > 0 else f"{s}%"


def fmt_lvl(n: float) -> str:
    """Strike/barreira: 110% ou 114,45%."""
    if abs(n - round(n)) < 0.005:
        return f"{round(n)}%"
    return f"{n:.2f}".replace(".", ",") + "%"


def fmt_money_pct(n: float) -> str:
    return f"{n:.2f}".replace(".", ",") + "%"


def rec_label(raw: str | None) -> str:
    if not raw:
        return ""
    key = raw.strip().upper()
    return {
        "COMPRA": "Compra",
        "NEUTRO": "Neutro",
        "VENDA": "Venda",
        "REVISAO": "Em revisão",
        "REVISÃO": "Em revisão",
    }.get(key, raw.title())


def fmt_date(raw) -> str:
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        # API Research às vezes devolve sentinel 0001-01-01 → vira "01/01/1"
        if dt.year < 2000:
            return ""
        return dt.strftime("%d/%m/%Y")
    except (ValueError, TypeError, OverflowError):
        return ""


def valid_trade_date(raw) -> bool:
    if not raw:
        return False
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt.year >= 2000
    except (ValueError, TypeError, OverflowError):
        return False


def html_esc(s: str) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def rec_class(raw: str | None) -> str:
    key = (raw or "").strip().upper()
    if key == "COMPRA":
        return "buy"
    if key == "VENDA":
        return "sell"
    if key in {"NEUTRO", "REVISAO", "REVISÃO"}:
        return "hold"
    return ""


def summary_bullets(text: str, n: int = 3) -> list[str]:
    """Extrai até n bullets a partir do Insights BTG (fullSummary)."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []

    parts = [p.strip(" ;.") for p in text.split(";") if p.strip()]
    if len(parts) < n:
        parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ü])", text)
        parts = [p.strip(" ;.") for p in parts if p.strip()]

    bullets: list[str] = []
    for part in parts:
        if len(part) < 35:
            continue
        if len(part) > 240:
            cut = part[:237].rsplit(" ", 1)[0].rstrip(",;:")
            part = cut + "…"
        if part and part[0].islower():
            part = part[0].upper() + part[1:]
        if not part.endswith((".", "…", "!", "?")):
            part += "."
        bullets.append(part)
        if len(bullets) >= n:
            break
    return bullets


def _http_json(url: str, payload: object | None = None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=HTTP_HEADERS, method="GET" if data is None else "POST")
    with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as resp:
        raw = resp.read()
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))


# Setor/nome quando Research não cobre (BDRs / ETFs).
SECTOR_FALLBACK = {
    "SPCX34": "Tecnologia (BDR)",
    "NVDC34": "Tecnologia (BDR)",
    "TSLA34": "Consumo / Automotivo (BDR)",
    "ROXO34": "Financeiro (BDR)",
    "GOGL34": "Tecnologia (BDR)",
    "LILY34": "Saúde (BDR)",
    "TSMC34": "Semicondutores (BDR)",
    "T1TW34": "Tecnologia (BDR)",
    "ANTH34": "Tecnologia (BDR)",
    "ITLC34": "Tecnologia (BDR)",
    "GOLD11": "Commodities / Ouro (ETF)",
    "BITC11": "Cripto (ETF)",
    "BOVA11": "Índice (ETF)",
    "SMAL11": "Índice Small Caps (ETF)",
    "MELI34": "Varejo / Marketplace (BDR)",
    "M1TA34": "Tecnologia (BDR)",
    "P2LT34": "Tecnologia (BDR)",
    "SMAB11": "Índice / ETF",
    "AMZO34": "Varejo / Tecnologia (BDR)",
    "AURA33": "Mineração / Ouro",
    "MBRF3": "Alimentos",
    "VIVT3": "Telecom",
    "RADL3": "Varejo / Farmácia",
    "SUZB3": "Papel & Celulose",
    "VALE3": "Mineração",
    "MOTV3": "Transporte / Infraestrutura",
    "RDOR3": "Saúde",
    "DOLB11": "Câmbio / Dólar (ETF)",
    "INBR34": "Financeiro (BDR)",
    "FLRY3": "Saúde",
    "LREN3": "Varejo",
    "NASD11": "Índice (ETF)",
    "ENEV3": "Energia",
    "VBBR3": "Energia",
    "BBAS3": "Financeiro",
    "ABEV3": "Bebidas",
}
COMPANY_FALLBACK = {
    "SPCX34": "SPDR S&P 500",
    "NVDC34": "NVIDIA",
    "TSLA34": "Tesla",
    "ROXO34": "Nu Holdings",
    "GOGL34": "Alphabet",
    "LILY34": "Eli Lilly",
    "TSMC34": "TSMC",
    "ITLC34": "Intel",
    "GOLD11": "Trend Ouro",
    "BITC11": "Hashdex Bitcoin",
    "BOVA11": "iShares Ibovespa",
    "SMAL11": "iShares Small Cap",
    "MELI34": "Mercado Livre",
    "VBBR3": "Vibra Energia",
    "SBSP3": "Sabesp",
    "LREN3": "Lojas Renner",
    "M1TA34": "Meta Platforms",
    "P2LT34": "Palantir",
    "SMAB11": "BTG Absoluto",
    "AMZO34": "Amazon",
    "BRAV3": "Brava Energia",
    "ASAI3": "Assaí",
    "MOVI3": "Movida",
    "MGLU3": "Magazine Luiza",
    "GGBR4": "Gerdau",
    "WEGE3": "WEG",
    "EQTL3": "Equatorial",
    "AURA33": "Aura Minerals",
    "MBRF3": "BRF",
    "VIVT3": "Vivo / Telefônica",
    "RADL3": "Raia Drogasil",
    "SUZB3": "Suzano",
    "TEND3": "Construtora Tenda",
    "PRIO3": "Prio",
    "VALE3": "Vale",
    "MOTV3": "Motiva",
    "RDOR3": "Rede D'Or",
    "DOLB11": "Dólar",
    "INBR34": "Inter & Co",
    "FLRY3": "Fleury",
    "NASD11": "Trend Nasdaq 100",
    "ENEV3": "Eneva",
    "T1TW34": "Take-Two Interactive",
    "ANTH34": "Anthropic",
    "BBAS3": "Banco do Brasil",
    "ABEV3": "Ambev",
}


def fetch_research(tickers: list[str]) -> dict[str, dict]:
    uniq = list(dict.fromkeys(tickers))
    prev: dict[str, dict] = {}
    if RESEARCH_SNAP.exists():
        try:
            prev = json.loads(RESEARCH_SNAP.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    quotes: dict[str, dict] = {}
    try:
        rows = _http_json(RESEARCH_QUOTES, uniq) or []
        for row in rows:
            t = str(row.get("ticker") or "").upper()
            if t and row.get("price") is not None:
                quotes[t] = {
                    "price": float(row["price"]),
                    "last_trade": row.get("lastTrade"),
                }
    except Exception as exc:
        print("research_quotes_fail", exc)

    out: dict[str, dict] = {}
    for t in uniq:
        q = quotes.get(t) or {}
        item: dict = {
            "ticker": t,
            "url": RESEARCH_PAGE.format(ticker=t),
            "price": q.get("price"),
            "last_trade": q.get("last_trade"),
        }

        rec = None
        try:
            rec = _http_json(RESEARCH_REC.format(ticker=t))
        except Exception as exc:
            item["rec_error"] = str(exc)

        # /info: setor + company; também fallback de recommendation/marketData.
        info = None
        try:
            info = _http_json(RESEARCH_INFO.format(ticker=t))
        except Exception as exc:
            item["info_error"] = str(exc)

        asset = (info or {}).get("asset") or {}
        if isinstance(asset.get("sector"), dict) and asset["sector"].get("name"):
            item["sector"] = str(asset["sector"]["name"]).strip()
        if asset.get("company"):
            item["company"] = asset.get("company")

        if not (rec and rec.get("recommendation")) and info and isinstance(info.get("recommendation"), dict):
            nested = info["recommendation"]
            rec = {
                "recommendation": nested.get("recommendation"),
                "recommendationDate": nested.get("recommendationDate"),
                "targetPrice": nested.get("targetPrice"),
                "asset": asset,
            }
        md = (info or {}).get("marketData") or {}
        if item.get("price") is None and md.get("price") is not None:
            item["price"] = float(md["price"])
        cons = md.get("consolidationDate")
        if cons and valid_trade_date(cons) and not valid_trade_date(item.get("last_trade")):
            item["last_trade"] = cons

        if rec and rec.get("recommendation"):
            item["rec"] = rec.get("recommendation")
            item["rec_lbl"] = rec_label(rec.get("recommendation"))
            item["rec_cls"] = rec_class(rec.get("recommendation"))
            item["date"] = rec.get("recommendationDate")
            if not item.get("company"):
                item["company"] = (rec.get("asset") or {}).get("company")
            try:
                item["target"] = float(rec.get("targetPrice"))
            except (TypeError, ValueError):
                item["target"] = None
            try:
                summary = _http_json(RESEARCH_SUMMARY.format(ticker=t)) or {}
                bullets = summary_bullets(summary.get("fullSummary") or "")
                if bullets:
                    item["bullets"] = bullets
                    item["summary_date"] = summary.get("summaryGenerationDate")
            except Exception as exc:
                item["summary_error"] = str(exc)

        if not item.get("sector"):
            item["sector"] = SECTOR_FALLBACK.get(t, "")
        if not item.get("company"):
            item["company"] = COMPANY_FALLBACK.get(t, t)

        # Se a API falhar pontualmente, preserva PA/rec/bullets/setor do snapshot anterior.
        old = prev.get(t) or {}
        for key in (
            "rec",
            "rec_lbl",
            "rec_cls",
            "date",
            "company",
            "sector",
            "target",
            "bullets",
            "summary_date",
            "last_trade",
            "price",
        ):
            if item.get(key) in (None, "", []) and old.get(key) not in (None, "", []):
                item[key] = old[key]
        if not valid_trade_date(item.get("last_trade")):
            if valid_trade_date(old.get("last_trade")):
                item["last_trade"] = old["last_trade"]
            else:
                item.pop("last_trade", None)

        price = item.get("price")
        target = item.get("target")
        if price and target:
            item["upside"] = (target / price - 1.0) * 100.0
        out[t] = item

    # Preserva tickers de outros hubs (ex.: Dia D ↔ semanal) no snapshot compartilhado.
    merged = dict(prev)
    merged.update(out)
    RESEARCH_SNAP.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    n_ok = sum(1 for v in out.values() if v.get("target"))
    n_bullets = sum(1 for v in out.values() if v.get("bullets"))
    n_sector = sum(1 for v in out.values() if v.get("sector"))
    print("research", n_ok, "/", len(uniq), "bullets", n_bullets, "sector", n_sector)
    return out


def research_html(cfg: dict) -> str:
    t = cfg["ticker"]
    rs = cfg.get("research") or {}
    url = rs.get("url") or RESEARCH_PAGE.format(ticker=t)
    cells = []
    if rs.get("price") is not None:
        cells.append(("Preço atual", fmt_brl(rs["price"]), ""))
    rec_lbl = rs.get("rec_lbl")
    if rec_lbl:
        cells.append(("Recomendação", rec_lbl, rs.get("rec_cls") or ""))
    if rs.get("target") is not None:
        cells.append(("Preço-alvo", fmt_brl(rs["target"]), ""))
    if rs.get("upside") is not None:
        up = rs["upside"]
        cls = "buy" if up > 0 else ("sell" if up < 0 else "")
        cells.append(("Potencial", fmt_pct(up), cls))
    if not cells:
        body = '<p class="research-note">Sem cobertura de preço-alvo no Research BTG para este ticker.</p>'
    else:
        grid = "".join(
            f'<div><div class="lbl">{lab}</div><div class="val {cls}">{val}</div></div>'
            for lab, val, cls in cells
        )
        bits = []
        spot_d = fmt_date(rs.get("last_trade"))
        alvo_d = fmt_date(rs.get("date"))
        if spot_d:
            bits.append(f"Spot do fechamento anterior ({spot_d})")
        else:
            bits.append("Spot do fechamento anterior")
        if not rs.get("target"):
            bits.append("sem preço-alvo publicado para este ticker")
        elif alvo_d:
            bits.append(f"preço-alvo atualizado em {alvo_d}")
        bits.append("atualizado às 18h30 · fonte Research BTG")
        note = f'<p class="research-note">{ " · ".join(bits) }.</p>'
        btn = ""
        if rs.get("upside") is not None:
            btn = (
                '<div class="research-actions">'
                '<button type="button" class="research-btn" id="btnResearchTarget">'
                "Ver preço-alvo no gráfico"
                "</button></div>"
            )
        body = f'<div class="research-grid">{grid}</div>{note}{btn}'
    return f"""
<section class="research">
  <div class="research-head">
    <h2>Research BTG</h2>
    <a class="research-link" href="{url}" target="_blank" rel="noopener">Abrir {t} no Research <span class="arrow" aria-hidden="true">→</span></a>
  </div>
  {body}
</section>
"""


def research_insights_html(cfg: dict) -> str:
    rs = cfg.get("research") or {}
    bullets = cfg.get("insights") or rs.get("bullets") or []
    if not bullets:
        return ""
    lis = "".join(f"<li>{html_esc(b)}</li>" for b in bullets)
    if cfg.get("insights_note"):
        sum_note = cfg["insights_note"]
    else:
        sum_d = fmt_date(rs.get("summary_date"))
        sum_note = f"Insights BTG{f' · {sum_d}' if sum_d else ''} · fonte Research BTG."
    return f"""
<section class="speech-box insights-box">
  <h2>Insights Research BTG</h2>
  <ul class="research-bullets">{lis}</ul>
  <p class="research-note">{html_esc(sum_note)}</p>
</section>
"""


# ---- data (fonte: prateleira/operacoes/operacoes.xlsx · aba 28.10.26) ----
# NUNCA exibir BID (fee) nem DELTA no HTML — só níveis estruturais / cupom / backtest / preço de compra.
# (ticker, fixing, strike, ko, bid, backtest_barreira%, prazo_dc)
# Cupom comercial/gráfico = strike − 100 (lock do SOC); bid = preço da book, não o cupom.
SOC = [
    ("MBRF3", date(2026, 11, 27), 105.97, 90.0, 1.00, None, None),
    ("AURA33", date(2026, 11, 27), 110.0, 88.0, 1.50, None, None),
    ("VIVT3", date(2026, 12, 14), 104.55, 90.0, 1.00, None, None),
    ("WEGE3", date(2026, 12, 14), 104.05, 90.0, 1.00, None, None),
]

# Sem Smart Hedge / Triplo / CS / Collar / POP / One Touch nesta aba.
SMART: list = []
TRIPLO: list = []
CALL_SPREAD: list = []
COLLAR: list = []
POP = None
ONE_TOUCH: list = []

# Put Financiada com Ativo: (ticker, fixing, buy_call, buy_put, sell_call, bid)
# Bid fica só na tupla — não entra no HTML.
PUT_FIN = [
    ("BOVA11", date(2027, 11, 5), 100.0, 90.0, 90.0, 4.0),
]

# Aceleradora KO com Ativo: (ticker, fixing, buy_call, ko, sell_call, bid)
ACEL_KO = [
    ("ITUB4", date(2027, 2, 25), 100.0, 114.75, 114.75, 1.00),
    ("PRIO3", date(2027, 1, 26), 100.0, 116.0, 116.0, 2.85),
    ("EMBJ3", date(2027, 1, 26), 100.0, 116.0, 116.0, 1.45),
]

# Call KO: (ticker, fixing, call_strike, ko_pct, rebate, cost/offer abs)
# Offer Excel −4,50% → abs 4.50
CALL_KO = [
    ("EMBJ3", date(2026, 12, 28), 100.0, 119.0, 5.0, 4.50),
    ("GGBR4", date(2026, 12, 28), 100.0, 120.0, 5.0, 4.50),
    ("RADL3", date(2026, 12, 28), 100.0, 123.7, 5.0, 4.50),
    ("SUZB3", date(2026, 12, 28), 100.0, 118.5, 5.0, 4.50),
]

CSS = """
:root {
  --ink:#0b1f3a; --muted:#5c6b7a; --line:#d0d8e2; --bg:#eef2f6; --card:#ffffff;
  --brand:BRAND; --btg:#0b1f3a; --success:#0f7a4a; --danger:#c0392b; --dash:#8b83a0;
}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:"BTG Pactual Sans","BTG Pactual Office",sans-serif;color:var(--ink);background:var(--bg);min-height:100vh;line-height:1.45}
.page{max-width:1280px;margin:0 auto;padding:28px 24px 48px}
.back-link{margin-bottom:16px;font-size:13px}
.back-link a{color:#1a66b3;text-decoration:none;font-weight:600}
.back-link a:hover{text-decoration:underline}
.topbar{display:flex;justify-content:space-between;align-items:flex-start;gap:24px;margin-bottom:28px;padding-bottom:20px;border-bottom:1px solid var(--line)}
.brand-block{display:flex;flex-direction:column;gap:10px}
.logos{display:flex;align-items:center;gap:14px}
.logo-btg{font-weight:700;font-size:13px;letter-spacing:.04em;color:var(--btg);background:#eef2f7;padding:6px 10px;border-radius:4px}
.logo-co{display:inline-flex;align-items:center;gap:8px;font-weight:700;color:var(--brand);font-size:15px}
.logo-co .dot{width:22px;height:22px;border-radius:50%;background:var(--brand);display:grid;place-items:center;color:#fff;font-size:9px;font-weight:700}
h1{font-weight:700;font-size:clamp(24px,3vw,34px);letter-spacing:-.02em;line-height:1.15}
h1 span{color:var(--brand)}
.subtitle{color:var(--muted);font-size:14px;max-width:580px}
.meta-pills{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end}
.pill{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:8px 14px;font-size:12px;color:var(--muted)}
.pill strong{color:var(--ink);font-weight:600;margin-right:4px}
.highlights{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:24px}
.hi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;border-top:3px solid var(--brand)}
.hi h3{font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;margin-bottom:6px}
.hi p{font-size:15px;font-weight:700}
.hi p span{display:block;font-weight:400;color:var(--muted);font-size:12px;margin-top:3px}
.research{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:18px}
.research-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px;flex-wrap:wrap}
.research-head h2{font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--brand);margin:0}
.research-link{display:inline-flex;align-items:center;gap:8px;background:var(--brand);color:#fff !important;text-decoration:none !important;font-weight:700;font-size:13px;padding:10px 14px;border-radius:8px;border:1px solid var(--brand);box-shadow:0 1px 0 rgba(11,31,58,.08);transition:transform .12s ease,filter .12s ease}
.research-link:hover{filter:brightness(1.06);transform:translateY(-1px)}
.research-link .arrow{font-size:14px;line-height:1}
.research-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
.research-grid .lbl{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin-bottom:4px}
.research-grid .val{font-size:18px;font-weight:700}
.research-grid .val.buy{color:var(--success)}
.research-grid .val.hold{color:#b8860b}
.research-grid .val.sell{color:var(--danger)}
.research-note{font-size:12px;color:var(--muted);margin-top:10px}
.research-bullets{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:8px}
.research-bullets li{position:relative;padding:10px 12px 10px 28px;background:var(--bg);border:1px solid var(--line);border-radius:8px;font-size:13px;line-height:1.45;color:var(--ink)}
.research-bullets li::before{content:"";position:absolute;left:12px;top:16px;width:6px;height:6px;border-radius:50%;background:var(--brand)}
.insights-box .research-note{margin-top:12px}
.research-actions{margin-top:12px}
.research-btn{appearance:none;border:1px solid var(--brand);background:#fff;color:var(--brand);font-size:12px;font-weight:700;padding:9px 14px;border-radius:8px;cursor:pointer}
.research-btn:hover{background:color-mix(in srgb,var(--brand) 8%,#fff)}
.research-btn:disabled{opacity:.45;cursor:not-allowed}
.main{display:grid;grid-template-columns:280px 1fr 300px;gap:18px;align-items:start}
.panel{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px}
.panel h2{font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--brand);margin-bottom:14px}
.struct-table{width:100%;border-collapse:collapse;font-size:12px}
.struct-table th{text-align:left;font-weight:600;color:var(--muted);padding:0 6px 10px;border-bottom:1px solid var(--line);font-size:11px;text-transform:uppercase}
.struct-table td{padding:10px 6px;border-bottom:1px solid var(--line)}
.struct-table tr:last-child td{border-bottom:none}
.tag{display:inline-block;font-weight:700;font-size:11px;padding:2px 7px;border-radius:4px;margin-right:4px}
.tag.s{background:#fde8e8;color:var(--danger)}
.tag.b{background:#e8f8ef;color:var(--success)}
.legend-note{margin-top:14px;font-size:11px;color:var(--muted);line-height:1.5}
.asset-note{margin:0 0 18px}
.asset-note p{font-size:14px;line-height:1.5;color:var(--ink);max-width:70em}
.asset-note p+p{margin-top:12px}
.parity-box{width:100%;background:#f8fafc;border:1px solid var(--line);border-radius:10px;overflow:hidden}
.parity-box svg{display:block;width:100%;height:auto}
.chart-panel{padding:16px}
.chart-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:10px}
.chart-caption{font-size:12px;color:var(--muted)}
.chart-legend{display:flex;gap:14px;font-size:12px;color:var(--muted);flex-wrap:wrap}
.chart-legend span{display:inline-flex;align-items:center;gap:6px}
.swatch{width:18px;height:3px;border-radius:2px;background:var(--brand);display:inline-block}
.swatch.asset{background:transparent;border-top:2px dashed var(--dash);height:0}
.chart-box{width:100%;background:#f8fafc;border:1px solid var(--line);border-radius:10px;overflow:hidden;position:relative;user-select:none}
.chart-box svg{display:block;width:100%;height:auto;min-height:360px;pointer-events:none}
.chart-overlay{position:absolute;inset:0;z-index:3;touch-action:none;cursor:crosshair}
.chart-touch-hint{display:block;font-size:12px;color:var(--muted);margin-top:8px;text-align:center}
@media (hover:hover) and (pointer:fine){.chart-touch-hint{display:none}}
.mobile-sim{display:block;margin-top:12px;padding:12px;background:var(--bg);border:1px solid var(--line);border-radius:10px}
.mobile-sim input[type=range]{width:100%;height:44px;accent-color:var(--brand)}
.tooltip{position:absolute;pointer-events:none;background:var(--ink);color:#fff;padding:10px 12px;border-radius:8px;font-size:12px;min-width:170px;opacity:0;z-index:5;transform:translate(-50%,-120%)}
.tooltip.on{opacity:1}
.tooltip .t-title{font-weight:600;margin-bottom:6px;opacity:.85;font-size:11px}
.tooltip .row{display:flex;justify-content:space-between;gap:16px;margin-top:3px}
.zones{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:12px}
.zone{border:1px solid var(--line);border-radius:8px;padding:10px;background:var(--bg)}
.zone strong{display:block;font-size:12px;color:var(--brand);margin-bottom:4px}
.zone p{font-size:11px;color:var(--muted);line-height:1.4}
.sim-label{display:flex;justify-content:space-between;align-items:baseline;font-size:12px;color:var(--muted);margin-bottom:8px}
.sim-label output{font-weight:700;color:var(--ink);font-size:14px}
input[type=range]{width:100%;accent-color:var(--brand);margin-bottom:14px}
.sim-cards{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:12px}
.sim-card{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:12px}
.sim-card.wide{grid-column:1 / -1}
.sim-card .lbl{font-size:11px;color:var(--muted);margin-bottom:4px}
.sim-card .val{font-size:18px;font-weight:700}
.matrix-wrap{margin-top:16px}
.matrix-wrap h2{margin-top:4px}
.matrix-note{font-size:11px;color:var(--muted);margin:0 0 10px;line-height:1.4}
.sim-card .val.pos{color:var(--success)}
.sim-card .val.neg{color:var(--danger)}
.regime{font-size:12px;color:var(--ink);background:#fff7ef;border:1px solid #f0d4b8;border-radius:8px;padding:10px 12px;line-height:1.45}
.speech-box{margin-top:22px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px 24px;border-top:3px solid var(--brand)}
.speech-box h2{font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--brand);margin-bottom:14px}
.speech-label{font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--brand);margin:14px 0 6px}
.speech-box p{font-size:14px;color:var(--ink);max-width:70em}
.footer-alert{display:block;margin:28px 0 0;text-align:center;font-size:15px;font-weight:700;color:var(--danger);line-height:1.55;padding:14px 16px;border:1px solid rgba(163,32,32,.25);background:rgba(163,32,32,.04)}
.footer-alert strong{font-weight:700}
@media (max-width:1100px){.main{grid-template-columns:1fr}.research-grid{grid-template-columns:1fr 1fr}}
@media (max-width:640px){.page{padding:16px 14px 40px}.topbar{flex-direction:column}.meta-pills{justify-content:flex-start}.highlights{grid-template-columns:1fr}.zones{grid-template-columns:1fr}}
@media (min-width:1101px){.mobile-sim{display:none}}
"""


def op_page(cfg: dict) -> str:
    brand = cfg["brand"]
    css = CSS.replace("BRAND", brand)
    rows = "".join(
        f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in cfg["struct"]
    )
    his = "".join(
        f'<div class="hi"><h3>{h}</h3><p>{p}<span>{s}</span></p></div>'
        for h, p, s in cfg["highlights"]
    )
    zones = "".join(
        f'<div class="zone"><strong>{t}</strong><p>{b}</p></div>' for t, b in cfg["zones"]
    )
    speech = "".join(
        f'<p class="speech-label">{lab}</p><p>{txt}</p>' for lab, txt in cfg["speech"]
    )
    pills = "".join(
        f'<div class="pill"><strong>{k}</strong> {v}</div>' for k, v in cfg["pills"]
    )
    rs = cfg.get("research") or {}
    research_x = rs.get("upside")
    if research_x is None:
        js_research = "var RESEARCH_X=null;"
    else:
        js_research = f"var RESEARCH_X={float(research_x):.4f};"
    range_52w = cfg.get("range_52w_html") or ""
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{cfg['title']} | BTG Pactual</title>
<style>{css}</style>
</head>
<body>
<div class="page">
<p class="back-link"><a href="../../index.html">← Prateleira Tática</a></p>
<header class="topbar">
  <div class="brand-block">
    <div class="logos">
      <span class="logo-btg">BTG PACTUAL</span>
      <span class="logo-co"><span class="dot">{cfg['dot']}</span> {cfg['ticker']}</span>
    </div>
    <h1>{cfg['h1']} <span>{cfg['ticker']}</span></h1>
    <p class="subtitle">{cfg['subtitle']}</p>
  </div>
  <div class="meta-pills">{pills}</div>
</header>
<section class="highlights">{his}</section>
{cfg.get('research_html', '')}
{cfg.get('asset_html', '')}
<div class="main">
<aside class="panel">
  <h2>Estrutura</h2>
  <table class="struct-table"><thead><tr><th>Perna</th><th>Nível</th></tr></thead><tbody>{rows}</tbody></table>
  <p class="legend-note">Payoff ilustrativo no vencimento. Condições oficiais no DIE.</p>
  {range_52w}
  {cfg.get('aside_extra_html', '')}
</aside>
<section class="panel chart-panel">
  <div class="chart-head">
    <div><h2>Payoff ilustrativo</h2><p class="chart-caption">Retorno vs. variação do ativo</p></div>
    <div class="chart-legend"><span><i class="swatch"></i> Estrutura</span><span><i class="swatch asset"></i> Ativo</span><span><i class="swatch" style="background:#1a66b3;border-top:none;height:2px;background:repeating-linear-gradient(90deg,#1a66b3 0 4px,transparent 4px 7px)"></i> PA Research</span></div>
  </div>
  <div class="chart-box" id="chartBox">
    <div class="tooltip" id="tooltip"></div>
    <div class="chart-overlay" id="chartOverlay"></div>
    <svg id="payoffSvg" viewBox="0 0 600 400" preserveAspectRatio="xMidYMid meet">
      <g id="grid"></g>
      <line id="axisZeroX" x1="0" y1="0" x2="0" y2="400" stroke="#c5ced8" stroke-width="1"/>
      <line id="axisZeroY" x1="48" y1="0" x2="552" y2="0" stroke="#c5ced8" stroke-width="1"/>
      <polyline id="assetPath" fill="none" stroke="#8b83a0" stroke-width="2" stroke-dasharray="6 5"/>
      <path id="structPath" fill="none" stroke="{brand}" stroke-width="2.5"/>
      <line id="putKoGap" x1="0" y1="0" x2="0" y2="0" stroke="#0f7a4a" stroke-width="2" stroke-dasharray="4 3" opacity="0"/>
      <line id="callKoGap" x1="0" y1="0" x2="0" y2="0" stroke="{brand}" stroke-width="2" stroke-dasharray="4 3" opacity="0"/>
      <text id="putKoLabel" font-size="11" fill="#0f7a4a" font-weight="700" opacity="0">Put KO</text>
      <text id="callKoLabel" font-size="11" fill="{brand}" font-weight="700" opacity="0">Call vendida</text>
      <line id="researchTargetLine" x1="0" y1="24" x2="0" y2="376" stroke="#1a66b3" stroke-width="1.5" stroke-dasharray="5 4" opacity="0"/>
      <text id="researchTargetLabel" font-size="11" fill="#1a66b3" font-weight="700" opacity="0">PA Research</text>
      <g id="xLabels"></g><g id="yLabels"></g>
      <line id="hoverLine" x1="0" y1="24" x2="0" y2="376" stroke="{brand}" stroke-width="1" opacity="0"/>
      <circle id="hoverStruct" r="5" fill="{brand}" opacity="0"/>
      <circle id="hoverAsset" r="4" fill="#8b83a0" opacity="0"/>
    </svg>
  </div>
  <p class="chart-touch-hint">Arraste no gráfico para simular</p>
      <div class="mobile-sim">
    <div class="sim-label"><span>Spot final</span><output id="spotOutMobile">0%</output></div>
    <input type="range" id="spotSliderMobile" min="{cfg.get('x_min', -50)}" max="{cfg.get('x_max', 80)}" step="0.5" value="0"/>
  </div>
  <div class="zones">{zones}</div>
</section>
<aside class="panel panel-sim">
  <h2>Simulador</h2>
  <div class="sim-label"><span>Variação do ativo</span><output id="spotOut">0%</output></div>
  <input type="range" id="spotSlider" min="{cfg.get('x_min', -50)}" max="{cfg.get('x_max', 80)}" step="0.5" value="0"/>
  <div class="sim-cards">
    <div class="sim-card"><div class="lbl">Ativo</div><div class="val" id="assetVal">0,0%</div></div>
    <div class="sim-card"><div class="lbl">{cfg.get('struct_lbl', 'Estrutura')}</div><div class="val" id="structVal">0,0%</div></div>
    {cfg.get('sim_extra_html', '')}
  </div>
  <div class="regime" id="regimeText">{cfg['regime0']}</div>
  {cfg.get('matrix_html', '')}
</aside>
</div>
<section class="speech-box">
  <h2>Speech comercial</h2>
  {speech}
</section>
{cfg.get('research_insights_html', '')}
<p class="footer-alert">
  <strong>MATERIAL DE USO INTERNO, NÃO ENVIAR AOS CLIENTES</strong><br />
  <strong>PARA INFORMAÇÕES OFICIAIS, ACESSAR O DIE DA OPERAÇÃO DISPONIBILIZADO NO ADMIN BTG</strong>
</p>
</div>
<script>
(function(){{
  var X_MIN={cfg.get('x_min', -50)},X_MAX={cfg.get('x_max', 80)},Y_MIN={cfg.get('y_min', -50)},Y_MAX={cfg.get('y_max', 80)};
  var PAD={{l:48,t:24,r:48,b:24}},VW=600,VH=400;
  var PLOT_W=VW-PAD.l-PAD.r,PLOT_H=VH-PAD.t-PAD.b;
  {js_research}
  {cfg['js_const']}
  function structureReturn(x){{ {cfg['js_fn']} }}
  function regimeFor(x){{ {cfg['js_regime']} }}
  function fmtPct(v,d){{ d=d==null?1:d; var s=v.toFixed(d).replace('.',','); return (v>0?'+':'')+s+'%'; }}
  function xToSvg(x){{ return PAD.l+((x-X_MIN)/(X_MAX-X_MIN))*PLOT_W; }}
  function yToSvg(y){{ return PAD.t+((Y_MAX-y)/(Y_MAX-Y_MIN))*PLOT_H; }}
  function svgToX(px){{ return X_MIN+((px-PAD.l)/PLOT_W)*(X_MAX-X_MIN); }}
  function placeResearchMarker(){{
    if (RESEARCH_X==null) return;
    var x=Math.max(X_MIN,Math.min(X_MAX,RESEARCH_X));
    var px=xToSvg(x);
    var line=document.getElementById('researchTargetLine');
    var lab=document.getElementById('researchTargetLabel');
    line.setAttribute('x1',px); line.setAttribute('x2',px); line.setAttribute('opacity','1');
    lab.setAttribute('x', Math.min(VW-PAD.r-8, px+6));
    lab.setAttribute('y', PAD.t+14);
    lab.textContent = 'PA Research '+fmtPct(RESEARCH_X,1);
    lab.setAttribute('opacity','1');
  }}
  function buildStructD(){{
    var d='',first=true;
    function add(x,y){{ var c=first?'M':'L'; first=false; d+=c+' '+xToSvg(x).toFixed(2)+' '+yToSvg(y).toFixed(2)+' '; }}
    function move(x,y){{ first=true; add(x,y); }}
    {cfg.get('js_build', 'for(var x=X_MIN;x<=X_MAX;x+=0.5) add(x, structureReturn(x));')}
    return d.trim();
  }}
  function buildAsset(){{
    var pts=[];
    for(var x=X_MIN;x<=X_MAX;x+=2){{
      var y=Math.max(Y_MIN,Math.min(Y_MAX,x));
      pts.push(xToSvg(x).toFixed(1)+','+yToSvg(y).toFixed(1));
    }}
    return pts.join(' ');
  }}
  var grid=document.getElementById('grid'),xL=document.getElementById('xLabels'),yL=document.getElementById('yLabels');
  var yStep = Y_MAX - Y_MIN > 120 ? 40 : 20;
  var xStep = X_MAX - X_MIN > 120 ? 40 : 20;
  for(var y=Math.ceil(Y_MIN/yStep)*yStep;y<=Y_MAX;y+=yStep){{
    var py=yToSvg(y);
    grid.innerHTML+='<line x1="48" y1="'+py+'" x2="552" y2="'+py+'" stroke="#e8edf2"/>';
    yL.innerHTML+='<text x="42" y="'+(py+3)+'" font-size="11" text-anchor="end" fill="#5c6b7a">'+y+'%</text>';
  }}
  for(var x=Math.ceil(X_MIN/xStep)*xStep;x<=X_MAX;x+=xStep){{
    var px=xToSvg(x);
    grid.innerHTML+='<line x1="'+px+'" y1="24" x2="'+px+'" y2="376" stroke="#e8edf2"/>';
    xL.innerHTML+='<text x="'+px+'" y="392" font-size="11" text-anchor="middle" fill="#5c6b7a">'+x+'%</text>';
  }}
  document.getElementById('axisZeroX').setAttribute('x1',xToSvg(0));
  document.getElementById('axisZeroX').setAttribute('x2',xToSvg(0));
  document.getElementById('axisZeroY').setAttribute('y1',yToSvg(0));
  document.getElementById('axisZeroY').setAttribute('y2',yToSvg(0));
  document.getElementById('structPath').setAttribute('d',buildStructD());
  document.getElementById('assetPath').setAttribute('points',buildAsset());
  {"if (true) {" if cfg.get("ko_markers") else "if (false) {"}
    if (typeof L === 'number') {{
      var pL=document.getElementById('putKoGap'), pT=document.getElementById('putKoLabel');
      pL.setAttribute('x1', xToSvg(L)); pL.setAttribute('x2', xToSvg(L));
      pL.setAttribute('y1', yToSvg(L)); pL.setAttribute('y2', yToSvg(0));
      pL.setAttribute('opacity', '1');
      pT.setAttribute('x', xToSvg(L) + 6); pT.setAttribute('y', yToSvg(0) - 8);
      pT.textContent = 'Put KO · proteção 0%';
      pT.setAttribute('opacity', '1');
    }}
    if (typeof H === 'number') {{
      var cL=document.getElementById('callKoGap'), cT=document.getElementById('callKoLabel');
      var peakY = (typeof PEAK === 'number') ? PEAK : ((typeof CAP === 'number') ? CAP : (2 * H));
      cL.setAttribute('x1', xToSvg(H)); cL.setAttribute('x2', xToSvg(H));
      cL.setAttribute('y1', yToSvg(peakY)); cL.setAttribute('y2', yToSvg(0));
      cL.setAttribute('opacity', '1');
      cT.setAttribute('x', Math.max(48, xToSvg(H) - 72)); cT.setAttribute('y', yToSvg(peakY) - 8);
      cT.textContent = {json.dumps(cfg.get("ko_call_label") or "Call vanilla · teto")};
      cT.setAttribute('opacity', '1');
    }}
  }}
  function showAt(x){{
    x=Math.max(X_MIN,Math.min(X_MAX,x));
    var ys=structureReturn(x);
    document.getElementById('spotOut').textContent=fmtPct(x);
    document.getElementById('spotOutMobile').textContent=fmtPct(x);
    document.getElementById('spotSlider').value=x;
    document.getElementById('spotSliderMobile').value=x;
    var av=document.getElementById('assetVal'),sv=document.getElementById('structVal');
    av.textContent=fmtPct(x); av.className='val '+(x>0?'pos':x<0?'neg':'');
    sv.textContent=fmtPct(ys); sv.className='val '+(ys>0?'pos':ys<0?'neg':'');
    var pv=document.getElementById('premVal');
    if (pv && typeof COST === 'number' && COST !== 0) {{
      var rp = (ys / COST) * 100;
      pv.textContent = fmtPct(rp, 0);
      pv.className = 'val ' + (rp > 0 ? 'pos' : rp < 0 ? 'neg' : '');
    }}
    var cv=document.getElementById('cdiVal');
    var cdiTip='';
    if (cv && typeof CDI_PERIOD === 'number' && CDI_PERIOD !== 0) {{
      var cp = (ys / CDI_PERIOD) * 100;
      cv.textContent = fmtPct(cp, 0);
      cv.className = 'val ' + (cp > 0 ? 'pos' : cp < 0 ? 'neg' : '');
      cdiTip = '<div class="row"><span>% do CDI</span><span>'+fmtPct(cp,0)+'</span></div>';
    }}
    document.getElementById('regimeText').textContent=regimeFor(x);
    var px=xToSvg(x);
    document.getElementById('hoverLine').setAttribute('x1',px);
    document.getElementById('hoverLine').setAttribute('x2',px);
    document.getElementById('hoverLine').setAttribute('opacity','1');
    document.getElementById('hoverStruct').setAttribute('cx',px);
    document.getElementById('hoverStruct').setAttribute('cy',yToSvg(ys));
    document.getElementById('hoverStruct').setAttribute('opacity','1');
    document.getElementById('hoverAsset').setAttribute('cx',px);
    document.getElementById('hoverAsset').setAttribute('cy',yToSvg(Math.max(Y_MIN,Math.min(Y_MAX,x))));
    document.getElementById('hoverAsset').setAttribute('opacity','1');
    var tip=document.getElementById('tooltip');
    tip.innerHTML='<div class="t-title">Spot '+fmtPct(x)+'</div><div class="row"><span>Ativo</span><span>'+fmtPct(x)+'</span></div><div class="row"><span>{cfg.get('struct_lbl', 'Estrutura')}</span><span>'+fmtPct(ys)+'</span></div>'+(typeof COST==='number' && COST!==0 ? '<div class="row"><span>Sobre o prêmio</span><span>'+fmtPct((ys/COST)*100,0)+'</span></div>' : '')+cdiTip;
    tip.className='tooltip on';
    tip.style.left=px+'px'; tip.style.top=yToSvg(ys)+'px';
  }}
  document.getElementById('spotSlider').addEventListener('input',function(e){{ showAt(+e.target.value); }});
  document.getElementById('spotSliderMobile').addEventListener('input',function(e){{ showAt(+e.target.value); }});
  var ov=document.getElementById('chartOverlay');
  function fromEvt(e){{
    var r=ov.getBoundingClientRect();
    var cx=(e.touches?e.touches[0].clientX:e.clientX)-r.left;
    showAt(svgToX(cx/r.width*VW));
  }}
  ov.addEventListener('pointerdown',fromEvt);
  ov.addEventListener('pointermove',function(e){{ if(e.buttons||e.pressure) fromEvt(e); else fromEvt(e); }});
  placeResearchMarker();
  var btnPa=document.getElementById('btnResearchTarget');
  if (btnPa && RESEARCH_X!=null) {{
    btnPa.addEventListener('click', function(){{
      showAt(RESEARCH_X);
      placeResearchMarker();
      var box=document.getElementById('chartBox');
      if (box) box.scrollIntoView({{behavior:'smooth',block:'center'}});
    }});
  }}
  showAt(0);
}})();
</script>
</body>
</html>
"""


def make_soc(t, fixing, strike, ko, _bid, backtest=None, prazo_dc=None):
    if prazo_dc is None:
        prazo_dc = max(1, (fixing - REF).days)
    prazo = f"{prazo_dc}dc"
    venc = fixing.strftime("%d/%m/%Y")
    ko_var = ko - 100
    # Cupom = lock strike−100 (PDF); bid da book NÃO entra no payoff nem na UI.
    cupom = round(strike - 100, 2)
    slug = slugify("soc", t, prazo)
    # No PDF: SPCX34 marca —* (sem janelas). Demais sem número = não publicado.
    no_windows = {"SPCX34"}
    if backtest is None and t in no_windows:
        bt_lbl = "—*"
        bt_note = "Sem janelas suficientes no material"
        bt_speech = "Backtest (barreira) indisponível: ativo ainda sem janelas suficientes no material."
        speech_close = "Material de uso interno — condições no DIE. * Sem janelas suficientes para calcular backtest."
    elif backtest is None:
        bt_lbl = "—"
        bt_note = "Não publicado no material desta semana"
        bt_speech = "Backtest (barreira) não publicado no material desta semana."
        speech_close = "Material de uso interno — condições no DIE."
    else:
        bt_lbl = f"{backtest:.0f}%"
        bt_note = "Histórico de toque da barreira"
        bt_speech = f"Backtest (barreira): {bt_lbl} das janelas históricas tocaram a barreira {ko:.0f}% (material da prateleira)."
        speech_close = "Material de uso interno — condições no DIE."
    pills = [
        ("Ativo", t),
        ("Prazo", prazo),
        ("Vencimento", venc),
        ("Strike", f"{strike:.2f}%"),
        ("KO", f"{ko:.0f}%"),
        ("Cupom", f"{cupom:.2f}%"),
        ("Backtest (barreira)", bt_lbl),
    ]
    y_pad = max(8, int(math.ceil(cupom / 5.0) * 5) + 5)
    return slug, {
        "title": f"SOC {t}",
        "h1": "SOC",
        "ticker": t,
        "dot": "SOC",
        "brand": "#0d6e6e",
        "subtitle": f"Stock or Coupon sobre {t}: cupom se a barreira de queda não for atingida; se KO, acompanha o ativo.",
        "pills": pills,
        "highlights": [
            ("Prazo", prazo, f"Vencimento {venc}"),
            ("Cupom", f"+{cupom:.2f}%", "Se barreira não for atingida"),
            ("KO", f"{ko:.0f}%", f"Abaixo de {ko_var:.0f}%: acompanha o ativo"),
            ("Strike", f"{strike:.2f}%", "Put KO / Call KO"),
            ("Backtest (barreira)", bt_lbl, bt_note),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put KO', f"{strike:.2f}% · barreira {ko:.0f}%"),
            ('<span class="tag s">S</span> Call KO', f"{strike:.2f}% · barreira {ko:.0f}%"),
        ],
        "zones": [
            (f"≤ {ko_var:.0f}%", "Put/Call KO nocauteados — acompanha o ativo 1:1."),
            (f"> {ko_var:.0f}%", f"Cupom fixo +{cupom:.2f}% (SOC)."),
            ("Ideia", "Fluxo de cupom com risco de conversão se cair forte."),
        ],
        "regime0": f"Acima da barreira: cupom +{cupom:.2f}%.",
        "speech": [
            ("Para quem", f"Cliente que quer cupom curto em {t}, aceitando risco de exposição se o papel cair além da barreira."),
            ("Como encaixa", f"SOC · {prazo} (venc. {venc}). Sem KO: cupom +{cupom:.2f}%. Com KO ({ko:.0f}%): acompanha o ativo. {bt_speech}"),
            ("Fechamento", speech_close),
        ],
        "x_min": min(-30, int(ko_var) - 10),
        "x_max": 40,
        "y_min": min(-30, int(ko_var) - 10),
        "y_max": y_pad,
        "js_const": f"var KO_VAR={ko_var}, CUPON={cupom};",
        "js_fn": "if (x <= KO_VAR) return x; return CUPON;",
        "js_regime": f"if (x <= KO_VAR) return 'KO: acompanha o ativo.'; return 'Cupom SOC +{cupom:.2f}%.';",
    }


def make_car(t, fixing, put_strike, ko_down, call_strike, ko_up, _bid):
    """Cupom Alto Retorno: SOC + call KO de alta. Bid não entra no payoff nem na página.

    Abaixo da barreira de queda, acompanha o ativo. No meio, cupom (strike da put − 100)
    e, acima do strike da call, soma essa alta. No KO de alta a call sai e fica só o cupom.
    """
    prazo_dc = max(1, (fixing - REF).days)
    prazo = f"{prazo_dc}dc"
    venc = fixing.strftime("%d/%m/%Y")
    dn_var = round(ko_down - 100, 2)
    up_var = round(ko_up - 100, 2)
    call_k = round(call_strike - 100, 2)
    cupom = round(put_strike - 100, 2)
    peak = round(cupom + (up_var - call_k), 2)
    slug = slugify("car", t, prazo)
    put_lbl, dn_lbl = fmt_lvl(put_strike), fmt_lvl(ko_down)
    call_lbl, up_lbl = fmt_lvl(call_strike), fmt_lvl(ko_up)
    cupom_lbl = f"+{cupom:.2f}%"
    peak_lbl = fmt_pct(peak)
    return slug, {
        "title": f"Cupom Alto Retorno {t}",
        "h1": "Cupom Alto Retorno",
        "ticker": t,
        "dot": "CAR",
        "brand": "#9a3412",
        "subtitle": (
            f"Cupom de {cupom_lbl} em {t} se a barreira de {dn_lbl} não for atingida. "
            f"Até o KO de alta em {up_lbl}, soma a alta acima de {call_lbl}. "
            f"No KO de alta, a call sai e fica só o cupom. Abaixo de {dn_lbl}, acompanha o ativo."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Vencimento", venc),
            ("Cupom", f"{cupom:.2f}%"),
            ("KO queda", dn_lbl),
            ("KO alta", up_lbl),
        ],
        "highlights": [
            ("Prazo", prazo, f"Vencimento {venc}"),
            ("Cupom", cupom_lbl, f"Se a barreira de {dn_lbl} não for atingida"),
            ("Até o KO", peak_lbl, "Ganho máximo"),
            ("No KO de alta", cupom_lbl, "Permanece o cupom"),
            ("KO de queda", dn_lbl, f"Abaixo de {dn_var:.0f}%: acompanha o ativo"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put KO', f"{put_lbl} · barreira {dn_lbl}"),
            ('<span class="tag s">S</span> Call KO', f"{put_lbl} · barreira {dn_lbl}"),
            ('<span class="tag b">B</span> Call KO', f"{call_lbl} · barreira {up_lbl}"),
        ],
        "zones": [
            (f"≤ {dn_var:.0f}%", "Put e call de baixa nocauteados — acompanha o ativo 1:1."),
            (f"{dn_var:.0f}% → {fmt_pct(call_k) if call_k else '0%'}", f"Cupom fixo {cupom_lbl}."),
            (f"{fmt_pct(call_k) if call_k else '0%'} → {fmt_pct(up_var)}", f"Cupom + a alta acima de {call_lbl} (máx. {peak_lbl})."),
            (f"≥ {fmt_pct(up_var)}", f"KO de alta ({up_lbl}): permanece o cupom {cupom_lbl}."),
        ],
        "regime0": f"Entre as barreiras: cupom {cupom_lbl}, mais a alta até {up_lbl}.",
        "speech": [
            (
                "Para quem",
                f"Cliente que quer cupom em {t} e ainda participar da alta até {up_lbl}, aceitando ficar com o ativo se cair além de {dn_lbl}.",
            ),
            (
                "Como encaixa",
                f"Cupom Alto Retorno · {prazo} (venc. {venc}). Sem KO de queda: cupom {cupom_lbl}. "
                f"Acima de {call_lbl} e antes de {up_lbl}: soma a alta. No KO de alta, volta ao cupom. "
                f"Abaixo de {dn_lbl}: acompanha o ativo.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": -30,
        "x_max": max(40, int(math.ceil(up_var)) + 15),
        "y_min": -30,
        "y_max": max(40, int(math.ceil(peak / 5.0) * 5) + 10),
        "js_const": f"var KO_DN={dn_var}, KO_UP={up_var}, CALL_K={call_k}, CUPON={cupom}, PEAK={peak};",
        "js_fn": "if (x <= KO_DN) return x; if (x >= KO_UP) return CUPON; if (x <= CALL_K) return CUPON; return CUPON + (x - CALL_K);",
        "js_regime": (
            "if (x <= KO_DN) return 'KO de queda: acompanha o ativo.'; "
            "if (x >= KO_UP) return 'KO de alta: permanece o cupom +'+CUPON.toFixed(2).replace('.',',')+'%.'; "
            "if (x <= CALL_K) return 'Cupom +'+CUPON.toFixed(2).replace('.',',')+'%.'; "
            "return 'Ganho máximo +'+PEAK.toFixed(2).replace('.',',')+'%.';"
        ),
        "js_build": """
    for (var x = X_MIN; x <= KO_DN; x += 0.5) add(x, x);
    for (var x2 = KO_DN + 0.5; x2 < KO_UP; x2 += 0.5) add(x2, structureReturn(x2));
    add(KO_UP - 0.01, PEAK);
    add(KO_UP, CUPON);
    for (var x3 = KO_UP + 0.5; x3 <= X_MAX; x3 += 0.5) add(x3, CUPON);
""",
    }


def make_sh(t, fixing, put, call, ki, _bid):
    prazo = months_label(fixing)
    floor = put - 100
    cap = call - 100
    ki_var = ki - 100
    put_lbl = fmt_lvl(put)
    call_lbl = fmt_lvl(call)
    ki_lbl = fmt_lvl(ki)
    slug = slugify("smart-hedge", t, f"put{int(put)}", prazo.replace(" ", ""))
    return slug, {
        "title": f"Smart Hedge {t}",
        "h1": "Smart Hedge",
        "ticker": t,
        "dot": "SH",
        "brand": "#007e33",
        "subtitle": f"Smart Hedge sobre {t}: piso na queda, participação 1:1 até a barreira KI; se KI, retorno limitado ao strike da call.",
        "pills": [("Ativo", t), ("Prazo", prazo), ("Put", put_lbl), ("Call", call_lbl), ("KI", ki_lbl)],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Piso", f"{floor:+.0f}%", f"Put {put_lbl}"),
            ("Barreira KI", ki_lbl, f"+{ki_var:.1f}%".replace(".", ",")),
            ("Teto se KI", f"{cap:+.0f}%", f"Call {call_lbl}"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put', put_lbl),
            ('<span class="tag s">S</span> Call KI', f"{call_lbl} · barreira {ki_lbl}"),
        ],
        "zones": [
            ("Queda", f"Piso {floor:+.0f}% (put)."),
            (f"Até +{ki_var:.0f}%", "Acompanha o ativo 1:1."),
            (f"≥ +{ki_var:.0f}%", f"KI: retorno limitado a {cap:+.0f}%."),
        ],
        "regime0": "Entre o piso e a barreira: participa 1:1.",
        "speech": [
            ("Para quem", f"Cliente construtivo em {t} no horizonte de {prazo}, com proteção na queda."),
            ("Como encaixa", f"Put {put_lbl} · call {call_lbl} KI em {ki_lbl} · prazo {prazo}."),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": min(-50, int(floor) - 15),
        "x_max": max(80, int(ki_var) + 25),
        "y_min": min(-50, int(floor) - 15),
        "y_max": max(80, int(ki_var) + 25, int(cap) + 20),
        "js_const": f"var PUT={put}, CALL={call}, KI={ki};",
        "js_fn": "var st=100+x; var r=st+Math.max(PUT-st,0)-(st>=KI?Math.max(st-CALL,0):0)-100; return r;",
        "js_regime": f"var st=100+x; if(st>=KI) return 'KI: teto {cap:+.0f}%.'; if(x<=(PUT-100)) return 'Piso da put.'; return 'Participa 1:1.';",
    }


def make_smart_coupon(t, fixing, put, call_ki, ki):
    """Put acima de 100 e call KI no mesmo strike. Sem bid.

    Abaixo da put, e também se a barreira for atingida, fica o cupom (put − 100).
    Entre a put e a barreira, acompanha o ativo.
    """
    prazo = months_label(fixing)
    cupom = round(put - 100, 2)
    H = round(ki - 100, 2)
    peak = round(H - 0.01, 2)
    put_lbl, call_lbl, ki_lbl = fmt_lvl(put), fmt_lvl(call_ki), fmt_lvl(ki)
    cupom_lbl = fmt_pct(cupom).replace(",00%", "%")
    peak_lbl = fmt_pct(peak)
    slug = slugify("smart-coupon", t, f"ki{int(round(ki))}", prazo.replace(" ", ""))
    note = ""
    if t == "ANTH34":
        note = """
<section class="panel asset-note">
  <h2>O papel</h2>
  <p>ANTH34 é o BDR da Anthropic, a empresa do Claude. A ação estreou na Nasdaq em 19/11/2026, sob o código ANT, na paridade de 1 ação para 8 recibos.</p>
  <p><a class="research-link" href="../../leituras/Empiricus-Anthropic-da-origem-a-fronteira.pdf" target="_blank" rel="noopener noreferrer">Relatório Empiricus <span class="arrow" aria-hidden="true">→</span></a></p>
</section>
"""
    return slug, {
        "title": f"Smart Coupon {t}",
        "h1": "Smart Coupon",
        "ticker": t,
        "dot": "SC",
        "brand": "#6b3fa0",
        "subtitle": (
            f"Smart Coupon sobre {t}: cupom de {cupom_lbl}. Até a barreira de {ki_lbl}, acompanha o ativo, "
            f"com ganho máximo de {peak_lbl}. Na barreira, volta ao cupom."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Cupom", cupom_lbl),
            ("Barreira", ki_lbl),
            ("Máx.", peak_lbl),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Cupom", cupom_lbl, f"Put {put_lbl}"),
            ("Até a barreira", peak_lbl, "Ganho máximo"),
            ("Na barreira", cupom_lbl, f"Volta ao cupom em {ki_lbl}"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put', put_lbl),
            ('<span class="tag s">S</span> Call KI', f"{call_lbl} · barreira {ki_lbl}"),
        ],
        "zones": [
            (f"≤ {put_lbl}", f"Fica o cupom de {cupom_lbl}."),
            (f"{put_lbl} → {ki_lbl}", f"Acompanha o ativo, até {peak_lbl}."),
            (f"≥ {ki_lbl}", f"Barreira atingida. Volta ao cupom de {cupom_lbl}."),
        ],
        "regime0": f"Até a barreira, acompanha o ativo. Nas pontas, cupom de {cupom_lbl}.",
        "speech": [
            (
                "Para quem",
                f"Cliente construtivo em {t} ({prazo}) que quer um cupom de {cupom_lbl} e participar da alta até {ki_lbl}.",
            ),
            (
                "Como encaixa",
                f"Smart Coupon · put {put_lbl} · call {call_lbl} com barreira em {ki_lbl}. "
                f"Abaixo da put, e também na barreira, o resultado volta ao cupom.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "asset_html": note,
        "x_min": -30,
        "x_max": max(40, int(math.ceil(H)) + 15),
        "y_min": -10,
        "y_max": max(40, int(math.ceil(peak / 5.0) * 5) + 10),
        "js_const": f"var PUT={put}, CALL={call_ki}, KI={ki}, CUPON={cupom}, H={H}, PEAK={peak};",
        "js_fn": "var st=100+x; return st+Math.max(PUT-st,0)-(st>=KI?Math.max(st-CALL,0):0)-100;",
        "js_regime": (
            "if (x >= H) return 'Barreira: volta ao cupom de +'+CUPON.toFixed(2).replace('.',',')+'%.'; "
            "if (x <= PUT-100) return 'Cupom de +'+CUPON.toFixed(2).replace('.',',')+'%.'; "
            "return 'Acompanha o ativo.';"
        ),
        "js_build": """
    for (var x = X_MIN; x < H; x += 0.5) add(x, structureReturn(x));
    add(H - 0.01, PEAK);
    add(H, CUPON);
    for (var x2 = H + 0.5; x2 <= X_MAX; x2 += 0.5) add(x2, CUPON);
""",
    }


def _dolb_parity_html() -> str:
    """DOLB11 x dólar à vista, últimos 12 meses, base 100. Só na ficha do ETF."""
    path = ROOT / "_dolb_fx.json"
    if not path.exists():
        return ""
    raw = json.loads(path.read_text(encoding="utf-8"))
    dolb, usd, dates = raw["dolb"], raw["usd"], raw["t"]
    n = len(dates)
    if n < 2 or len(dolb) != n or len(usd) != n:
        return ""
    b0, u0 = float(dolb[0]), float(usd[0])
    if b0 <= 0 or u0 <= 0:
        return ""
    yb = [100.0 * float(v) / b0 for v in dolb]
    yu = [100.0 * float(v) / u0 for v in usd]
    lo = min(min(yb), min(yu))
    hi = max(max(yb), max(yu))
    span = hi - lo or 1.0
    lo -= span * 0.14
    hi += span * 0.14
    W, H = 640, 250
    L, R, T, B = 44, 14, 12, 28
    pw, ph = W - L - R, H - T - B

    def xy(i: int, y: float) -> tuple[float, float]:
        x = L + pw * i / (n - 1)
        yy = T + ph * (1 - (y - lo) / (hi - lo))
        return x, yy

    def line(ys: list[float]) -> str:
        return " ".join(
            ("M" if i == 0 else "L") + f"{xy(i, y)[0]:.1f},{xy(i, y)[1]:.1f}"
            for i, y in enumerate(ys)
        )

    step = 5.0 if (hi - lo) > 16 else 2.0
    tick = math.ceil(lo / step) * step
    grids = []
    while tick < hi - 0.2:
        y = xy(0, tick)[1]
        grids.append(
            f'<line x1="{L}" y1="{y:.1f}" x2="{W - R}" y2="{y:.1f}" stroke="#e2e8f0" stroke-width="1"/>'
            f'<text x="{L - 8}" y="{y + 3:.1f}" text-anchor="end" font-size="11" fill="#64748b">{tick:.0f}</text>'
        )
        tick += step
    y100 = xy(0, 100)[1]
    base = (
        f'<line x1="{L}" y1="{y100:.1f}" x2="{W - R}" y2="{y100:.1f}" '
        f'stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3"/>'
    )
    meses = "jan fev mar abr mai jun jul ago set out nov dez".split()

    def rotulo(iso: str) -> str:
        ano, mes, _dia = iso.split("-")
        return f"{meses[int(mes) - 1]}/{ano[2:]}"

    labels = []
    for i in (0, n // 4, n // 2, 3 * n // 4, n - 1):
        x = xy(i, 100)[0]
        anchor = "start" if i == 0 else ("end" if i == n - 1 else "middle")
        labels.append(
            f'<text x="{x:.1f}" y="{H - 8}" text-anchor="{anchor}" font-size="11" fill="#64748b">{rotulo(dates[i])}</text>'
        )
    def var_lbl(a: float, b: float) -> str:
        p = (b / a - 1) * 100
        sinal = "+" if p >= 0 else "−"
        return sinal + f"{abs(p):.1f}".replace(".", ",") + "%"

    dolb_lbl, usd_lbl = var_lbl(b0, float(dolb[-1])), var_lbl(u0, float(usd[-1]))
    ini, fim = dates[0], dates[-1]
    def br(iso: str) -> str:
        ano, mes, dia = iso.split("-")
        return f"{dia}/{mes}/{ano}"

    svg = f"""<svg viewBox="0 0 {W} {H}" role="img" aria-label="DOLB11 e dólar à vista, base 100, de {br(ini)} a {br(fim)}">
{''.join(grids)}{base}
<path d="{line(yu)}" fill="none" stroke="#1a66b3" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"/>
<path d="{line(yb)}" fill="none" stroke="#0B6E4F" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"/>
{''.join(labels)}
</svg>"""
    return f"""
<section class="panel asset-note">
  <div class="chart-head">
    <div>
      <h2>Paridade · 12 meses</h2>
      <p class="chart-caption">As duas séries começam em 100, para comparar o caminho. Janela de {br(ini)} a {br(fim)}.</p>
    </div>
    <div class="chart-legend">
      <span><i class="swatch" style="background:#0B6E4F"></i> DOLB11 {dolb_lbl}</span>
      <span><i class="swatch" style="background:#1a66b3"></i> Dólar à vista {usd_lbl}</span>
    </div>
  </div>
  <div class="parity-box">{svg}</div>
  <p class="legend-note">Fechamentos do ETF e do câmbio USD/BRL à vista. O fundo busca o índice de futuros de dólar, com rolagem mensal, e não o câmbio à vista. A distância entre as linhas é essa diferença.</p>
</section>
"""


def make_smart_up(t, fixing, put, call_ki, ki, call_ko, ko, _bid):
    """Smart Up: ativo + put + call KO comprada + call KI vendida. Bid não entra.

    Abaixo da put, o piso é o strike. Até a barreira, a call comprada acelera a alta.
    Na barreira a call sai, a call vendida entra e o retorno volta ao piso.
    """

    def payoff(x: float) -> float:
        st = 100 + x
        r = st + max(put - st, 0.0)
        if st < ko:
            r += max(st - call_ko, 0.0)
        if st >= ki:
            r -= max(st - call_ki, 0.0)
        return r - 100

    prazo = months_label(fixing)
    floor = round(put - 100, 2)
    bar = min(ko, ki)
    peak = round(payoff((bar - 100) - 0.01), 2)
    cap = round(payoff(bar - 100), 2)
    put_lbl, ko_lbl = fmt_lvl(put), fmt_lvl(bar)
    floor_lbl, peak_lbl, cap_lbl = fmt_pct(floor), fmt_pct(peak), fmt_pct(cap)
    slug = slugify("smart-up", t, f"ki{int(bar)}", prazo.replace(" ", ""))
    asset_html = ""
    if t == "DOLB11":
        asset_html = """
<section class="panel asset-note">
  <h2>O ETF</h2>
  <p>DOLB11 é a cota do BTG Pactual Reference S&amp;P/B3 Cambial Fundo de Índice. O fundo busca refletir, antes de taxas e despesas, o S&amp;P/B3 BRL-USD Mini Futures Index: o desempenho dos futuros de dólar contra o real, com rolagem mensal.</p>
  <p>110% e 137% são percentuais sobre o fechamento do dia da reserva. A cotação de hoje não é o strike.</p>
  <p><a class="research-link" href="https://www.btgpactual.com/asset-management/etf-dolar" target="_blank" rel="noopener noreferrer">Site da asset <span class="arrow" aria-hidden="true">→</span></a></p>
</section>
""" + _dolb_parity_html()
    return slug, {
        "title": f"Smart Up {t}",
        "h1": "Smart Up",
        "ticker": t,
        "dot": "SU",
        "brand": "#0B6E4F",
        "subtitle": (
            f"Smart Up sobre {t}: piso de {floor_lbl}, na put {put_lbl}. "
            f"De {put_lbl} até {ko_lbl}, a alta acima da put é dobrada (2×). "
            f"Ganho máximo de {peak_lbl}. Se a barreira for atingida, volta ao piso."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Piso", put_lbl),
            ("Barreira", ko_lbl),
            ("Máx.", peak_lbl),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Piso", floor_lbl, f"Put {put_lbl}"),
            ("Até a barreira", peak_lbl, "Ganho máximo"),
            ("Na barreira", cap_lbl, f"Se atingir {ko_lbl}"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put', put_lbl),
            ('<span class="tag b">B</span> Call KO', f"{fmt_lvl(call_ko)} · barreira {fmt_lvl(ko)}"),
            ('<span class="tag s">S</span> Call KI', f"{fmt_lvl(call_ki)} · barreira {fmt_lvl(ki)}"),
        ],
        "zones": [
            (f"≤ {floor:+.0f}%", f"Piso {floor_lbl}."),
            (f"{floor:+.0f}% → {fmt_pct(bar - 100)}", f"Alta acelerada (2×), até o ganho máximo de {peak_lbl}."),
            (f"≥ {fmt_pct(bar - 100)}", f"Barreira atingida: volta ao piso {cap_lbl}."),
        ],
        "regime0": f"Até a barreira de {ko_lbl}, ganho máximo {peak_lbl}. Na barreira, permanece o piso.",
        "speech": [
            (
                "Para quem",
                f"Cliente construtivo em {'dólar' if t == 'DOLB11' else t} ({prazo}) que quer acelerar a alta e aceita voltar ao piso se a barreira for atingida.",
            ),
            (
                "Como encaixa",
                f"Smart Up · put {put_lbl} · call KO {fmt_lvl(call_ko)} com barreira {fmt_lvl(ko)} · "
                f"call KI {fmt_lvl(call_ki)} em {fmt_lvl(ki)}. Ganho máximo {peak_lbl}. Na barreira, piso {cap_lbl}.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": -30,
        "x_max": max(50, int(math.ceil(bar - 100)) + 20),
        "y_min": -30,
        "y_max": max(40, int(math.ceil(peak / 5.0) * 5) + 10),
        "js_const": (
            f"var PUT={put}, CALLKO={call_ko}, CALLKI={call_ki}, KO={ko}, KI={ki}, "
            f"PEAK={peak}, CAP={cap}, FLOOR={floor};"
        ),
        "js_fn": (
            "var st=100+x; var r=st+Math.max(PUT-st,0); "
            "if(st<KO) r+=Math.max(st-CALLKO,0); "
            "if(st>=KI) r-=Math.max(st-CALLKI,0); "
            "return r-100;"
        ),
        "js_regime": (
            "var st=100+x; "
            "if(st>=KO || st>=KI) return 'Na barreira: volta ao piso '+CAP.toFixed(2).replace('.',',')+'%.'; "
            "if(st<=PUT) return 'Piso '+FLOOR.toFixed(2).replace('.',',')+'%.'; "
            "return 'Até a barreira: ganho máximo '+PEAK.toFixed(2).replace('.',',')+'%.';"
        ),
        "js_build": """
    var BAR=Math.min(KO,KI)-100;
    for (var x = X_MIN; x < BAR; x += 0.5) add(x, structureReturn(x));
    add(BAR - 0.01, structureReturn(BAR - 0.01));
    add(BAR, structureReturn(BAR));
    for (var x2 = BAR + 0.5; x2 <= X_MAX; x2 += 0.5) add(x2, structureReturn(x2));
""",
        "asset_html": asset_html,
    }


def make_acel_ko_ativo(t, fixing, buy_call, ko_pct, sell_call, _bid):
    """Aceleradora KO com Ativo (DIE): ativo + Call UO stk B / KO H + Call vendida stk H.

    Sem KO: abaixo de B acompanha 1:1; entre B e H retorno = 2x−B (pico ≈ 2H−B).
    Com KO: Call UO some; acima de H o ganho fica limitado a H (cliff do pico para H).
    """
    prazo = months_label(fixing)
    H = round(ko_pct - 100, 2)
    B = round(buy_call - 100, 2)
    peak = round(2 * H - B, 2)  # ganho máx. se KO não for atingido (justo abaixo da barreira)
    cap_ko = H  # se KO atingido e spot ≥ H: limitado ao nível do KO
    slug = slugify("aceleradora-ko-ativo", t, prazo.replace(" ", ""))
    kh, kb, ks = fmt_lvl(ko_pct), fmt_lvl(buy_call), fmt_lvl(sell_call)
    peak_lbl = fmt_pct(peak)
    cap_lbl = fmt_pct(cap_ko)
    b_lbl = fmt_pct(B) if B != 0 else "0%"
    return slug, {
        "title": f"Aceleradora KO com Ativo {t}",
        "h1": "Aceleradora KO com Ativo",
        "ticker": t,
        "dot": "AK",
        "brand": "#1a5f9e",
        "subtitle": (
            f"Alavanca a alta de {t} até o KO {kh}: ganho máximo {peak_lbl} se a barreira não for atingida. "
            f"Caso a alta ultrapasse {kh}, o ganho fica limitado a {cap_lbl}. Na queda, acompanha o ativo."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Alta", "2×"),
            ("Call KO", kb),
            ("KO", kh),
            ("Máx.", peak_lbl),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Alta", "2×", f"Acima de {kb} até o KO — máx. {peak_lbl}"),
            ("No KO", cap_lbl, f"Barreira atingida: limitado a {kh}"),
            ("Queda", "1:1", "Acompanha o ativo"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Call KO', f"stk {kb} · barreira {kh}"),
            ('<span class="tag s">S</span> Call', f"stk {ks}"),
        ],
        "zones": [
            (f"< {b_lbl}" if B > 0 else "< 0%", "Acompanha o ativo 1:1."),
            (
                f"{b_lbl} → {fmt_pct(H)}" if B > 0 else f"0% → {fmt_pct(H)}",
                f"KO não atingido: retorno = 2× a alta − {kb} (máx. {peak_lbl}).",
            ),
            (f"≥ {fmt_pct(H)}", f"KO atingido: ganho limitado a {cap_lbl}."),
        ],
        "regime0": (
            f"Sem KO: 2× acima de {kb} até {peak_lbl}. "
            f"Com KO {kh}: cliff — ganho limitado a {cap_lbl}."
        ),
        "speech": [
            (
                "Para quem",
                f"Cliente construtivo em {t} ({prazo}) que quer alavancar a alta com teto no KO, aceitando acompanhar o ativo na queda.",
            ),
            (
                "Como encaixa",
                f"Aceleradora KO com Ativo: Call KO stk {kb} (barreira {kh}) + Call vendida stk {ks}. "
                f"Sem KO, ganho até {peak_lbl}; se a barreira for atingida, limitado a {cap_lbl}.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": -40,
        "x_max": max(80, int(H) + 30),
        "y_min": -40,
        "y_max": max(40, int(math.ceil(peak / 5.0) * 5) + 10),
        "ko_markers": True,
        "ko_call_label": f"KO · máx {peak_lbl} → {cap_lbl}",
        "js_const": f"var H={H}, B={B}, PEAK={peak}, CAP={cap_ko};",
        # DIE: abaixo de B = 1:1; B→H = 2x−B; ≥H (KO) = H (cliff do PEAK para CAP).
        "js_fn": "if (x < B) return x; if (x < H) return 2*x - B; return CAP;",
        "js_regime": (
            "if (x < B) return 'Abaixo da Call KO: acompanha o ativo 1:1.'; "
            "if (x < H) return 'KO não atingido: alta acelerada (2×) — até '+PEAK.toFixed(2).replace('.',',')+'%.'; "
            "return 'KO atingido: ganho limitado a '+CAP.toFixed(2).replace('.',',')+'%.';"
        ),
        "js_build": """
    for (var x = X_MIN; x <= B; x += 0.5) add(x, x);
    for (var x2 = B + 0.5; x2 < H; x2 += 0.5) add(x2, 2 * x2 - B);
    add(H - 0.01, PEAK);
    add(H, CAP);
    for (var x3 = H + 0.5; x3 <= X_MAX; x3 += 0.5) add(x3, CAP);
""",
    }


def make_put_financiada(t, fixing, buy_call, buy_put, sell_call, _bid):
    """Put Financiada com Ativo. Bid não entra no payoff nem na página.

    Ativo + put comprada + call comprada + call vendida mais baixa.
    Abaixo da call comprada o resultado fica no piso (largura do call spread).
    Acima, acompanha o ativo descontada essa mesma largura. Put corta perda extra.
    """
    prazo = months_label(fixing)
    c = round(buy_call - 100, 2)
    p = round(buy_put - 100, 2)
    k = round(sell_call - 100, 2)
    gap = round(c - k, 2)
    floor = round(p, 2) if abs(p - k) < 0.05 else round(-gap, 2)
    be = round(gap, 2)
    slug = slugify("put-financiada-ativo", t, prazo.replace(" ", ""))
    call_b, put_b, call_s = fmt_lvl(buy_call), fmt_lvl(buy_put), fmt_lvl(sell_call)
    floor_lbl = fmt_pct(floor).replace(",00%", "%")
    be_lbl = fmt_pct(be).replace(",00%", "%")
    pontos = str(int(round(be))) if abs(be - round(be)) < 0.05 else be_lbl.lstrip("+").rstrip("%")

    def _pay(x: float) -> float:
        return x + max(p - x, 0.0) + max(x - c, 0.0) - max(x - k, 0.0)

    def _mx(n: float) -> str:
        s = f"{n:.2f}".replace(".", ",")
        if n > 0:
            s = "+" + s
        return s + "%"

    # Pontos do DIE: ativo → resultado no vencimento.
    matrix_rows = []
    for spot in (15.0, 12.5, 10.0, 5.0, 0.0, -5.0, -10.0, -12.5, -15.0):
        matrix_rows.append(f"<tr><td>{_mx(spot)}</td><td><strong>{_mx(_pay(spot))}</strong></td></tr>")
    matrix_html = f"""
  <div class="matrix-wrap">
    <h2>Matriz de resultado</h2>
    <p class="matrix-note">Variação de {t} e resultado da estrutura no vencimento, como no DIE.</p>
    <table class="struct-table">
      <thead><tr><th>{t}</th><th>Resultado</th></tr></thead>
      <tbody>
        {''.join(matrix_rows)}
      </tbody>
    </table>
  </div>
"""
    return slug, {
        "title": f"Put Financiada com Ativo {t}",
        "h1": "Put Financiada com Ativo",
        "ticker": t,
        "dot": "PF",
        "brand": "#0f5f73",
        "subtitle": (
            f"Participa da alta de {t} sem limitador, {pontos} pontos abaixo do ativo. "
            f"Na queda, a perda fica limitada a {floor_lbl.lstrip('-')}."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Put", put_b),
            ("Call comprada", call_b),
            ("Call vendida", call_s),
            ("Piso", floor_lbl),
        ],
        "highlights": [
            ("Prazo", prazo, f"Fixing {fixing.strftime('%d/%m/%Y')}"),
            ("Proteção", put_b, f"Perda limitada a {floor_lbl}"),
            ("Alta", "Sem teto", f"{pontos} pontos abaixo do ativo"),
            ("Ganho", "Ilimitado", f"Equilíbrio em {be_lbl}"),
        ],
        "struct": [
            ("Ativo", "Compra · 100%"),
            ('<span class="tag b">B</span> Put', f"stk {put_b}"),
            ('<span class="tag b">B</span> Call', f"stk {call_b}"),
            ('<span class="tag s">S</span> Call', f"stk {call_s}"),
        ],
        "zones": [
            (f"< {put_b}", f"Put segura a queda. Resultado fica em {floor_lbl}."),
            (f"{put_b} → {call_b}", f"Resultado permanece em {floor_lbl}."),
            (f"≥ {call_b}", f"Acompanha a alta sem teto, {pontos} pontos abaixo. Equilíbrio em {be_lbl}."),
        ],
        "regime0": (
            f"Alta sem teto, {pontos} pontos abaixo do ativo. Na queda, resultado em {floor_lbl}."
        ),
        "speech": [
            (
                "Para quem",
                f"Cliente que quer ficar comprado em {t} ({prazo}), participar da alta e limitar a perda a {floor_lbl.lstrip('-')}.",
            ),
            (
                "Como encaixa",
                f"Put Financiada com Ativo: ativo + put {put_b} + call comprada {call_b} + call vendida {call_s}. "
                f"Derivativos sem entrada de caixa. Participa da alta sem limitador, {pontos} pontos abaixo do ativo. "
                f"Na queda, a put em {put_b} limita a perda a {floor_lbl.lstrip('-')}. Equilíbrio se {t} subir {pontos} pontos.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": -30,
        "x_max": 40,
        "y_min": -25,
        "y_max": 30,
        "js_const": f"var P={p}, C={c}, K={k}, FLOOR={floor};",
        "js_fn": "return x + Math.max(P - x, 0) + Math.max(x - C, 0) - Math.max(x - K, 0);",
        "js_regime": (
            "if (x < C) return 'Abaixo da call comprada: resultado em '+FLOOR.toFixed(0).replace('.',',')+'%.'; "
            "if (x < C - K) return 'Acompanha a alta, ainda abaixo do equilíbrio.'; "
            "return 'Acima do equilíbrio: acompanha o ativo, '+(C-K).toFixed(0)+' pontos abaixo.';"
        ),
        "matrix_html": matrix_html,
    }


def make_acel(t, fixing, ko_h, ko_l, _bid):
    prazo = months_label(fixing)
    H, L = round(ko_h - 100, 2), round(ko_l - 100, 2)
    # Teto = distância até o KO (call vendida), NÃO 2×H. 2× só acelera até esse teto.
    peak = H
    slug = slugify("aceleradora", t, prazo.replace(" ", ""))
    kh, kl = fmt_lvl(ko_h), fmt_lvl(ko_l)
    h_lbl = f"+{H:.2f}".rstrip("0").rstrip(".").replace(".", ",") + "%"
    peak_lbl = f"+{peak:.2f}".rstrip("0").rstrip(".").replace(".", ",") + "%"
    half = round(H / 2, 2)
    half_lbl = f"+{half:.2f}".rstrip("0").rstrip(".").replace(".", ",") + "%"
    return slug, {
        "title": f"Aceleradora {t}",
        "h1": "Aceleradora Dinâmica",
        "ticker": t,
        "dot": "AC",
        "brand": "#5a4a8a",
        "subtitle": (
            f"Ganho dobrado (2×) na alta até atingir o teto {peak_lbl} (em {half_lbl} de alta). "
            f"Na call vanilla / KO {kh}, o ganho fica limitado ao KO — teto {peak_lbl} (não dobra de novo). "
            f"Proteção parcial na queda até a barreira {kl}."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Alta", "2×"),
            ("Call vendida", f"{kh} vanilla"),
            ("Teto", peak_lbl),
            ("KO baixa", kl),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Alta", "2×", f"Até o teto {peak_lbl} (a partir de {half_lbl})"),
            ("Se bater KO", peak_lbl, f"Ganho limitado ao KO (stk vanilla {kh})"),
            ("Proteção", "Parcial", f"Piso 0% até KO {kl}; abaixo acompanha"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Call KO', f"stk 100% · barreira {kh}"),
            ('<span class="tag s">S</span> Call vanilla', f"stk {kh}"),
            ('<span class="tag b">B</span> Put KO', f"stk 100% · barreira {kl}"),
        ],
        "zones": [
            (f"≤ {L:.0f}%", "Put KO nocauteada — acompanha o ativo."),
            (f"{L:.0f}% → 0%", "Proteção parcial: retorno 0%."),
            (f"0% → {half_lbl}", f"Ganho dobrado: retorno = 2× a alta."),
            (f"≥ {half_lbl}", f"Teto {peak_lbl} — limitado ao KO {kh} (call vendida)."),
        ],
        "regime0": f"Na alta: 2× até o teto {peak_lbl}. Call vanilla / KO {kh}: permanece em {peak_lbl}.",
        "speech": [
            ("Para quem", f"Cliente tático em {t} ({prazo}) que quer ganho dobrado na alta com proteção parcial na queda."),
            (
                "Como encaixa",
                f"Aceleradora Dinâmica: Call KO stk 100% (barreira {kh}) + Call vanilla vendida stk {kh} + "
                f"Put KO stk 100% (barreira {kl}). "
                f"2× na alta até o teto {peak_lbl} (limitado ao KO) — na call vendida não dobra de novo.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": min(-50, int(L) - 10),
        "x_max": max(80, int(H) + 30),
        "y_min": min(-50, int(L) - 10),
        "y_max": max(40, int(math.ceil(peak / 5.0) * 5) + 10),
        "ko_markers": True,
        "ko_call_label": f"Call vanilla · teto {peak_lbl}",
        "js_const": f"var L={L}, H={H}, CAP={peak};",
        # 2× até CAP=H (KO); na call vendida o teto é H, não 2×H.
        "js_fn": "if (x <= L) return x; if (x < 0) return 0; if (x < H) return Math.min(2*x, CAP); return CAP;",
        "js_regime": (
            "if (x <= L) return 'Put KO atingida: perde a proteção e acompanha o ativo.'; "
            "if (x < 0) return 'Put KO viva: proteção até a barreira — piso 0%.'; "
            "if (2*x < CAP) return 'Alta acelerada: 2× (ainda abaixo do teto).'; "
            "if (x < H) return 'Teto do KO atingido — ganho limitado a '+CAP.toFixed(1).replace('.',',')+'%.'; "
            "return 'Call vanilla / KO: teto '+CAP.toFixed(1).replace('.',',')+'% (limitado ao KO).';"
        ),
        "js_build": """
    for (var x = X_MIN; x <= L; x += 0.5) add(x, x);
    add(L, 0);
    for (var x2 = L + 0.5; x2 <= 0; x2 += 0.5) add(x2, 0);
    for (var x3 = 0.5; x3 < H; x3 += 0.5) add(x3, Math.min(2 * x3, CAP));
    add(H, CAP);
    for (var x4 = H + 0.5; x4 <= X_MAX; x4 += 0.5) add(x4, CAP);
""",
    }


def make_triplo(t, fixing, sold, ko_h, ko_l, _bid):
    prazo = months_label(fixing)
    H, L, CAP = ko_h - 100, ko_l - 100, sold - 100
    peak = 3 * H
    slug = slugify("triplo", t, f"ki{int(ko_h)}", prazo.replace(" ", ""))
    return slug, {
        "title": f"Triplo Retorno KO {t}",
        "h1": "Triplo Retorno KO",
        "ticker": t,
        "dot": "3x",
        "brand": "#820ad1",
        "subtitle": f"3× na alta até a barreira, ganho na queda moderada, teto se KO de alta.",
        "pills": [("Ativo", t), ("Prazo", prazo), ("Teto", f"{CAP:+.0f}%"), ("KO alta", f"{ko_h:.0f}%"), ("KO baixa", f"{ko_l:.0f}%")],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Alta", "3×", f"Até +{H:.0f}%"),
            ("Queda", "|x|", f"Até {L:.0f}%"),
            ("Teto KO", f"{CAP:+.0f}%", f"Call vendida {sold:.0f}%"),
        ],
        "struct": [
            ('<span class="tag s">S</span> Call KI (100×)', f"{sold:.0f}% · KI {ko_h:.0f}%"),
            ('<span class="tag b">B</span> Call KO (200×)', f"100% · KO {ko_h:.0f}%"),
            ('<span class="tag b">B</span> Put KO (200×)', f"100% · KO {ko_l:.0f}%"),
        ],
        "zones": [
            (f"< {L:.0f}%", "Acompanha o ativo."),
            (f"{L:.0f}% → 0%", "Ganho ≈ |queda|."),
            (f"0% → +{H:.0f}%", "3× a alta; acima: teto."),
        ],
        "regime0": "Entre as barreiras: 3× na alta ou |x| na queda.",
        "speech": [
            ("Para quem", f"Cliente construtivo em {t} ({prazo}) que quer assimetria 3× com proteção na queda moderada."),
            ("Como encaixa", f"Triplo KO · alta até {ko_h:.0f}% · queda até {ko_l:.0f}% · teto {CAP:+.0f}%."),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": min(-50, int(L) - 15),
        "x_max": max(80, int(H) + 30),
        "y_min": min(-50, int(L) - 15),
        "y_max": max(100, int(math.ceil(peak / 10.0) * 10) + 20),
        "js_const": f"var L={L}, H={H}, CAP={CAP};",
        "js_fn": "if (x < L) return x; if (x < 0) return -x; if (x < H) return 3*x; return CAP;",
        "js_regime": "if (x < L) return 'Abaixo do put KO: acompanha.'; if (x < 0) return 'Queda moderada: |x|.'; if (x < H) return 'Alta: 3×.'; return 'KO alta: teto.';",
    }


def make_call_ko(t, fixing, call_strike, ko_pct, rebate, cost):
    prazo = months_label(fixing)
    ko = ko_pct - 100
    strike_off = call_strike - 100
    slug = slugify("call-ko-rebate", t, prazo.replace(" ", ""))
    cost_s = fmt_money_pct(cost).rstrip("%")
    reb_s = fmt_money_pct(rebate)
    ko_lbl = fmt_lvl(ko_pct)
    strike_lbl = fmt_lvl(call_strike)

    def net_at(x: float) -> float:
        if x >= ko:
            return rebate - cost
        return max(x - strike_off, 0.0) - cost

    def prem_at(x: float) -> float:
        return (net_at(x) / cost) * 100.0

    spots = sorted({-10.0, 0.0, strike_off, 5.0, 10.0, 15.0, max(0.0, ko - 1), ko, 30.0, 40.0})
    matrix_rows = []
    for s in spots:
        n, p = net_at(s), prem_at(s)
        note = "KO · rebate" if s >= ko else ("OTM" if s <= strike_off else "ITM")
        ns = f"{n:+.1f}".replace(".", ",")
        ps = f"{p:+.0f}"
        ss = f"{s:+.0f}"
        matrix_rows.append(
            f"<tr><td>{ss}%</td><td>{ns}%</td><td><strong>{ps}%</strong></td><td>{note}</td></tr>"
        )
    ko_net = rebate - cost
    ko_prem = (ko_net / cost) * 100
    ko_prem_s = f"+{ko_prem:.0f}%"
    ko_net_s = f"{ko_net:.2f}".replace(".", ",")

    matrix_html = f"""
  <div class="matrix-wrap">
    <h2>Matriz de ganho (só prêmio)</h2>
    <p class="matrix-note">
      Prêmio pago: <strong>{cost_s}%</strong>.
      No KO, o rebate é <strong>{ko_prem_s}</strong> sobre o prêmio.
      Se a call terminar OTM, perde o prêmio (<strong>−100%</strong>).
    </p>
    <table class="struct-table">
      <thead><tr><th>Spot</th><th>Resultado</th><th>Rentab. do prêmio</th><th></th></tr></thead>
      <tbody>
        {''.join(matrix_rows)}
      </tbody>
    </table>
  </div>
"""

    return slug, {
        "title": f"Call KO c/ Rebate {t}",
        "h1": "Call KO com Rebate",
        "ticker": t,
        "dot": "CK",
        "brand": "#c0392b",
        "subtitle": (
            f"Call up-and-out {t} strike {strike_lbl}: participa da alta até a barreira; no KO recebe rebate. "
            f"Prêmio {cost_s}% → no KO o rebate vale {ko_prem_s} sobre o prêmio."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Strike", strike_lbl),
            ("KO", ko_lbl),
            ("Rebate", f"{ko_prem_s} do prêmio"),
            ("Preço", f"{cost_s}%"),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Sem KO", f"Alta − strike − {cost_s}%", f"Call {strike_lbl}"),
            ("No KO", ko_prem_s, "Sobre o prêmio"),
            ("Risco", "−100%", "Sobre o prêmio (OTM)"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Call KO', f"{strike_lbl} · barreira {ko_lbl}"),
            ("Rebate", f"{ko_prem_s} sobre o prêmio"),
            ("Preço (offer)", f"{cost_s}%"),
        ],
        "zones": [
            (
                f"< +{ko:.0f}%",
                f"Call: max(alta − {strike_off:g}, 0) − {cost_s}% no nocional; rentab. sobre o prêmio na matriz.",
            ),
            (
                f"≥ +{ko:.0f}%",
                f"Rebate de {ko_prem_s} sobre o prêmio.",
            ),
            ("Abaixo do strike", f"OTM: −{cost_s}% nocional = −100% sobre o prêmio."),
        ],
        "regime0": "Sem KO: participa da alta acima do strike, menos o preço. Veja a matriz só prêmio.",
        "speech": [
            ("Para quem", f"Cliente construtivo em {t} no curto prazo ({prazo}) que quer call com rebate se KO."),
            (
                "Como encaixa",
                f"Call KO {strike_lbl}/{ko_lbl} · preço {cost_s}%. "
                f"No KO: rebate de {ko_prem_s} sobre o prêmio. "
                f"Na queda, perda limitada a −100% do prêmio.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "sim_extra_html": (
            f'<div class="sim-card wide">'
            f'<div class="lbl">Retorno sobre o prêmio ({cost_s}%)</div>'
            f'<div class="val" id="premVal">−100%</div>'
            f"</div>"
        ),
        "matrix_html": matrix_html,
        "struct_lbl": "Call (nocional)",
        "js_const": f"var KO={ko}, STRIKE={strike_off}, REB={rebate}, COST={cost};",
        "js_fn": "if (x >= KO) return REB - COST; return Math.max(x - STRIKE, 0) - COST;",
        "js_regime": (
            "var rp=(structureReturn(x)/COST)*100; "
            "if (x >= KO) return 'KO: rebate de '+rp.toFixed(0)+'% sobre o prêmio.'; "
            "if (x > STRIKE) return 'Call ITM: '+structureReturn(x).toFixed(1).replace('.',',')+'% nocional · '+rp.toFixed(0)+'% sobre o prêmio.'; "
            "return 'OTM: −'+COST.toFixed(2).replace('.',',')+'% nocional · −100% sobre o prêmio.';"
        ),
    }


def make_put_ko(t, fixing, ko_pct, rebate, cost):
    prazo = months_label(fixing)
    ko = ko_pct - 100
    slug = slugify("put-ko-rebate", t, prazo.replace(" ", ""))
    cost_s = fmt_money_pct(cost).rstrip("%")
    reb_s = fmt_money_pct(rebate)
    ko_lbl = fmt_lvl(ko_pct)

    def net_at(x: float) -> float:
        if x <= ko:
            return rebate - cost
        return max(-x, 0.0) - cost

    def prem_at(x: float) -> float:
        return (net_at(x) / cost) * 100.0

    spots = sorted({10.0, 0.0, -5.0, -10.0, -15.0, min(-1.0, ko + 1), ko, -30.0, -40.0}, reverse=True)
    matrix_rows = []
    for s in spots:
        n, p = net_at(s), prem_at(s)
        note = "KO · rebate" if s <= ko else ("OTM" if s >= 0 else "ITM")
        ns = f"{n:+.1f}".replace(".", ",")
        ps = f"{p:+.0f}"
        ss = f"{s:+.0f}"
        matrix_rows.append(
            f"<tr><td>{ss}%</td><td>{ns}%</td><td><strong>{ps}%</strong></td><td>{note}</td></tr>"
        )
    ko_net = rebate - cost
    ko_prem = (ko_net / cost) * 100
    ko_net_s = f"{ko_net:.2f}".replace(".", ",")

    matrix_html = f"""
  <div class="matrix-wrap">
    <h2>Matriz de ganho (só prêmio)</h2>
    <p class="matrix-note">
      Retorno <strong>sobre o prêmio pago ({cost_s}%)</strong> =
      (resultado no nocional ÷ {cost_s}%) × 100.
      No KO: líquido +{ko_net_s}% no nocional → <strong>+{ko_prem:.0f}%</strong> sobre o prêmio.
    </p>
    <table class="struct-table">
      <thead><tr><th>Spot</th><th>Nocional</th><th>Sobre prêmio</th><th></th></tr></thead>
      <tbody>
        {''.join(matrix_rows)}
      </tbody>
    </table>
  </div>
"""

    return slug, {
        "title": f"Put KO c/ Rebate {t}",
        "h1": "Put KO com Rebate",
        "ticker": t,
        "dot": "PK",
        "brand": "#2f6b5a",
        "subtitle": (
            f"Put down-and-out {t}: ganha na queda até a barreira; no KO recebe rebate. "
            f"Matriz também em retorno % só sobre o prêmio ({cost_s}%)."
        ),
        "pills": [("Ativo", t), ("Prazo", prazo), ("KO", ko_lbl), ("Rebate", reb_s), ("Preço", f"{cost_s}%")],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Sem KO", f"|queda| − {cost_s}%", "Put ATM no nocional"),
            ("No KO", f"+{ko_net_s}%", f"+{ko_prem:.0f}% sobre o prêmio"),
            ("Risco", "−100%", "Sobre o prêmio (OTM)"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put KO', f"100% · barreira {ko_lbl}"),
            ("Rebate", reb_s),
            ("Preço (offer)", f"{cost_s}%"),
        ],
        "zones": [
            (f"> {ko:.0f}%", f"Put ITM: (|queda| − {cost_s}%) no nocional; ÷{cost_s}% = ganho sobre o prêmio."),
            (f"≤ {ko:.0f}%", f"Rebate líquido +{ko_net_s}% no nocional → +{ko_prem:.0f}% sobre o prêmio."),
            ("Alta / 0%", f"OTM: −{cost_s}% nocional = −100% sobre o prêmio."),
        ],
        "regime0": "Sem KO: participa da queda menos o preço. Veja também o ganho % só sobre o prêmio.",
        "speech": [
            ("Para quem", f"Cliente tático em queda de {t} ({prazo}) — put com rebate se KO."),
            (
                "Como encaixa",
                f"Put KO {ko_lbl} · rebate {reb_s} · preço {cost_s}%. "
                f"No KO: +{ko_net_s}% no nocional = +{ko_prem:.0f}% sobre o prêmio. "
                f"Na alta, perda limitada a −100% do prêmio.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "sim_extra_html": (
            f'<div class="sim-card wide">'
            f'<div class="lbl">Retorno sobre o prêmio ({cost_s}%)</div>'
            f'<div class="val" id="premVal">−100%</div>'
            f"</div>"
        ),
        "matrix_html": matrix_html,
        "struct_lbl": "Put (nocional)",
        "js_const": f"var KO={ko}, REB={rebate}, COST={cost};",
        "js_fn": "if (x <= KO) return REB - COST; return Math.max(-x, 0) - COST;",
        "js_regime": (
            "var rp=(structureReturn(x)/COST)*100; "
            "if (x <= KO) return 'KO: rebate líquido +'+(REB-COST).toFixed(2).replace('.',',')+'% no nocional · '+rp.toFixed(0)+'% sobre o prêmio.'; "
            "if (x < 0) return 'Put ITM: '+structureReturn(x).toFixed(1).replace('.',',')+'% nocional · '+rp.toFixed(0)+'% sobre o prêmio.'; "
            "return 'OTM: −'+COST.toFixed(2).replace('.',',')+'% nocional · −100% sobre o prêmio.';"
        ),
    }


def make_twip(t, fixing, put, call_ki, ki, put_ko, put_ko_b, _bid):
    prazo = months_label(fixing)
    slug = slugify("twip", t, f"ki{int(ki)}", prazo.replace(" ", ""))
    L = put_ko_b - 100
    H = ki - 100
    return slug, {
        "title": f"TWIP {t}",
        "h1": "TWIP",
        "ticker": t,
        "dot": "TW",
        "brand": "#b8860b",
        "subtitle": "Twin Win Protected: ganha na alta e na queda moderada; fora das barreiras retorno 0% (capital protegido).",
        "pills": [("Ativo", t), ("Prazo", prazo), ("Put", fmt_lvl(put)), ("KI", fmt_lvl(ki)), ("Put KO", fmt_lvl(put_ko_b))],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Faixa", "|x|", f"Entre {L:.0f}% e +{H:.0f}%"),
            ("Fora", "0%", "Capital protegido"),
            ("Ideia", "Twin Win", "Ganha na alta e na queda"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put', fmt_lvl(put)),
            ('<span class="tag s">S</span> Call KI', f"{fmt_lvl(call_ki)} · barreira {fmt_lvl(ki)}"),
            ('<span class="tag b">B</span> Put KO', f"{fmt_lvl(put_ko)} · barreira {fmt_lvl(put_ko_b)}"),
        ],
        "zones": [
            (f"< {L:.0f}%", "Retorno 0% (proteção)."),
            (f"{L:.0f}% → +{H:.0f}%", "Retorno = |variação|."),
            (f"> +{H:.0f}%", "Retorno 0% (KI)."),
        ],
        "regime0": "Entre barreiras: retorno absoluto |x|.",
        "speech": [
            ("Para quem", f"Cliente que quer ganhar na alta e na queda moderada de {t} ({prazo}), com capital protegido fora da faixa."),
            ("Como encaixa", f"TWIP · put KO {fmt_lvl(put_ko_b)} · call KI {fmt_lvl(ki)}."),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": min(-40, int(math.floor(L)) - 10),
        "x_max": max(40, int(math.ceil(H)) + 15),
        "y_min": -5,
        "y_max": max(20, int(math.ceil(max(abs(L), H))) + 10),
        "js_const": f"var L={L}, H={H};",
        "js_fn": "if (x < L || x > H) return 0; return Math.abs(x);",
        "js_regime": "if (x < L || x > H) return 'Fora da faixa: 0%.'; return 'Twin: |x|.';",
    }


def make_twip_coupon(t, fixing, put, put_ko, ko, call_ki, ki, _bid):
    """TWIP com cupom. Bid não entra no payoff nem na página.

    Ativo + put (o cupom) + put KO + call KI. Fora das barreiras fica o cupom.
    Entre a barreira de baixa e o strike da put KO, a queda soma no cupom.
    Acima do strike da put, acompanha o ativo até a barreira de alta.
    """
    prazo = months_label(fixing)
    c_put = round(put - 100, 2)
    ko_var = round(put_ko - 100, 2)
    c_call = round(call_ki - 100, 2)
    L = round(ko - 100, 2)
    H = round(ki - 100, 2)

    def payoff(x: float) -> float:
        if x <= L or x >= H:
            return c_put if x <= L else c_call
        return x + max(c_put - x, 0.0) + max(ko_var - x, 0.0)

    peak_dn = round(payoff(L + 0.01), 2)
    peak_up = round(payoff(H - 0.01), 2)
    cupom_lbl = fmt_pct(c_put).replace(",00%", "%")
    dn_lbl, up_lbl = fmt_lvl(ko), fmt_lvl(ki)
    put_lbl, put_ko_lbl, call_lbl = fmt_lvl(put), fmt_lvl(put_ko), fmt_lvl(call_ki)
    peak_dn_lbl, peak_up_lbl = fmt_pct(peak_dn).replace(",00%", "%"), fmt_pct(peak_up).replace(",00%", "%")
    ativo = "dólar" if t == "DOLB11" else "papel"
    slug = slugify("twip-coupon", t, f"ki{int(round(ki))}", prazo.replace(" ", ""))
    note = ""
    if t == "DOLB11":
        note = """
<section class="panel asset-note">
  <h2>O ETF</h2>
  <p>DOLB11 é a cota do BTG Pactual Reference S&amp;P/B3 Cambial Fundo de Índice. Os percentuais da estrutura são sobre o fechamento do dia da reserva. A cotação de hoje não é o strike.</p>
</section>
"""
    return slug, {
        "title": f"TWIP Coupon {t}",
        "h1": "TWIP Coupon",
        "ticker": t,
        "dot": "TC",
        "brand": "#8a5a00",
        "subtitle": (
            f"TWIP Coupon sobre {t}: cupom de {cupom_lbl}. Entre {dn_lbl} e {put_ko_lbl}, a queda soma nesse cupom. "
            f"Até a barreira de {up_lbl}, acompanha o ativo. Nas barreiras, volta ao cupom."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Cupom", cupom_lbl),
            ("Put KO", dn_lbl),
            ("KI", up_lbl),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Cupom", cupom_lbl, "Fora das barreiras"),
            ("Na queda", peak_dn_lbl, f"Até a barreira de {dn_lbl}"),
            ("Na alta", peak_up_lbl, f"Até a barreira de {up_lbl}"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put', put_lbl),
            ('<span class="tag b">B</span> Put KO', f"{put_ko_lbl} · barreira {dn_lbl}"),
            ('<span class="tag s">S</span> Call KI', f"{call_lbl} · barreira {up_lbl}"),
        ],
        "zones": [
            (f"≤ {dn_lbl}", f"Put KO desligada. Fica o cupom de {cupom_lbl}."),
            (f"{dn_lbl} → {put_ko_lbl}", f"Cupom mais a queda, até {peak_dn_lbl}."),
            (f"{put_ko_lbl} → {put_lbl}", f"Fica no cupom de {cupom_lbl}."),
            (f"{put_lbl} → {up_lbl}", f"Acompanha o ativo, até {peak_up_lbl}."),
            (f"≥ {up_lbl}", f"Call KI. Volta ao cupom de {cupom_lbl}."),
        ],
        "regime0": f"Fora das barreiras: cupom de {cupom_lbl}. No meio, a queda soma e a alta acompanha.",
        "asset_html": note,
        "speech": [
            (
                "Para quem",
                f"Cliente que quer um cupom de {cupom_lbl} em {t} ({prazo}) e ainda ganhar se o {ativo} cair até {dn_lbl} ou subir até {up_lbl}.",
            ),
            (
                "Como encaixa",
                f"TWIP Coupon · put {put_lbl} · put KO {put_ko_lbl} barreira {dn_lbl} · call KI {call_lbl} barreira {up_lbl}. "
                f"Nas barreiras, o resultado volta ao cupom.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": min(-40, int(math.floor(L)) - 10),
        "x_max": max(40, int(math.ceil(H)) + 15),
        "y_min": -5,
        "y_max": max(20, int(math.ceil(max(peak_dn, peak_up) / 5.0) * 5) + 10),
        "js_const": (
            f"var C={c_put}, KC={ko_var}, CC={c_call}, L={L}, H={H}, "
            f"PEAK_DN={peak_dn}, PEAK_UP={peak_up};"
        ),
        "js_fn": (
            "if (x <= L) return C; "
            "if (x >= H) return CC; "
            "return x + Math.max(C - x, 0) + Math.max(KC - x, 0);"
        ),
        "js_regime": (
            "if (x <= L || x >= H) return 'Barreira: cupom de +'+C.toFixed(2).replace('.',',')+'%.'; "
            "if (x < KC) return 'Cupom mais a queda.'; "
            "if (x < C) return 'Cupom de +'+C.toFixed(2).replace('.',',')+'%.'; "
            "return 'Acompanha o ativo.';"
        ),
        "js_build": """
    for (var x = X_MIN; x <= L; x += 0.5) add(x, C);
    add(L + 0.01, PEAK_DN);
    for (var x2 = L + 0.5; x2 < H; x2 += 0.5) add(x2, structureReturn(x2));
    add(H - 0.01, PEAK_UP);
    add(H, CC);
    for (var x3 = H + 0.5; x3 <= X_MAX; x3 += 0.5) add(x3, CC);
""",
    }


def make_pop(t, fixing, call_strike, put_strike):
    """POP: put ATM + call vendida em metade da posição · participação 50% na alta, piso 0%."""
    prazo = months_label(fixing)
    slug = slugify("pop", t, prazo.replace(" ", ""))
    call_lbl = fmt_lvl(call_strike)
    put_lbl = fmt_lvl(put_strike)
    cfg = {
        "title": f"POP {t}",
        "h1": "POP",
        "ticker": t,
        "dot": "POP",
        "brand": "#0a6e8a",
        "subtitle": (
            f"Protected Ownership Participation sobre {t}: proteção total na queda (put {put_lbl}) "
            f"e participação parcial na alta (call vendida {call_lbl} em metade da posição)."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Put", put_lbl),
            ("Call 0,5×", call_lbl),
            ("Participação", "50%"),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Queda", "0%", f"Put {put_lbl}"),
            ("Alta", "50%", f"Call vendida {call_lbl} em 0,5×"),
            ("Custo", "0%", "Estrutura financiada (PDF)"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put', put_lbl),
            ('<span class="tag s">S</span> Call 0,5×', call_lbl),
        ],
        "zones": [
            ("Queda", "Put viva: piso 0% (proteção total)."),
            ("Alta", "Participa de metade da valorização (0,5×)."),
            ("Ideia", "Exposição construtiva com proteção, sem custo comercial."),
        ],
        "regime0": "Na alta: participa 50%. Na queda: piso 0%.",
        "speech": [
            ("Para quem", f"Cliente construtivo em {t} ({prazo}) que quer alta parcial com proteção total na queda."),
            (
                "Como encaixa",
                f"POP: venda de call {call_lbl} em metade da posição + compra de put {put_lbl}. "
                "Participação 50% na alta; piso 0% na queda. Custo comercial 0%.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": -50,
        "x_max": 80,
        "y_min": -20,
        "y_max": 50,
        "js_const": "var PART=0.5;",
        "js_fn": "if (x < 0) return 0; return PART * x;",
        "js_regime": "if (x < 0) return 'Put: proteção — piso 0%.'; return 'Alta: participa 50%.';",
    }
    if t.upper() == "BITC11":
        cfg["insights"] = [
            (
                "Após uma queda superior a 50% das máximas, o Bitcoin encerrou o primeiro semestre "
                "em uma faixa de desconto presente em menos de 10% do histórico analisado. "
                "A retomada recente reforçou a leitura de uma oportunidade de alocação com horizonte mais longo."
            ),
            (
                "O Bitcoin oferece exposição ao debasement trade: a busca por ativos escassos para "
                "preservar poder de compra diante da corrosão do poder de compra das moedas, diante "
                "do aumento das dívidas públicas, déficits fiscais persistentes e impressão monetária."
            ),
            (
                "Melhora da liquidez, avanços regulatórios nos EUA e recuperação dos fluxos apoiam a retomada. "
                "A POP permite participar parcialmente da alta do BITC11, com proteção integral contra a "
                "queda no vencimento de 24 meses."
            ),
        ]
        cfg["insights_note"] = "Tese Bitcoin · POP BITC11 24 meses."
    return slug, cfg


def make_put_ativo(t, fixing, put_strike, cost):
    """Ativo + put comprada. O preço entra no payoff. Sem bid e sem delta.

    Abaixo do strike o resultado trava em (strike − 100) − prêmio.
    Acima, acompanha o ativo descontado o prêmio.
    """
    prazo = months_label(fixing)
    k = round(put_strike - 100, 2)
    floor = round(k - cost, 2)
    put_lbl = fmt_lvl(put_strike)
    cost_s = fmt_money_pct(cost)
    floor_lbl = fmt_pct(floor).replace(",00%", "%")
    slug = slugify("compra-put-ativo", t, prazo.replace(" ", ""))
    return slug, {
        "title": f"Compra de Put com Ativo {t}",
        "h1": "Compra de Put com Ativo",
        "ticker": t,
        "dot": "PA",
        "brand": "#2c5f7c",
        "subtitle": (
            f"Compra de put {put_lbl} sobre {t}, junto com o ativo. "
            f"Na queda, o resultado fica em {floor_lbl}. Na alta, acompanha o papel descontado o prêmio de {cost_s}."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Put", put_lbl),
            ("Preço", cost_s),
            ("Piso", floor_lbl),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Put", put_lbl, "Comprada"),
            ("Preço", cost_s, "Prêmio pago"),
            ("Piso", floor_lbl, "Na queda"),
        ],
        "struct": [
            ("Ativo", "Compra · 100%"),
            ('<span class="tag b">B</span> Put', put_lbl),
            ("Preço (offer)", cost_s),
        ],
        "zones": [
            (f"≤ {put_lbl}", f"Put exerce. Resultado fica em {floor_lbl}."),
            (f"> {put_lbl}", f"Acompanha o ativo, descontado o prêmio de {cost_s}."),
        ],
        "regime0": f"Na queda, piso de {floor_lbl}. Na alta, o ativo menos {cost_s}.",
        "speech": [
            (
                "Para quem",
                f"Cliente que quer ficar comprado em {t} ({prazo}) e limitar a queda, pagando {cost_s} pela put.",
            ),
            (
                "Como encaixa",
                f"Ativo + put {put_lbl} · preço {cost_s}. "
                f"Abaixo de {put_lbl}, o resultado fica em {floor_lbl}. Acima, acompanha o papel menos o prêmio.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "x_min": -40,
        "x_max": 40,
        "y_min": min(-20, int(math.floor(floor)) - 8),
        "y_max": 40,
        "js_const": f"var K={k}, COST={cost}, FLOOR={floor};",
        "js_fn": "if (x <= K) return FLOOR; return x - COST;",
        "js_regime": (
            "if (x <= K) return 'Put: resultado em '+FLOOR.toFixed(2).replace('.',',')+'%.'; "
            "return 'Acompanha o ativo, menos o prêmio.';"
        ),
    }


def make_put_buy(t, fixing, put_strike, cost, prazo=None):
    """Compra de put plain — preço (offer) OK; sem bid/delta."""
    prazo = prazo or months_label(fixing)
    slug = slugify("compra-put", t, prazo.replace(" ", ""))
    put_lbl = fmt_lvl(put_strike)
    cost_s = fmt_money_pct(cost).rstrip("%")
    floor_var = put_strike - 100  # ex.: 95 → -5

    def net_at(x: float) -> float:
        return max(put_strike - (100.0 + x), 0.0) - cost

    def prem_at(x: float) -> float:
        return (net_at(x) / cost) * 100.0

    spots = sorted({20.0, 10.0, 0.0, floor_var, floor_var - 5, -20.0, -30.0, -40.0}, reverse=True)
    matrix_rows = []
    for s in spots:
        n, p = net_at(s), prem_at(s)
        note = "OTM" if s >= floor_var else "ITM"
        if abs(s - floor_var) < 1e-9:
            note = "Strike"
        ns = f"{n:+.1f}".replace(".", ",")
        ps = f"{p:+.0f}"
        ss = f"{s:+.0f}"
        matrix_rows.append(
            f"<tr><td>{ss}%</td><td>{ns}%</td><td><strong>{ps}%</strong></td><td>{note}</td></tr>"
        )

    matrix_html = f"""
  <div class="matrix-wrap">
    <h2>Matriz de ganho (só prêmio)</h2>
    <p class="matrix-note">
      Retorno <strong>sobre o prêmio pago ({cost_s}%)</strong> =
      (resultado no nocional ÷ {cost_s}%) × 100.
    </p>
    <table class="struct-table">
      <thead><tr><th>Spot</th><th>Nocional</th><th>Sobre prêmio</th><th></th></tr></thead>
      <tbody>
        {''.join(matrix_rows)}
      </tbody>
    </table>
  </div>
"""

    return slug, {
        "title": f"Compra de Put {t}",
        "h1": "Compra de Put",
        "ticker": t,
        "dot": "CP",
        "brand": "#2c5f7c",
        "subtitle": (
            f"Compra de put {t} strike {put_lbl}: proteção/tática de queda. "
            f"Matriz também em retorno % só sobre o prêmio ({cost_s}%)."
        ),
        "pills": [("Ativo", t), ("Prazo", prazo), ("Strike", put_lbl), ("Preço", f"{cost_s}%")],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Strike", put_lbl, "Put comprada"),
            ("Preço", f"{cost_s}%", "Prêmio pago"),
            ("Risco", "−100%", "Sobre o prêmio (OTM)"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Put', put_lbl),
            ("Preço (offer)", f"{cost_s}%"),
        ],
        "zones": [
            (f"> {floor_var:.0f}%", f"OTM: −{cost_s}% no nocional = −100% sobre o prêmio."),
            (f"≤ {floor_var:.0f}%", f"ITM: (|queda| além do strike) − {cost_s}% no nocional."),
            ("Ideia", "Hedge ou tática de queda com perda limitada ao prêmio."),
        ],
        "regime0": "OTM: perde o prêmio. ITM: ganha com a queda além do strike.",
        "speech": [
            ("Para quem", f"Cliente que quer proteção ou tática de queda em {t} ({prazo})."),
            (
                "Como encaixa",
                f"Compra de put {put_lbl} · preço {cost_s}%. "
                f"Perda limitada a −100% do prêmio se o ativo não cair além do strike.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "sim_extra_html": (
            f'<div class="sim-card wide">'
            f'<div class="lbl">Retorno sobre o prêmio ({cost_s}%)</div>'
            f'<div class="val" id="premVal">−100%</div>'
            f"</div>"
        ),
        "matrix_html": matrix_html,
        "struct_lbl": "Put (nocional)",
        "x_min": -50,
        "x_max": 30,
        "y_min": -20,
        "y_max": 50,
        "js_const": f"var PUT={put_strike}, COST={cost};",
        "js_fn": "return Math.max(PUT-(100+x), 0) - COST;",
        "js_regime": (
            "var rp=(structureReturn(x)/COST)*100; "
            "if (x < PUT-100) return 'Put ITM: '+structureReturn(x).toFixed(1).replace('.',',')+'% nocional · '+rp.toFixed(0)+'% sobre o prêmio.'; "
            "return 'OTM: −'+COST.toFixed(2).replace('.',',')+'% nocional · −100% sobre o prêmio.';"
        ),
    }


def make_call_spread(t, fixing, buy_call, sell_call, cost):
    """Bull call spread — preço (offer) OK; sem bid/delta."""
    prazo = months_label(fixing)
    buy_lbl = fmt_lvl(buy_call)
    sell_lbl = fmt_lvl(sell_call)
    cost_s = fmt_money_pct(cost).rstrip("%")
    lo = buy_call - 100
    hi = sell_call - 100
    width = hi - lo
    max_net = width - cost
    # Inclui teto no slug p/ diferenciar BOVA11 105/115 vs 105/120 no mesmo prazo.
    slug = slugify("call-spread", t, f"cap{int(round(sell_call))}", prazo.replace(" ", ""))

    def net_at(x: float) -> float:
        if x <= lo:
            return -cost
        if x >= hi:
            return width - cost
        return (x - lo) - cost

    spots = sorted({-10.0, 0.0, lo, (lo + hi) / 2, hi, hi + 10.0, 40.0})
    matrix_rows = []
    for s in spots:
        n = net_at(s)
        p = (n / cost) * 100.0
        if s <= lo:
            note = "OTM"
        elif s >= hi:
            note = "Teto"
        else:
            note = "ITM parcial"
        ns = f"{n:+.1f}".replace(".", ",")
        ps = f"{p:+.0f}"
        ss = f"{s:+.0f}"
        matrix_rows.append(
            f"<tr><td>{ss}%</td><td>{ns}%</td><td><strong>{ps}%</strong></td><td>{note}</td></tr>"
        )

    matrix_html = f"""
  <div class="matrix-wrap">
    <h2>Matriz de ganho (só prêmio)</h2>
    <p class="matrix-note">
      Retorno <strong>sobre o prêmio pago ({cost_s}%)</strong> =
      (resultado no nocional ÷ {cost_s}%) × 100.
      Teto: +{fmt_money_pct(max_net).rstrip('%')}% no nocional →
      <strong>+{(max_net / cost) * 100:.0f}%</strong> sobre o prêmio.
    </p>
    <table class="struct-table">
      <thead><tr><th>Spot</th><th>Nocional</th><th>Sobre prêmio</th><th></th></tr></thead>
      <tbody>
        {''.join(matrix_rows)}
      </tbody>
    </table>
  </div>
"""

    return slug, {
        "title": f"Call Spread {t}",
        "h1": "Compra de Call Spread",
        "ticker": t,
        "dot": "CS",
        "brand": "#1a6b8a",
        "subtitle": (
            f"Call spread {t}: compra call {buy_lbl} + venda call {sell_lbl}. "
            f"Participa da alta entre os strikes; teto +{fmt_money_pct(width).rstrip('%')}% bruto."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Call comprada", buy_lbl),
            ("Call vendida", sell_lbl),
            ("Preço", f"{cost_s}%"),
        ],
        "highlights": [
            ("Prazo", prazo, ""),
            ("Faixa", f"+{lo:.0f}% → +{hi:.0f}%", "Entre strikes"),
            ("Teto líquido", f"+{fmt_money_pct(max_net).rstrip('%')}%", f"Bruto +{fmt_money_pct(width).rstrip('%')}% − {cost_s}%"),
            ("Risco", "−100%", "Sobre o prêmio (abaixo da call comprada)"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Call', buy_lbl),
            ('<span class="tag s">S</span> Call', sell_lbl),
            ("Preço (offer)", f"{cost_s}%"),
        ],
        "zones": [
            (f"< +{lo:.0f}%", f"OTM: −{cost_s}% nocional = −100% sobre o prêmio."),
            (f"+{lo:.0f}% → +{hi:.0f}%", f"Participa da alta menos {cost_s}%."),
            (f"> +{hi:.0f}%", f"Teto líquido +{fmt_money_pct(max_net).rstrip('%')}% no nocional."),
        ],
        "regime0": "Entre strikes: participa da alta. Abaixo: perde o prêmio. Acima: teto.",
        "speech": [
            ("Para quem", f"Cliente construtivo em {t} ({prazo}) que quer call com custo e teto definidos."),
            (
                "Como encaixa",
                f"Call spread {buy_lbl}/{sell_lbl} · preço {cost_s}%. "
                f"Teto líquido +{fmt_money_pct(max_net).rstrip('%')}% no nocional. "
                f"Na queda, perda limitada a −100% do prêmio.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "sim_extra_html": (
            f'<div class="sim-card wide">'
            f'<div class="lbl">Retorno sobre o prêmio ({cost_s}%)</div>'
            f'<div class="val" id="premVal">−100%</div>'
            f"</div>"
        ),
        "matrix_html": matrix_html,
        "struct_lbl": "Call spread (nocional)",
        "x_min": -30,
        "x_max": max(50, int(hi) + 20),
        "y_min": -20,
        "y_max": max(30, int(math.ceil(max_net / 5) * 5) + 10),
        "js_const": f"var LO={lo}, HI={hi}, WIDTH={width}, COST={cost};",
        "js_fn": "if (x <= LO) return -COST; if (x >= HI) return WIDTH - COST; return (x - LO) - COST;",
        "js_regime": (
            "var rp=(structureReturn(x)/COST)*100; "
            "if (x <= LO) return 'OTM: −'+COST.toFixed(2).replace('.',',')+'% nocional · −100% sobre o prêmio.'; "
            "if (x >= HI) return 'Teto: '+(WIDTH-COST).toFixed(2).replace('.',',')+'% nocional · '+rp.toFixed(0)+'% sobre o prêmio.'; "
            "return 'ITM parcial: '+structureReturn(x).toFixed(1).replace('.',',')+'% nocional · '+rp.toFixed(0)+'% sobre o prêmio.';"
        ),
    }


def make_collar(t, fixing, put, call, _bid, backtest=None):
    """Collar: long put + short call (estrutura sobre o ativo); bid NÃO na UI."""
    prazo = months_label(fixing)
    venc = fixing.strftime("%d/%m/%Y")
    floor = put - 100
    cap = call - 100
    put_lbl = fmt_lvl(put)
    call_lbl = fmt_lvl(call)
    slug = slugify("collar", t, f"put{int(put)}", prazo.replace(" ", ""))
    bt_lbl = f"{backtest:.0f}%" if backtest is not None else None
    bt_speech = (
        f"Backtest: {bt_lbl} no histórico da estrutura (material da prateleira)."
        if bt_lbl
        else ""
    )
    cdi = cdi_period_pct(REF, fixing)
    cdi_lbl = fmt_br(cdi, 2)
    pills = [
        ("Ativo", t),
        ("Prazo", prazo),
        ("Vencimento", venc),
        ("Put", put_lbl),
        ("Call", call_lbl),
        ("Piso", f"{floor:+.0f}%"),
        ("Teto", f"{cap:+.0f}%"),
        ("CDI per.", f"{cdi_lbl}%"),
    ]
    if bt_lbl:
        pills.append(("Backtest", bt_lbl))
    highlights = [
        ("Prazo", prazo, f"Vencimento {venc}"),
        ("Piso", f"{floor:+.0f}%", f"Put {put_lbl}"),
        ("Teto", f"{cap:+.0f}%", f"Call {call_lbl}"),
        ("CDI per.", f"{cdi_lbl}%", "Proxy Selic BTG"),
    ]
    if bt_lbl:
        highlights.append(("Backtest", bt_lbl, "Histórico da estrutura"))
    speech_close = "Material de uso interno — condições no DIE."
    speech_mid = (
        f"Collar · put {put_lbl} · call {call_lbl} · prazo {prazo} (venc. {venc}). "
        f"CDI estimado no período {cdi_lbl}% (Selic Research BTG)."
    )
    if bt_speech:
        speech_mid += f" {bt_speech}"
    return slug, {
        "title": f"Collar {t}",
        "h1": "Collar",
        "ticker": t,
        "dot": "CL",
        "brand": "#4a6b3a",
        "subtitle": (
            f"Collar sobre {t}: piso na put {put_lbl} e teto na call {call_lbl}; "
            f"entre os strikes acompanha o ativo 1:1."
        ),
        "pills": pills,
        "highlights": highlights,
        "struct": [
            ('<span class="tag b">B</span> Put', put_lbl),
            ('<span class="tag s">S</span> Call', call_lbl),
        ],
        "zones": [
            (f"≤ {floor:+.0f}%", f"Piso {floor:+.0f}% (put)."),
            (f"{floor:+.0f}% → {cap:+.0f}%", "Acompanha o ativo 1:1."),
            (f"≥ {cap:+.0f}%", f"Teto {cap:+.0f}% (call vendida)."),
        ],
        "regime0": "Entre put e call: participa 1:1.",
        "speech": [
            ("Para quem", f"Cliente com visão em {t} ({prazo}) que aceita teto em troca de proteção."),
            ("Como encaixa", speech_mid),
            ("Fechamento", speech_close),
        ],
        "x_min": min(-50, int(floor) - 15),
        "x_max": max(50, int(cap) + 20),
        "y_min": min(-50, int(floor) - 15),
        "y_max": max(50, int(cap) + 20),
        "js_const": f"var PUT={put}, CALL={call}, CDI_PERIOD={cdi:.6f};",
        "js_fn": "var st=100+x; return st+Math.max(PUT-st,0)-Math.max(st-CALL,0)-100;",
        "js_regime": (
            "if (x <= PUT-100) return 'Piso da put.'; "
            "if (x >= CALL-100) return 'Teto da call.'; "
            "return 'Participa 1:1.';"
        ),
        "aside_extra_html": selic_proj_html(cdi, venc),
        "sim_extra_html": (
            '<div class="sim-card wide">'
            '<div class="lbl">% do CDI</div>'
            '<div class="val" id="cdiVal">—</div>'
            "</div>"
        ),
    }


def make_ot(t, fixing, barrier_pct, rebate, cost):
    """Call up-and-out discreta no fixing: rebate se fechar ≥ barreira; senão −preço."""
    prazo_dc = max(1, (fixing - REF).days)
    prazo = f"{prazo_dc}dc"
    barrier = barrier_pct - 100
    slug = slugify("one-touch", t, prazo)
    b_lbl = fmt_lvl(barrier_pct)
    reb_s = fmt_money_pct(rebate)
    cost_s = fmt_money_pct(cost).rstrip("%")
    net = rebate - cost
    net_s = f"{net:.2f}".replace(".", ",")
    prem_hit = (net / cost) * 100.0
    prem_hit_s = f"{prem_hit:+.0f}"
    bvar = f"{barrier:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    fixing_br = fixing.strftime("%d/%m/%Y")

    def net_at(x: float) -> float:
        return net if x >= barrier else -cost

    def prem_at(x: float) -> float:
        return (net_at(x) / cost) * 100.0

    just_below = max(0.0, barrier - 0.01)
    spots = sorted({-10.0, 0.0, 5.0, just_below, barrier, 10.0, 15.0, 20.0})
    matrix_rows = []
    for s in spots:
        n, p = net_at(s), prem_at(s)
        note = "Barreira · rebate" if s >= barrier else "Não atingiu"
        ns = f"{n:+.2f}".replace(".", ",")
        ps = f"{p:+.0f}"
        ss = f"{s:+.2f}".rstrip("0").rstrip(".").replace(".", ",")
        matrix_rows.append(
            f"<tr><td>{ss}%</td><td>{ns}%</td><td><strong>{ps}%</strong></td><td>{note}</td></tr>"
        )
    matrix_html = f"""
  <div class="matrix-wrap">
    <h2>Matriz de ganho (só prêmio)</h2>
    <p class="matrix-note">
      Prêmio pago: <strong>{cost_s}%</strong>.
      Se bater a barreira, o resultado é <strong>+{net_s}%</strong> — isso equivale a
      <strong>{prem_hit_s}%</strong> sobre o prêmio (ganhou {net_s} em cada {cost_s} pagos).
      Se não bater, perde o prêmio inteiro (<strong>−100%</strong>).
    </p>
    <table class="struct-table">
      <thead><tr><th>Spot</th><th>Resultado</th><th>Rentab. do prêmio</th><th></th></tr></thead>
      <tbody>
        {''.join(matrix_rows)}
      </tbody>
    </table>
  </div>
"""

    return slug, {
        "title": f"One Touch Alta {t}",
        "h1": "One Touch de Alta",
        "ticker": t,
        "dot": "OT",
        "brand": "#1e4d7b",
        "subtitle": (
            f"Call up-and-out discreta em {t}: paga {cost_s}% de prêmio. "
            f"Se fechar ≥ {b_lbl} no fixing, ganha +{net_s}% "
            f"(rentabilidade de {prem_hit_s}% sobre o prêmio). Se não, perde o prêmio."
        ),
        "pills": [
            ("Ativo", t),
            ("Prazo", prazo),
            ("Vencimento", fixing_br),
            ("Barreira", b_lbl),
            ("Rebate", reb_s),
            ("Preço", f"{cost_s}%"),
        ],
        "highlights": [
            ("Prazo", prazo, f"Fixing {fixing_br}"),
            (f"Se ≥ +{bvar}%", f"+{net_s}%", f"{prem_hit_s}% sobre o prêmio"),
            ("Se < barreira", "−100%", f"Sobre o prêmio ({cost_s}%)"),
            ("Barreira", b_lbl, "Discreta no fixing"),
        ],
        "struct": [
            ('<span class="tag b">B</span> Call KO', f"{b_lbl} · barreira discreta {b_lbl}"),
            ("Rebate", reb_s),
            ("Preço (offer)", f"{cost_s}%"),
        ],
        "zones": [
            (
                f"< +{bvar}%",
                f"Barreira não atingida: −{cost_s}% no nocional = −100% sobre o prêmio.",
            ),
            (
                f"≥ +{bvar}%",
                f"Barreira atingida: +{net_s}% no nocional → {prem_hit_s}% sobre o prêmio.",
            ),
            ("Ideia", "Aposta tática de alta com custo definido e ganho limitado sobre o prêmio."),
        ],
        "regime0": "Abaixo da barreira no fixing: −100% sobre o prêmio. Veja a matriz só prêmio.",
        "speech": [
            (
                "Para quem",
                f"Cliente tático em {t} ({prazo}) que espera alta ≥ +{bvar}% até o fixing ({fixing_br}).",
            ),
            (
                "Como encaixa",
                f"One touch de alta · barreira discreta {b_lbl} · rebate {reb_s} · preço {cost_s}%. "
                f"Na barreira: +{net_s}% no nocional = {prem_hit_s}% sobre o prêmio. "
                f"Se não atingir: −100% do prêmio.",
            ),
            ("Fechamento", "Material de uso interno — condições no DIE."),
        ],
        "sim_extra_html": (
            f'<div class="sim-card wide">'
            f'<div class="lbl">Retorno sobre o prêmio ({cost_s}%)</div>'
            f'<div class="val" id="premVal">−100%</div>'
            f"</div>"
        ),
        "matrix_html": matrix_html,
        "struct_lbl": "One Touch (nocional)",
        "js_const": f"var B={barrier}, REB={rebate}, COST={cost};",
        "js_fn": "if (x >= B) return REB - COST; return -COST;",
        "js_regime": (
            "var rp=(structureReturn(x)/COST)*100; "
            "if (x >= B) return 'Barreira no fixing: +'+(REB-COST).toFixed(2).replace('.',',')+'% nocional · '+rp.toFixed(0)+'% sobre o prêmio.'; "
            "return 'Não atingiu: −'+COST.toFixed(2).replace('.',',')+'% nocional · −100% sobre o prêmio.';"
        ),
    }


SECTION_META = {
    "SOC": {
        "id": "soc",
        "blurb": "Stock or Coupon: recebe cupom se a barreira não for atingida; senão, entrega o ativo.",
        "color": "#0d6e6e",
    },
    "Cupom Alto Retorno": {
        "id": "car",
        "blurb": "Cupom se a queda não atingir a barreira, mais a alta até o KO de cima. No KO de alta, fica só o cupom.",
        "color": "#9a3412",
    },
    "Smart Hedge": {
        "id": "smart-hedge",
        "blurb": "Proteção com piso na queda e participação 1:1 até a barreira KI.",
        "color": "#007e33",
    },
    "Smart Coupon": {
        "id": "smart-coupon",
        "blurb": "Cupom na queda e também se a barreira for atingida. No meio, acompanha o ativo.",
        "color": "#6b3fa0",
    },
    "Smart Up": {
        "id": "smart-up",
        "blurb": "Piso na put. Até a barreira a alta é acelerada. Na barreira, volta ao piso.",
        "color": "#0B6E4F",
    },
    "TWIP": {
        "id": "twip",
        "blurb": "Ganha na alta e na queda moderada. Fora das barreiras, o retorno é zero.",
        "color": "#b8860b",
    },
    "TWIP Coupon": {
        "id": "twip-coupon",
        "blurb": "Cupom nas barreiras. No meio, a queda soma nesse cupom e a alta acompanha o ativo.",
        "color": "#8a5a00",
    },
    "Compra de Put com Ativo": {
        "id": "compra-put-ativo",
        "blurb": "Fica no ativo com a queda limitada ao piso da put, descontado o prêmio.",
        "color": "#2c5f7c",
    },
    "Aceleradora Dinâmica": {
        "id": "aceleradora",
        "blurb": "2× na alta até a call vendida; se atingir o KO, a call vira pó. Proteção parcial.",
        "color": "#1e4d7b",
    },
    "Aceleradora KO com Ativo": {
        "id": "aceleradora-ko-ativo",
        "blurb": "2× na alta até o KO; no KO o ganho fica no teto. Na queda, acompanha o ativo.",
        "color": "#1a5f9e",
    },
    "Triplo Retorno KO": {
        "id": "triplo",
        "blurb": "Alavancagem 3× na alta, ganho também na queda moderada, com teto no KO.",
        "color": "#1a5f9e",
    },
    "Call KO com Rebate": {
        "id": "call-ko",
        "blurb": "Call up-and-out: se bater a barreira, recebe rebate; senão, payoff de call.",
        "color": "#c0392b",
    },
    "Compra de Call Spread": {
        "id": "call-spread",
        "blurb": "Call comprada + call vendida — exposição à alta com teto e custo definido.",
        "color": "#1a6b8a",
    },
    "Collar": {
        "id": "collar",
        "blurb": "Put comprada + call vendida — define piso e teto sobre a posição no ativo.",
        "color": "#4a6b3a",
    },
    "POP": {
        "id": "pop",
        "blurb": "Proteção na queda com participação parcial (50%) na alta do ativo.",
        "color": "#0a6e8a",
    },
    "One Touch de Alta": {
        "id": "one-touch",
        "blurb": "Paga rebate se fechar na/acima da barreira no fixing; caso contrário, só o prêmio.",
        "color": "#1e4d7b",
    },
    "Put Financiada com Ativo": {
        "id": "put-financiada",
        "blurb": "Fica no ativo com perda limitada. Na alta, acompanha descontada a largura da call vendida.",
        "color": "#0f5f73",
    },
}


def _op_list_item(slug: str, cfg: dict) -> str:
    extra = ""
    rs = cfg.get("research") or {}
    if rs.get("rec_lbl"):
        extra += f'<span class="pill">{rs["rec_lbl"]}</span>'
    if rs.get("target") is not None:
        extra += f'<span class="pill">PA {fmt_brl(rs["target"])}</span>'
    pills = " ".join(f'<span class="pill">{k}: {v}</span>' for k, v in cfg["pills"][:4]) + extra
    return f"""
<li class="op-block">
  <a class="op" href="./ops/{slug}/index.html">
    <div class="op-top">
      <span class="op-title">{cfg['h1']} {cfg['ticker']}</span>
      <span class="op-ticker">{cfg['ticker']}</span>
    </div>
    <p class="op-blurb">{cfg['subtitle']}</p>
    <div class="op-meta">{pills}</div>
  </a>
</li>"""


def _hub_css() -> str:
    return """
:root{
  --navy:#1D428A;--navy-deep:#0F2A5C;--ink:#1a1a1a;--muted:#6b7280;--line:#e5e7eb;
  --bg:#F5F7F9;--card:#ffffff;--link:#1D428A;--up:#0d7a3f;--down:#c0392b;
  --font:"BTG Pactual Sans","BTG Pactual Office",sans-serif;
}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:var(--font);color:var(--ink);background:var(--bg);min-height:100vh;line-height:1.45;-webkit-font-smoothing:antialiased}
.topbar{background:var(--navy);color:#fff;padding:0 28px;height:58px;display:flex;align-items:center;justify-content:space-between}
.topbar-brand{font-size:19px;font-weight:700;letter-spacing:.02em;text-transform:lowercase}
.topbar-brand span{font-weight:400;opacity:.9;margin-left:8px;font-size:16px;text-transform:none;letter-spacing:0}
.topbar-right{font-size:14px;opacity:.9;font-weight:500}
.layout{display:flex;min-height:calc(100vh - 58px)}
.sidebar{width:200px;flex-shrink:0;background:#eef1f5;border-right:1px solid var(--line);padding:16px 0;display:flex;flex-direction:column}
.nav-item{display:block;width:100%;text-align:left;appearance:none;border:0;background:transparent;padding:10px 20px;font:inherit;font-size:13px;font-weight:500;color:#374151;cursor:pointer;border-left:3px solid transparent;text-decoration:none}
.nav-item:hover{background:rgba(255,255,255,.55);text-decoration:none;color:#374151}
.nav-item.active{background:#fff;color:var(--navy);border-left-color:var(--navy);font-weight:700}
.main{flex:1;min-width:0;padding:28px 32px 56px}
.page-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:20px;flex-wrap:wrap}
.page-head h1{font-size:28px;font-weight:700;color:var(--ink);letter-spacing:-.01em}
.page-head .sub{margin-top:4px;font-size:14px;color:var(--muted)}
.btn-primary{display:inline-flex;align-items:center;background:var(--navy);color:#fff !important;font-size:13px;font-weight:700;text-decoration:none;padding:10px 16px;border:0;border-radius:2px;white-space:nowrap;cursor:pointer}
.btn-primary:hover{background:var(--navy-deep);text-decoration:none}
.sec-head{margin:28px 0 12px}
.sec-head:first-child{margin-top:8px}
.sec-head h2{font-size:18px;font-weight:700;color:var(--ink)}
.sec-head p{font-size:13px;color:var(--muted);margin-top:2px}
.cat-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:8px 0 16px}
.cat-card{appearance:none;border:1px solid var(--line);border-left:3px solid var(--cat,var(--navy));background:var(--card);color:inherit;font:inherit;text-align:left;padding:0;border-radius:2px;cursor:pointer;display:flex;flex-direction:column;transition:border-color .15s,background .15s}
.cat-card:hover,.cat-card:focus-visible{background:#f7f9fc;border-color:#c5ced9;outline:none}
.cat-card.active{background:#eef3fb;border-color:var(--navy);box-shadow:inset 0 0 0 1px var(--navy)}
.cat-card-body{padding:16px 18px 18px;display:flex;flex-direction:column;gap:6px}
.cat-card-top{display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.cat-card-title{font-size:15px;font-weight:700;color:var(--ink)}
.cat-card-count{font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--navy);white-space:nowrap}
.cat-card-blurb{font-size:13px;color:var(--muted);line-height:1.45}
.table-wrap{background:var(--card);border:1px solid var(--line);border-radius:2px;overflow:auto}
.data-table{width:100%;border-collapse:collapse;font-size:13px}
.data-table thead th{text-align:left;font-size:11px;font-weight:500;color:var(--muted);letter-spacing:.02em;padding:10px 14px;border-bottom:1px solid var(--line);white-space:nowrap;background:#fafbfc}
.data-table thead th+th{border-left:1px solid #eef0f3}
.data-table tbody td{padding:12px 14px;border-bottom:1px solid #f0f2f5;vertical-align:middle}
.data-table tbody tr:last-child td{border-bottom:0}
.data-table tbody tr:nth-child(even){background:#fafbfc}
.data-table tbody tr.spot{cursor:pointer}
.data-table tbody tr.spot:hover{background:#eef3fb}
.data-table tbody tr.spot.active{background:#e8eef8}
.co-name{color:var(--link);font-weight:500}
.col-tk{font-weight:700;letter-spacing:.02em;color:#374151}
.col-ops{color:var(--muted);font-size:12px;max-width:220px}
.chg.up{color:var(--up);font-weight:600}
.chg.down{color:var(--down);font-weight:600}
.cat-section-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:4px 0 16px;padding-bottom:12px;border-bottom:1px solid var(--line)}
.cat-section h2{font-size:18px;font-weight:700;margin:0}
.cat-back{appearance:none;border:1px solid #d1d5db;background:#fff;color:var(--link);font:inherit;font-size:12px;font-weight:700;padding:8px 14px;border-radius:2px;cursor:pointer}
.cat-back:hover{background:#f3f4f6}
.ops{list-style:none;display:flex;flex-direction:column}
.op-block{border-bottom:1px solid var(--line);background:var(--card)}
.op-block:first-child{border-top:1px solid var(--line)}
.op{display:block;text-decoration:none;color:inherit;padding:16px 18px}
.op:hover{background:#f7f9fb}
.op-top{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:4px}
.op-title{font-size:15px;font-weight:700;color:var(--ink)}
.op-ticker{font-size:12px;font-weight:700;color:var(--link)}
.op-blurb{font-size:13px;color:var(--muted);max-width:52em}
.op-meta{margin-top:10px;display:flex;flex-wrap:wrap;gap:6px}
.pill{background:#f3f4f6;border:1px solid var(--line);border-radius:2px;padding:3px 8px;color:#374151;font-size:11px;font-weight:500}
.footer-alert{display:block;margin:40px 0 0;text-align:center;font-size:12px;font-weight:700;color:#a32020;line-height:1.55;padding:14px 16px;border:1px solid rgba(163,32,32,.25);background:rgba(163,32,32,.04)}
.ov-grid{display:grid;grid-template-columns:180px 1fr;gap:20px;align-items:stretch;margin-top:8px}
.ov-stat{background:var(--card);border:1px solid var(--line);border-radius:2px;padding:22px 20px;text-align:center;display:flex;flex-direction:column;justify-content:center}
.ov-stat-n{font-size:40px;font-weight:700;color:var(--navy);line-height:1}
.ov-stat-l{margin-top:8px;font-size:13px;color:var(--muted);font-weight:500}
.ov-panel{background:var(--card);border:1px solid var(--line);border-radius:2px;padding:18px 20px}
.ov-panel h2{font-size:15px;font-weight:700;margin-bottom:14px;color:var(--ink)}
.pie-wrap{display:flex;gap:28px;align-items:center;flex-wrap:wrap}
.pie-svg{width:210px;height:210px;flex-shrink:0}
.pie-svg a{cursor:pointer}
.pie-svg a path{transition:opacity .15s}
.pie-svg a:hover path,.pie-svg a:hover circle{opacity:.78}
.pie-mid{font-family:var(--font);font-size:28px;font-weight:700;fill:var(--navy)}
.pie-mid-l{font-family:var(--font);font-size:8px;font-weight:600;letter-spacing:.6px;fill:var(--muted)}
.pie-legend{list-style:none;display:grid;grid-template-columns:1fr 1fr;gap:2px 16px;flex:1;min-width:280px;font-size:12.5px;color:#374151}
.pie-legend a{display:grid;grid-template-columns:10px minmax(0,1fr) auto;align-items:center;gap:8px;text-decoration:none;color:inherit;padding:5px 8px;border-radius:2px}
.pie-legend a:hover{background:#eef3fb;color:var(--navy)}
.pie-legend li{min-width:0}
.pie-name{min-width:0;line-height:1.25}
.pie-swatch{width:10px;height:10px;border-radius:2px}
.pie-count{color:var(--navy);font-weight:700;font-variant-numeric:tabular-nums}
.emp-tools{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:14px}
.emp-search{flex:1;min-width:200px;border:1px solid var(--line);background:#fff;border-radius:2px;padding:10px 12px;font:inherit;font-size:14px;color:var(--ink)}
.emp-search:focus{outline:2px solid var(--navy);border-color:transparent}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:2px;overflow:hidden;background:#fff}
.seg button{appearance:none;border:0;border-left:1px solid var(--line);background:transparent;font:inherit;font-size:12px;font-weight:700;color:#374151;padding:9px 12px;cursor:pointer}
.seg button:first-child{border-left:0}
.seg button.on{background:var(--navy);color:#fff}
.emp-chip{display:flex;align-items:center;gap:8px;margin:0 0 12px;font-size:13px;color:#374151}
.emp-chip button{appearance:none;border:1px solid var(--line);background:#fff;color:var(--link);font:inherit;font-size:12px;font-weight:700;padding:4px 8px;border-radius:2px;cursor:pointer}
.emp-empty{font-size:13px;color:var(--muted);padding:8px 0 16px}
.emp-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}
.co-card{appearance:none;width:100%;text-align:left;border:1px solid var(--line);border-left:3px solid var(--navy);background:#fff;border-radius:2px;padding:14px 16px;cursor:pointer;font:inherit;color:inherit;display:flex;flex-direction:column;gap:6px}
.co-card:hover,.co-card:focus-visible{background:#f7f9fc;outline:none}
.co-card-top{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.co-card .co-name{font-size:15px;font-weight:700;color:var(--ink)}
.co-tk{font-size:12px;font-weight:700;color:var(--navy);letter-spacing:.02em}
.co-sec{font-size:12px;color:var(--muted)}
.co-ops{font-size:12px;color:#374151;line-height:1.4}
.co-meta{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.tag-bdr{display:inline-block;margin-left:6px;font-size:10px;font-weight:700;letter-spacing:.04em;color:var(--navy);background:#e8eef8;border:1px solid #d5e0f0;border-radius:2px;padding:1px 5px;vertical-align:1px}
.is-out{display:none !important}
#empCards[hidden],#empList[hidden],.emp-chip[hidden],.emp-empty[hidden]{display:none !important}
.ov-empty{font-size:13px;color:var(--muted);padding:8px 0 4px}
.mov-grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.mov-list{list-style:none}
.mov-list li{display:flex;justify-content:space-between;align-items:baseline;gap:12px;padding:8px 0;border-top:1px solid var(--line)}
.mov-list li:first-child{border-top:0}
.mov-name{font-size:14px;font-weight:700}
.mov-struct{display:block;font-size:12px;font-weight:500;color:var(--muted)}
.mov-when{font-size:12px;color:var(--muted);white-space:nowrap}
.destaque-list{list-style:none}
.destaque-list li{border-top:1px solid var(--line)}
.destaque-list li:first-child{border-top:0}
.destaque-list a{display:block;padding:12px 0;text-decoration:none;color:inherit}
.destaque-list a:hover{color:var(--link)}
.destaque-title{font-size:14px;font-weight:700}
.destaque-blurb{font-size:13px;color:var(--muted);margin-top:2px}
.destaque-report{display:inline-block;margin:0 0 12px;font-size:13px;font-weight:700;color:var(--link);text-decoration:none}
.destaque-report:hover{text-decoration:underline}
@media (max-width:860px){
  .layout{flex-direction:column}
  .sidebar{width:100%;flex-direction:row;overflow-x:auto;padding:8px;border-right:0;border-bottom:1px solid var(--line)}
  .nav-item{border-left:0;border-bottom:2px solid transparent;white-space:nowrap;padding:8px 12px}
  .nav-item.active{border-bottom-color:var(--navy)}
  .main{padding:20px 16px 48px}
  .col-sec,.col-ops{display:none}
  .data-table thead th:nth-child(3),.data-table thead th:nth-child(7){display:none}
  .ov-grid{grid-template-columns:1fr}
  .pie-legend{grid-template-columns:1fr}
  .mov-grid{grid-template-columns:1fr}
  .cat-grid{grid-template-columns:1fr}
  .emp-tools{flex-direction:column;align-items:stretch}
  .seg{width:100%}
  .seg button{flex:1}
  .topbar{height:auto;min-height:58px;padding:12px 16px;flex-wrap:wrap;gap:6px}
  .topbar-brand{font-size:17px}
  .topbar-brand span{font-size:14px;display:inline}
  .topbar-right{font-size:12px}
}
"""


def _pdf_cta(prefix: str = "./") -> str:
    if not PDF_NAME:
        return ""
    return (
        f'<a class="btn-primary" href="{prefix}{PDF_NAME}" target="_blank" '
        f'rel="noopener noreferrer">Abrir PDF · {REF.strftime("%d/%m/%Y")}</a>'
    )


def _hub_sidebar(active: str) -> str:
    def item(key: str, href: str, label: str) -> str:
        cls = "nav-item active" if active == key else "nav-item"
        return f'<a class="{cls}" href="{href}">{label}</a>'

    return f"""
  <nav class="sidebar" aria-label="Navegação">
    {item("overview", "./index.html", "Overview")}
    {item("empresas", "./empresas.html", "Empresas")}
    {item("estruturas", "./estruturas.html", "Estruturas")}
    {item("coes", "./coes/index.html", "COEs")}
    {item("educacao", "./educacao.html", "Educacional")}
  </nav>"""


def _hub_footer() -> str:
    return """
    <p class="footer-alert">
      <strong>MATERIAL DE USO INTERNO, NÃO ENVIAR AOS CLIENTES</strong><br />
      <strong>PARA INFORMAÇÕES OFICIAIS, ACESSAR O DIE DA OPERAÇÃO DISPONIBILIZADO NO ADMIN BTG</strong>
    </p>"""


def _collect_hub_data(sections: list[tuple[str, list[tuple[str, dict]]]]):
    cat_cards = []
    sections_html = []
    companies: dict[str, dict] = {}
    n_ops = 0

    for title, items in sections:
        meta = SECTION_META.get(title, {"id": slugify(title), "blurb": title, "color": "#1e4d7b"})
        sid = meta["id"]
        n = len(items)
        n_ops += n
        cat_cards.append(
            f"""<button type="button" class="cat-card" data-target="{sid}" style="--cat:{meta['color']}">
  <span class="cat-card-body">
    <span class="cat-card-top">
      <span class="cat-card-title">{html_esc(title)}</span>
      <span class="cat-card-count">{n} operaç{'ão' if n == 1 else 'ões'}</span>
    </span>
    <span class="cat-card-blurb">{html_esc(meta['blurb'])}</span>
  </span>
</button>"""
        )
        ops = []
        for slug, cfg in items:
            ops.append(_op_list_item(slug, cfg))
            t = cfg["ticker"]
            rs = cfg.get("research") or {}
            entry = companies.setdefault(
                t,
                {
                    "ticker": t,
                    "name": rs.get("company") or COMPANY_FALLBACK.get(t, t),
                    "brand": cfg["brand"],
                    "ops_titles": [],
                    "items": [],
                    "research": rs,
                },
            )
            if title not in entry["ops_titles"]:
                entry["ops_titles"].append(title)
            entry["items"].append((slug, cfg, title))
            if rs:
                entry["research"] = rs
                if rs.get("company"):
                    entry["name"] = rs["company"]
        sections_html.append(
            f"""
<section class="cat-section" id="{sid}" hidden>
  <div class="cat-section-head">
    <h2>{title} · {n} operaç{'ão' if n == 1 else 'ões'}</h2>
    <button type="button" class="cat-back" data-back>← Voltar</button>
  </div>
  <ul class="ops">{''.join(ops)}</ul>
</section>"""
        )
    return cat_cards, sections_html, companies, n_ops


def _sector_counts(companies: dict[str, dict]) -> list[tuple[str, int]]:
    from collections import Counter

    c: Counter[str] = Counter()
    for co in companies.values():
        rs = co.get("research") or {}
        sector = (rs.get("sector") or SECTOR_FALLBACK.get(co["ticker"]) or "Outros").strip() or "Outros"
        c[sector] += len(co["items"])
    return sorted(c.items(), key=lambda x: (-x[1], x[0]))


def _sector_pie_svg(counts: list[tuple[str, int]]) -> str:
    # Adjacent slices alternate dark and light so 14 setores stay readable.
    colors = [
        "#0F2A5C",
        "#5C8ED0",
        "#1D428A",
        "#8FB0DE",
        "#163E78",
        "#3E7C9A",
        "#2456A8",
        "#6AA8BC",
        "#0C4A62",
        "#9BB8C6",
        "#2A6494",
        "#4E86A8",
        "#1A5270",
        "#7AA0B8",
    ]
    total = sum(n for _, n in counts) or 1
    if not counts:
        return '<p class="ov-empty">Sem dados de setor nesta semana.</p>'

    cx = cy = 100.0
    r_out = 86.0
    r_in = 54.0
    paths = []
    legend = []
    angle = -90.0
    for i, (name, n) in enumerate(counts):
        frac = n / total
        sweep = frac * 360.0
        color = colors[i % len(colors)]
        href = "./empresas.html?setor=" + sector_slug(name)
        label = html_esc(name)
        if frac >= 0.999:
            shape = (
                f'<path d="M {cx} {cy - r_out} A {r_out} {r_out} 0 1 1 {cx - 0.01:.2f} {cy - r_out} '
                f'L {cx - 0.01:.2f} {cy - r_in} A {r_in} {r_in} 0 1 0 {cx} {cy - r_in} Z" '
                f'fill="{color}" fill-rule="evenodd"><title>{label}</title></path>'
            )
        else:
            gap = min(1.8, sweep * 0.18)
            a0 = math.radians(angle + gap / 2)
            a1 = math.radians(angle + sweep - gap / 2)
            large = 1 if (sweep - gap) > 180 else 0

            def _pt(radius: float, ang: float) -> tuple[float, float]:
                return cx + radius * math.cos(ang), cy + radius * math.sin(ang)

            x0, y0 = _pt(r_out, a0)
            x1, y1 = _pt(r_out, a1)
            xi1, yi1 = _pt(r_in, a1)
            xi0, yi0 = _pt(r_in, a0)
            d = (
                f"M {x0:.2f} {y0:.2f} A {r_out:.0f} {r_out:.0f} 0 {large} 1 {x1:.2f} {y1:.2f} "
                f"L {xi1:.2f} {yi1:.2f} A {r_in:.0f} {r_in:.0f} 0 {large} 0 {xi0:.2f} {yi0:.2f} Z"
            )
            shape = f'<path d="{d}" fill="{color}"><title>{label}</title></path>'
        paths.append(f'<a href="{href}">{shape}</a>')
        angle += sweep
        legend.append(
            f'<li><a href="{href}"><span class="pie-swatch" style="background:{color}"></span>'
            f'<span class="pie-name">{label}</span><span class="pie-count">{n}</span></a></li>'
        )
    n_sec = len(counts)
    sec_label = "SETOR" if n_sec == 1 else "SETORES"
    mid = (
        f'<text x="{cx:.0f}" y="104" text-anchor="middle" class="pie-mid">{n_sec}</text>'
        f'<text x="{cx:.0f}" y="118" text-anchor="middle" class="pie-mid-l">{sec_label}</text>'
    )
    return f"""
<div class="pie-wrap">
  <svg class="pie-svg" viewBox="0 0 200 200" role="img" aria-label="Operações por setor">{''.join(paths)}{mid}</svg>
  <ul class="pie-legend">{''.join(legend)}</ul>
</div>"""


def _move_list(rows: list[dict]) -> str:
    if not rows:
        return '<p class="ov-empty">Nenhuma</p>'
    items = []
    for row in rows:
        fixing = row["fixing"].strftime("%d/%m/%Y")
        items.append(
            "<li><span><span class=\"mov-struct\">"
            f"{html_esc(row['struct'])}</span>"
            f"<span class=\"mov-name\">{html_esc(row['ticker'])}</span></span>"
            f"<span class=\"mov-when\">{fixing}</span></li>"
        )
    return f'<ul class="mov-list">{"".join(items)}</ul>'


def _moves_html() -> str:
    if not SHOW_WEEK_MOVES:
        return ""
    moves = WEEK_MOVES
    if not moves:
        return ""
    prev = moves["prev_ref"].strftime("%d/%m/%Y")
    curr = moves["curr_ref"].strftime("%d/%m/%Y")
    return f"""
    <div class="sec-head">
      <h2>Movimento da semana</h2>
      <p>{curr} em relação a {prev}</p>
    </div>
    <div class="mov-grid">
      <div class="ov-panel">
        <h2>Entrou · {len(moves["entered"])}</h2>
        {_move_list(moves["entered"])}
      </div>
      <div class="ov-panel">
        <h2>Saiu · {len(moves["left"])}</h2>
        {_move_list(moves["left"])}
      </div>
    </div>"""


def _destaque_list(rows: list[dict]) -> str:
    if not rows:
        return '<p class="ov-empty">—</p>'
    items = []
    for d in rows:
        href = html_esc(d.get("href") or "#")
        title = html_esc(d.get("title") or "")
        blurb = html_esc(d.get("blurb") or "")
        ext = ' target="_blank" rel="noopener noreferrer"' if href.startswith("http") else ""
        report = d.get("report") or ""
        report_html = ""
        if report:
            report_href = html_esc(report)
            report_label = html_esc(d.get("report_label") or "Abrir relatório")
            report_html = (
                f'<a class="destaque-report" href="{report_href}" target="_blank" '
                f'rel="noopener noreferrer">{report_label} <span aria-hidden="true">→</span></a>'
            )
        items.append(
            f'<li><a href="{href}"{ext}><div class="destaque-title">{title}</div>'
            f'<div class="destaque-blurb">{blurb}</div></a>{report_html}</li>'
        )
    return f'<ul class="destaque-list">{"".join(items)}</ul>'


def overview_html(sections: list[tuple[str, list[tuple[str, dict]]]]) -> str:
    _cats, _secs, companies, n_ops = _collect_hub_data(sections)
    pie = _sector_pie_svg(_sector_counts(companies))
    ops_destaque = _destaque_list(OVERVIEW_OPS)
    destaques = _destaque_list(OVERVIEW_DESTAQUES)

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Overview — Prateleira Tática | BTG Pactual</title>
<style>{_hub_css()}</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-brand">btg pactual <span>prateleira tática</span></div>
  <div class="topbar-right">Distribuição · Renda Variável · Uso interno</div>
</header>
<div class="layout">
  {_hub_sidebar("overview")}
  <main class="main">
    <div class="page-head">
      <div>
        <h1>Overview</h1>
        <p class="sub">Resumo da semana · ref. {REF.strftime('%d/%m/%Y')}</p>
      </div>
      {_pdf_cta()}
    </div>
    <div class="ov-grid">
      <div class="ov-stat">
        <div class="ov-stat-n">{n_ops}</div>
        <div class="ov-stat-l">operações na prateleira</div>
      </div>
      <div class="ov-panel">
        <h2>Operações por setor</h2>
        {pie}
      </div>
    </div>
    {_moves_html()}
    <div class="sec-head">
      <h2>Operações em destaque</h2>
    </div>
    <div class="ov-panel">{ops_destaque}</div>
    <div class="sec-head">
      <h2>Leitura em destaque</h2>
    </div>
    <div class="ov-panel">{destaques}</div>
    {_hub_footer()}
  </main>
</div>
{_cf_beacon()}
</body>
</html>
"""


def _drill_script(trigger_sel: str) -> str:
    """JS: click rows/tabs → show matching .cat-section; back restores #homeBlock."""
    return f"""
(function(){{
  var home=document.getElementById('homeBlock');
  var triggers=[].slice.call(document.querySelectorAll('{trigger_sel}'));
  var sections=[].slice.call(document.querySelectorAll('.cat-section'));
  function show(id){{
    triggers.forEach(function(t){{ t.classList.toggle('active', t.getAttribute('data-target')===id); }});
    sections.forEach(function(s){{
      var on=s.id===id;
      if(on) s.removeAttribute('hidden'); else s.setAttribute('hidden','');
    }});
    if(id){{
      home.style.display='none';
      var el=document.getElementById(id);
      if(el) el.scrollIntoView({{behavior:'smooth',block:'start'}});
      history.replaceState(null,'',location.pathname+location.search+'#'+id);
    }} else {{
      home.style.display='';
      history.replaceState(null,'',location.pathname+location.search);
      window.scrollTo({{top:0,behavior:'smooth'}});
    }}
  }}
  triggers.forEach(function(t){{
    t.addEventListener('click',function(){{ show(t.getAttribute('data-target')); }});
    t.addEventListener('keydown',function(e){{
      if(e.key==='Enter' || e.key===' '){{ e.preventDefault(); show(t.getAttribute('data-target')); }}
    }});
  }});
  document.querySelectorAll('[data-back]').forEach(function(b){{
    b.addEventListener('click',function(){{ show(null); }});
  }});
  var hash=(location.hash||'').replace('#','');
  if(hash && document.getElementById(hash)) show(hash);
}})();
"""


def _empresas_filter_script() -> str:
    return r"""
(function(){
  var search=document.getElementById('empSearch');
  var empty=document.getElementById('empEmpty');
  var chip=document.getElementById('empSector');
  var list=document.getElementById('empList');
  var cards=document.getElementById('empCards');
  if(!search||!list) return;
  var items=[].slice.call(document.querySelectorAll('.co-item'));
  var params=new URLSearchParams(location.search);
  var setor=params.get('setor')||'';
  var kind='all';
  function norm(s){
    return (s||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
  }
  function apply(){
    var nq=norm(search.value);
    var n=0;
    items.forEach(function(el){
      var ok=true;
      if(setor && el.getAttribute('data-sector')!==setor) ok=false;
      if(kind==='bdr' && el.getAttribute('data-kind')!=='bdr') ok=false;
      if(kind==='local' && el.getAttribute('data-kind')==='bdr') ok=false;
      if(nq && norm(el.getAttribute('data-q')).indexOf(nq)<0) ok=false;
      el.classList.toggle('is-out', !ok);
      if(ok && el.tagName==='TR') n++;
    });
    if(empty) empty.hidden=n>0;
  }
  if(setor && chip){
    var sample=document.querySelector('[data-sector="'+setor.replace(/"/g,'')+'"]');
    chip.querySelector('span').textContent='Setor: '+(sample?sample.getAttribute('data-sector-label'):setor);
    chip.hidden=false;
  }
  var clear=document.getElementById('empSectorClear');
  if(clear) clear.addEventListener('click',function(){
    setor='';
    if(chip) chip.hidden=true;
    history.replaceState(null,'',location.pathname+location.hash);
    apply();
  });
  search.addEventListener('input',apply);
  document.querySelectorAll('[data-filter]').forEach(function(b){
    b.addEventListener('click',function(){
      kind=b.getAttribute('data-filter');
      document.querySelectorAll('[data-filter]').forEach(function(x){
        x.classList.toggle('on', x===b);
      });
      apply();
    });
  });
  function setView(v){
    list.hidden=v!=='list';
    cards.hidden=v!=='cards';
    document.querySelectorAll('[data-view]').forEach(function(b){
      b.classList.toggle('on', b.getAttribute('data-view')===v);
    });
    try{ localStorage.setItem('prateleira-co-view', v); }catch(e){}
  }
  document.querySelectorAll('[data-view]').forEach(function(b){
    b.addEventListener('click',function(){ setView(b.getAttribute('data-view')); });
  });
  var saved='cards';
  try{ saved=localStorage.getItem('prateleira-co-view')||'cards'; }catch(e){}
  setView(saved==='list'?'list':'cards');
  apply();
})();
"""


def hub_html(sections: list[tuple[str, list[tuple[str, dict]]]]) -> str:
    _cat_cards, _sections_html, companies, _n_ops = _collect_hub_data(sections)

    spot_rows = []
    spot_cards = []
    company_sections = []
    for t, c in companies.items():
        rs = c["research"] or {}
        sector = (rs.get("sector") or SECTOR_FALLBACK.get(t) or "—").strip() or "—"
        rec = rs.get("rec_lbl") or "—"
        pa = fmt_brl(rs["target"]) if rs.get("target") is not None else "—"
        up_html = "—"
        if rs.get("upside") is not None:
            up = rs["upside"]
            cls = "up" if up > 0 else ("down" if up < 0 else "")
            arrow = " ↑" if up > 0 else (" ↓" if up < 0 else "")
            up_lbl = ("+" if up > 0 else "") + f"{up:.1f}".replace(".", ",") + "%" + arrow
            up_html = f'<span class="chg {cls}">{up_lbl}</span>'
        ops_lbl = " · ".join(c["ops_titles"])
        co_id = "co-" + slugify(t)
        n_ops_co = len(c["items"])
        kind = "bdr" if is_bdr(t) else "local"
        bdr_tag = '<span class="tag-bdr">BDR</span>' if kind == "bdr" else ""
        sec_slug = sector_slug(sector)
        q = " ".join([c["name"], t, sector, ops_lbl, rec])
        attrs = (
            f'data-target="{co_id}" data-sector="{html_esc(sec_slug)}" '
            f'data-sector-label="{html_esc(sector)}" data-kind="{kind}" '
            f'data-q="{html_esc(q)}"'
        )
        spot_rows.append(
            f"""
<tr class="spot co-item" {attrs} tabindex="0" role="button">
  <td class="col-co"><span class="co-name">{html_esc(c['name'])}</span></td>
  <td class="col-tk">{html_esc(t)}{bdr_tag}</td>
  <td class="col-sec">{html_esc(sector)}</td>
  <td class="col-rec">{html_esc(rec)}</td>
  <td class="col-pa">{pa}</td>
  <td class="col-up">{up_html}</td>
  <td class="col-ops">{html_esc(ops_lbl)}</td>
</tr>"""
        )
        pa_pill = f'<span class="pill">PA {pa}</span>' if pa != "—" else ""
        rec_pill = f'<span class="pill">{html_esc(rec)}</span>' if rec != "—" else ""
        spot_cards.append(
            f"""
<button type="button" class="co-card spot co-item" {attrs}>
  <span class="co-card-top"><span class="co-name">{html_esc(c['name'])}</span><span class="co-tk">{html_esc(t)}{bdr_tag}</span></span>
  <span class="co-sec">{html_esc(sector)}</span>
  <span class="co-meta">{rec_pill}{pa_pill}{up_html}</span>
  <span class="co-ops">{html_esc(ops_lbl)}</span>
</button>"""
        )
        co_ops = "".join(_op_list_item(slug, cfg) for slug, cfg, _title in c["items"])
        company_sections.append(
            f"""
<section class="cat-section" id="{co_id}" hidden>
  <div class="cat-section-head">
    <h2>{html_esc(c['name'])} · {html_esc(t)} · {n_ops_co} operaç{'ão' if n_ops_co == 1 else 'ões'}</h2>
    <button type="button" class="cat-back" data-back>← Voltar</button>
  </div>
  <ul class="ops">{co_ops}</ul>
</section>"""
        )

    spotlights = f"""
<div class="emp-tools">
  <input class="emp-search" id="empSearch" type="search" placeholder="Buscar empresa, ticker ou setor" autocomplete="off">
  <div class="seg" role="group" aria-label="Tipo">
    <button type="button" data-filter="all" class="on">Todas</button>
    <button type="button" data-filter="bdr">BDRs</button>
    <button type="button" data-filter="local">Sem BDRs</button>
  </div>
  <div class="seg" role="group" aria-label="Visualização">
    <button type="button" data-view="list">Lista</button>
    <button type="button" data-view="cards" class="on">Cards</button>
  </div>
</div>
<p class="emp-chip" id="empSector" hidden><span></span><button type="button" id="empSectorClear">Limpar setor</button></p>
<p class="emp-empty" id="empEmpty" hidden>Nenhuma empresa com esse filtro.</p>
<section class="spotlights" id="spotlights" aria-label="Empresas">
  <div class="table-wrap" id="empList" hidden>
    <table class="data-table">
      <thead>
        <tr>
          <th>Empresa</th><th>Ticker</th><th>Setor</th><th>Research</th><th>PA</th><th>Upside</th><th>Estruturas</th>
        </tr>
      </thead>
      <tbody>{''.join(spot_rows)}</tbody>
    </table>
  </div>
  <div class="emp-cards" id="empCards">{''.join(spot_cards)}</div>
</section>"""

    body = "\n".join(company_sections)

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Empresas — Prateleira Tática | BTG Pactual</title>
<style>{_hub_css()}</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-brand">btg pactual <span>prateleira tática</span></div>
  <div class="topbar-right">Distribuição · Renda Variável · Uso interno</div>
</header>
<div class="layout">
  {_hub_sidebar("empresas")}
  <main class="main">
    <div class="page-head">
      <div>
        <h1>Empresas</h1>
        <p class="sub">Busque, filtre e clique para abrir as estruturas · ref. {REF.strftime('%d/%m/%Y')}</p>
      </div>
      {_pdf_cta()}
    </div>
    <div id="homeBlock">
      {spotlights}
    </div>
    {body}
    {_hub_footer()}
  </main>
</div>
<script>{_drill_script('.spot')}</script>
<script>{_empresas_filter_script()}</script>
</body>
</html>
"""


def estruturas_html(sections: list[tuple[str, list[tuple[str, dict]]]]) -> str:
    cat_cards, sections_html, _companies, _n_ops = _collect_hub_data(sections)
    cats = "\n".join(cat_cards)
    body = "\n".join(sections_html)

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Estruturas — Prateleira Tática | BTG Pactual</title>
<style>{_hub_css()}</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-brand">btg pactual <span>prateleira tática</span></div>
  <div class="topbar-right">Distribuição · Renda Variável · Uso interno</div>
</header>
<div class="layout">
  {_hub_sidebar("estruturas")}
  <main class="main">
    <div class="page-head">
      <div>
        <h1>Estruturas</h1>
        <p class="sub">Selecione o produto para ver as operações · ref. {REF.strftime('%d/%m/%Y')}</p>
      </div>
      {_pdf_cta()}
    </div>
    <div id="homeBlock">
      <div class="cat-grid" id="catGrid">{cats}</div>
    </div>
    {body}
    {_hub_footer()}
  </main>
</div>
<script>{_drill_script('.cat-card')}</script>
</body>
</html>
"""



def patch_root_index():
    idx = REPO / "index.html"
    text = idx.read_text(encoding="utf-8")
    if "./prateleira/" in text or "Prateleira Tática" in text and "prateleira/" in text:
        return
    block = """
      <li class="op-block">
        <a class="op" href="./prateleira/">
          <div class="op-top">
            <span class="op-title">Prateleira Tática</span>
            <span class="op-ticker">SEMANAL</span>
          </div>
          <p class="op-blurb">Hub semanal de operações (SOC, Smart Hedge, Triplo, Call Spread, Collar, Call KO, POP, One Touch) + PDF da prateleira.</p>
          <div class="op-meta">
            <span class="pill">Atualização semanal</span>
            <span class="pill">PDF</span>
          </div>
          <div class="op-cta">Abrir hub →</div>
        </a>
      </li>
"""
    needle = '<ul class="ops">'
    if needle not in text:
        return
    text = text.replace(needle, needle + block, 1)
    idx.write_text(text, encoding="utf-8")


def main():
    global REF, WEEK_MOVES
    ROOT.mkdir(parents=True, exist_ok=True)
    if OPS.exists():
        shutil.rmtree(OPS)
    OPS.mkdir(parents=True, exist_ok=True)

    soc_rows, smart_rows = SOC, SMART
    smart_coupon_rows: list = []
    acel_rows, acel_dyn_rows, triplo_rows = ACEL_KO, [], TRIPLO
    cs_rows, collar_rows = CALL_SPREAD, COLLAR
    call_ko_rows = CALL_KO
    pop_row = POP
    ot_rows = ONE_TOUCH
    put_fin_rows = PUT_FIN
    car_rows: list = []
    smart_up_rows: list = []
    twip_rows: list = []
    twip_coupon_rows: list = []
    put_ativo_rows: list = []
    try:
        from _excel_week import (
            ensure_put_financiada_bova11,
            load_excel_week,
            load_previous_week,
            moves_summary,
            summary,
            week_moves,
        )

        ensure_put_financiada_bova11()
        week = load_excel_week()
        if week:
            REF = week.ref
            soc_rows = week.SOC
            smart_rows = []
            smart_coupon_rows = list(week.SMART_COUPON)
            # Na aba 30.11 as ANTH34 estão em Smart Hedge, mas put = call acima do par: é Smart Coupon.
            for row in week.SMART:
                ticker, fixing, put, call, ki, _bid = row
                if ticker == "ANTH34" and put == call and put > 100:
                    smart_coupon_rows.append((ticker, fixing, put, call, ki))
                else:
                    smart_rows.append(row)
            week.SMART = smart_rows
            week.SMART_COUPON = smart_coupon_rows
            acel_rows = week.ACEL_KO
            acel_dyn_rows = week.ACEL_DYN
            triplo_rows = week.TRIPLO
            cs_rows = week.CALL_SPREAD
            collar_rows = week.COLLAR
            call_ko_rows = week.CALL_KO
            pop_row = week.POP
            ot_rows = week.ONE_TOUCH
            put_fin_rows = week.PUT_FIN or (PUT_FIN if week.sheet == "03.11.26" else [])
            car_rows = week.CAR
            smart_up_rows = week.SMART_UP
            twip_rows = week.TWIP
            twip_coupon_rows = week.TWIP_COUPON
            put_ativo_rows = week.PUT_ATIVO
            n_ops = (
                len(week.SOC)
                + len(week.SMART)
                + len(smart_coupon_rows)
                + len(week.ACEL_KO)
                + len(week.ACEL_DYN)
                + len(week.TRIPLO)
                + len(week.CALL_SPREAD)
                + len(week.COLLAR)
                + len(week.CALL_KO)
                + (1 if week.POP else 0)
                + len(week.ONE_TOUCH)
                + len(put_fin_rows)
                + len(car_rows)
                + len(smart_up_rows)
                + len(twip_rows)
                + len(twip_coupon_rows)
                + len(put_ativo_rows)
            )
            if n_ops == 0:
                raise SystemExit(f"excel_empty sheet={week.sheet} — nenhuma operação lida")
            text = summary(week)
            try:
                prev = load_previous_week()
                if prev:
                    WEEK_MOVES = week_moves(week, prev)
                    text += "\n" + moves_summary(WEEK_MOVES)
                    print(
                        "week_moves",
                        prev.sheet,
                        "entrou",
                        len(WEEK_MOVES["entered"]),
                        "saiu",
                        len(WEEK_MOVES["left"]),
                    )
                else:
                    print("week_moves none")
            except Exception as exc:
                print("week_moves_fail", exc)
            (ROOT / "_excel_week.txt").write_text(text, encoding="utf-8")
            print("excel_sheet", week.sheet, "ref", REF.isoformat(), "n", n_ops)
        else:
            raise SystemExit("excel_fail — aba da semana não carregou; hub não gerado")
    except SystemExit:
        raise
    except Exception as exc:
        raise SystemExit(f"excel_fail {exc} — hub não gerado") from exc

    ok_pdf = copy_pdf()
    print("pdf_copied", ok_pdf)

    sections: list[tuple[str, list]] = []
    all_ops = []

    def add_section(title: str, items: list) -> None:
        if not items:
            return
        sections.append((title, items))
        all_ops.extend(items)

    add_section("SOC", [make_soc(*r) for r in soc_rows])
    add_section("Cupom Alto Retorno", [make_car(*r) for r in car_rows])
    add_section("Smart Hedge", [make_sh(*r) for r in smart_rows])
    add_section("Smart Coupon", [make_smart_coupon(*r) for r in smart_coupon_rows])
    add_section("Smart Up", [make_smart_up(*r) for r in smart_up_rows])
    add_section("TWIP", [make_twip(*r) for r in twip_rows])
    add_section("TWIP Coupon", [make_twip_coupon(*r) for r in twip_coupon_rows])
    add_section("Compra de Put com Ativo", [make_put_ativo(*r) for r in put_ativo_rows])
    add_section("Aceleradora Dinâmica", [make_acel(*r) for r in acel_dyn_rows])
    add_section("Aceleradora KO com Ativo", [make_acel_ko_ativo(*r) for r in acel_rows])
    add_section("Triplo Retorno KO", [make_triplo(*r) for r in triplo_rows])
    add_section("Compra de Call Spread", [make_call_spread(*r) for r in cs_rows])
    add_section("Collar", [make_collar(*r) for r in collar_rows])
    add_section("Call KO com Rebate", [make_call_ko(*r) for r in call_ko_rows])
    if pop_row:
        add_section("POP", [make_pop(*pop_row)])
    add_section("One Touch de Alta", [make_ot(*r) for r in ot_rows])
    add_section("Put Financiada com Ativo", [make_put_financiada(*r) for r in put_fin_rows])

    tickers = [cfg["ticker"] for _, cfg in all_ops]
    try:
        research = fetch_research(tickers)
    except Exception as exc:
        print("research_fail", exc)
        if RESEARCH_SNAP.exists():
            research = json.loads(RESEARCH_SNAP.read_text(encoding="utf-8"))
        else:
            research = {}

    # Máx./mín. 52 semanas (Yahoo) — mesmo bloco do Dia D, sob a estrutura.
    try:
        import _range_52w

        uniq = list(dict.fromkeys(t.upper() for t in tickers))
        merged = dict(_range_52w.load())
        fetched = _range_52w.fetch_all(uniq)
        merged.update(fetched)
        _range_52w.save(merged)
        print("range_52w", len(fetched), "of", len(uniq))
    except Exception as exc:
        print("range_52w_fail", exc)

    ref_br = REF.strftime("%d/%m/%Y")
    for slug, cfg in all_ops:
        cfg["research"] = research.get(cfg["ticker"], {})
        rs = cfg["research"]
        up = rs.get("upside")
        if up is not None:
            xmax = cfg.get("x_max", 80)
            xmin = cfg.get("x_min", -50)
            if up > xmax - 8:
                xmax = int(math.ceil((up + 10) / 10.0) * 10)
            if up < xmin + 8:
                xmin = int(math.floor((up - 10) / 10.0) * 10)
            # Expande só o eixo X p/ caber o PA; não achata o Y do payoff (ex.: SOC cupom ~3–7%).
            cfg["x_max"] = xmax
            cfg["x_min"] = xmin
        cfg["research_html"] = research_html(cfg)
        cfg["research_insights_html"] = research_insights_html(cfg)
        try:
            import _range_52w

            spot_ref = rs.get("price")
            cfg["range_52w_html"] = _range_52w.range_block_html(
                cfg["ticker"],
                spot=float(spot_ref) if spot_ref is not None else None,
                as_of_phrase=f"até a ref. {ref_br}",
            )
        except Exception:
            cfg["range_52w_html"] = ""

    for slug, cfg in all_ops:
        d = OPS / slug
        d.mkdir(parents=True, exist_ok=True)
        write_out(d / "index.html", op_page(cfg))

    write_out(ROOT / "index.html", overview_html(sections))
    write_out(ROOT / "empresas.html", hub_html(sections))
    write_out(ROOT / "estruturas.html", estruturas_html(sections))
    patch_root_index()
    print("ops", len(all_ops))
    for slug, cfg in all_ops[:5]:
        print(slug, cfg["pills"])


if __name__ == "__main__":
    main()
