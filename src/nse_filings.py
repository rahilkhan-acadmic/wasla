"""
A group parent's own (standalone) annual figures, from its NSE results filing
(Grasim strategy Phase 2, doc/score-data-quality.md).

Why: a group that consolidates a lender (GRASIM with Aditya Birla Capital,
M&M with Mahindra Finance) has the lender's loans and borrowings swamping its
consolidated balance sheet, so its consolidated Altman zone means nothing.
The parent company's own figures are the comparable ones.

Where the figures come from: every listed company files its quarterly and
annual results with NSE as an "Integrated Filing", which NSE publishes as an
HTML rendering at
  https://nsearchives.nseindia.com/corporate/ixbrl/INTEGRATED_FILING_INDAS_<id>_<ddmmyyyyhhmmss>_iXBRL_WEB.html
with standalone and consolidated filed separately. These pages can be
fetched. Finding a filing's ID needs NSE's results API, which is
bot-protected (Akamai), so the IDs are curated by hand in
data/company_structure.json ("filings"), once a year after the annual
results. tests/test_nse_filings.py fails when a curated filing is more than 15
months past its period end, so a forgotten update gets noticed.

The pages are plain HTML tables (no ix: tags). Each row is a label followed
by values. Profit-and-loss rows have one column per period (the quarter, then
the year); balance-sheet rows have one. Amounts are in the filing's stated
rounding (Lakhs for most large companies), and parse_filing converts them to
rupees.
"""

import html
import re
from datetime import date, datetime
from typing import Callable, Optional

ROUNDING = {"actual": 1.0, "thousands": 1e3, "lakhs": 1e5, "millions": 1e6, "crores": 1e7, "billions": 1e9}

# label in the filing -> our key. The first matching row wins (later rows
# with the same label are cash-flow or notes repeats).
_PERIOD_ROWS = {
    "revenue from operations": "sales",
    "total profit before tax": "pretax_income",
    "finance costs": "finance_costs",
}
_POINT_ROWS = {
    "total current assets": "current_assets",
    "total current liabilities": "current_liabilities",
    "total assets": "total_assets",
    "total liabilities": "total_liabilities",
    "equity share capital": "share_capital",
    "other equity": "other_equity",
    "total equity": "total_equity",
}
_HEADER_ROWS = {
    "nse symbol": "symbol",
    "nature of report standalone or consolidated": "nature",
    "date of start of reporting period": "starts",
    "date of end of reporting period": "ends",
    "level of rounding used in financial results": "rounding",
    "description of presentation currency": "currency",
}


class FilingError(ValueError):
    """The page is not the filing expected, or lacks a figure we need."""


def _rows(page: str):
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", td)).split())
                 for td in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        cells = [c for c in cells if c]
        # Drop a leading row marker ("1", "A", "(e)", "(iv)").
        if cells and re.fullmatch(r"[0-9]{1,2}|[A-Z]|\([a-z0-9]{1,4}\)", cells[0]):
            cells = cells[1:]
        if len(cells) >= 2:
            yield cells[0].lower(), cells[1:]


def _number(text: str) -> Optional[float]:
    t = text.replace(",", "").strip()
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _date(text: str) -> Optional[date]:
    try:
        return datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        return None


def parse_filing(page: str) -> dict:
    """{symbol, nature, period_start, period_end, currency, rounding,
    figures: {key: rupees}} for the full-year column. Raises FilingError
    when the header or a needed figure is missing."""
    header, period, point = {}, {}, {}
    for label, values in _rows(page):
        if label in _HEADER_ROWS and _HEADER_ROWS[label] not in header:
            header[_HEADER_ROWS[label]] = values
        elif label in _PERIOD_ROWS and _PERIOD_ROWS[label] not in period:
            nums = [_number(v) for v in values]
            if all(n is not None for n in nums):
                period[_PERIOD_ROWS[label]] = nums
        elif label in _POINT_ROWS and _POINT_ROWS[label] not in point:
            n = _number(values[0])
            if n is not None:
                point[_POINT_ROWS[label]] = n

    for k in ("symbol", "nature", "starts", "ends", "rounding"):
        if k not in header:
            raise FilingError(f"filing header has no {k}")
    starts = [_date(s) for s in header["starts"]]
    ends = [_date(s) for s in header["ends"]]
    if None in starts or None in ends or len(starts) != len(ends):
        raise FilingError(f"unreadable reporting periods {header['starts']} / {header['ends']}")
    # The full-year column is the one with the earliest start.
    col = min(range(len(starts)), key=lambda i: starts[i])
    if (ends[col] - starts[col]).days < 360:
        raise FilingError("filing has no full-year column")
    scale = ROUNDING.get(header["rounding"][0].lower())
    if scale is None:
        raise FilingError(f"unknown rounding {header['rounding'][0]!r}")

    figures = {}
    for key, nums in period.items():
        if len(nums) != len(starts):
            raise FilingError(f"{key}: {len(nums)} values for {len(starts)} periods")
        figures[key] = nums[col] * scale
    figures.update({k: v * scale for k, v in point.items()})
    missing = [k for k in list(_PERIOD_ROWS.values()) + list(_POINT_ROWS.values()) if k not in figures]
    if missing:
        raise FilingError(f"filing lacks {', '.join(missing)}")
    return {
        "symbol": header["symbol"][0].upper(),
        "nature": header["nature"][0].lower(),
        "period_start": starts[col].isoformat(),
        "period_end": ends[col].isoformat(),
        "currency": (header.get("currency") or ["INR"])[0],
        "rounding": header["rounding"][0],
        "figures": figures,
    }


def altman_financials(figures: dict, market_value_equity: Optional[float],
                      share_premium: Optional[float]) -> dict:
    """The Altman inputs for a standalone parent, in the shape scoring and
    altman_inputs expect.

    * retained earnings = other equity - securities premium (the filing does
      not split premium out; the consolidated premium from Yahoo is the
      parent's own, since a subsidiary's premium is eliminated on
      consolidation), as for every Indian filer (altman_inputs.py);
    * EBIT = profit before tax + finance costs;
    * market value of equity = the listed parent's market capitalisation,
      which is the same company whichever statements are used."""
    re_ = figures["other_equity"] - (share_premium or 0.0)
    return {
        "total_assets": figures["total_assets"],
        "total_liabilities": figures["total_liabilities"],
        "current_assets": figures["current_assets"],
        "current_liabilities": figures["current_liabilities"],
        "retained_earnings": re_,
        "ebit": figures["pretax_income"] + figures["finance_costs"],
        "sales": figures["sales"],
        "market_value_equity": market_value_equity,
        "book_value_equity": figures["total_equity"],
    }


def standalone_for(record: dict, filings: dict, fetch_text: Callable[[str], str]) -> dict:
    """The `standalone` block for one snapshot record: the parsed figures,
    or {"source_url", "error"} when the page can't be used. Never raises."""
    url = filings.get("standalone")
    out = {"source_url": url, "period_end": filings.get("period_end")}
    try:
        parsed = parse_filing(fetch_text(url))
        if parsed["nature"] != "standalone":
            raise FilingError(f"filing is {parsed['nature']}, not standalone")
        if parsed["symbol"] != record["symbol"].upper():
            raise FilingError(f"filing is for {parsed['symbol']}, not {record['symbol']}")
        if parsed["period_end"] != filings.get("period_end"):
            raise FilingError(f"filing ends {parsed['period_end']}, curated as {filings.get('period_end')}")
        fin = record.get("financials") or {}
        detail = record.get("detail") or {}
        out["financials"] = altman_financials(parsed["figures"], fin.get("market_value_equity"),
                                              detail.get("share_premium"))
        out["currency"] = parsed["currency"]
    except Exception as e:  # a bad page must never fail the snapshot
        out["error"] = f"{type(e).__name__}: {e}"[:200]
    return out


def attach_standalone(companies: list[dict], universe: str, fetch_text: Callable[[str], str]) -> int:
    """Add `standalone` to each curated group in `companies` that has a
    standalone filing. Returns how many got usable figures."""
    import company_structure
    ok = 0
    for rec in companies:
        group = company_structure.group_for(rec.get("symbol", ""), universe)
        filings = (group or {}).get("filings") or {}
        if not filings.get("standalone"):
            continue
        rec["standalone"] = standalone_for(rec, filings, fetch_text)
        ok += "financials" in rec["standalone"]
    return ok
