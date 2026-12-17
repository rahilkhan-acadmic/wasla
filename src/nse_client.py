"""
Indian market data client -- drop-in replacement for edgar_client.py's role,
built on yfinance since India doesn't have a free structured filings API
equivalent to SEC EDGAR.

Usage: append .NS for NSE or .BO for BSE to the ticker, e.g.:
    RELIANCE.NS, TCS.NS, INFY.NS, RELIANCE.BO

IMPORTANT:
  - Needs outbound internet access to Yahoo Finance's endpoints -- won't work
    in network-sandboxed environments. Run on your own machine/server.
  - yfinance's financial statement coverage for small/micro-caps (i.e. many
    penny stocks) is inconsistent -- some line items may come back missing.
    For anything beyond a quick prototype, budget for Screener.in's paid API
    or NSE/BSE data directly (see README) for more reliable small-cap coverage.
  - Unlike SEC EDGAR, yfinance DOES give you live market cap directly, so
    market_value_equity is populated automatically here (an advantage over
    the US EDGAR path, which needs a separate price source).
"""

import time
from typing import Optional

import yfinance as yf

# Maps our internal field names -> possible row labels yfinance uses in its
# balance_sheet / income_stmt DataFrames. Labels can vary slightly by company/
# reporting standard, so a few aliases are listed per concept.
BALANCE_SHEET_ALIASES = {
    "total_assets": ["Total Assets"],
    "total_liabilities": ["Total Liabilities Net Minority Interest", "Total Liab"],
    "current_assets": ["Current Assets"],
    "current_liabilities": ["Current Liabilities"],
    "retained_earnings": ["Retained Earnings"],
}
INCOME_STMT_ALIASES = {
    "ebit": ["EBIT", "Operating Income"],
    # Yahoo stopped returning the TotalRevenue row around 2026-12-08
    # (yfinance issue #3095) while OperatingRevenue is still published; the
    # 2026-12-13 snapshots came back with sales missing for every company
    # (all 250 NSE ones), so nothing could be scored. Prefer Total
    # Revenue when it exists, else Operating Revenue (the same figure for
    # most companies).
    "sales": ["Total Revenue", "Operating Revenue"],
}

# Extra rows kept for diagnosis, not scored (doc/score-data-quality.md,
# Phase 2). Under Ind AS, Yahoo's "Retained Earnings" looks like only one
# line of Other equity (Alok: -249.9B vs reserves -220.2B; Grasim and NTPC
# implausibly low), and its EBIT can differ from profit before tax plus
# finance cost. These rows let the snapshot show the size of both gaps
# across the whole index before any formula changes.
DETAIL_BALANCE_SHEET_ALIASES = {
    "share_capital": ["Common Stock", "Capital Stock"],
    "share_premium": ["Additional Paid In Capital"],
    "stockholders_equity": ["Stockholders Equity", "Common Stock Equity"],
    "minority_interest": ["Minority Interest"],
    "total_equity": ["Total Equity Gross Minority Interest"],
    "other_equity_adjustments": ["Other Equity Adjustments"],
    "total_debt": ["Total Debt"],
    "cash": ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"],
}
DETAIL_INCOME_STMT_ALIASES = {
    "pretax_income": ["Pretax Income"],
    "interest_expense": ["Interest Expense", "Interest Expense Non Operating"],
    "ebitda": ["EBITDA", "Normalized EBITDA"],
    "net_income": ["Net Income Common Stockholders", "Net Income"],
}


def _label_used(df, aliases: list[str], column) -> Optional[str]:
    """Which alias row _value_at() would take its value from."""
    if df is None or df.empty or column is None or column not in df.columns:
        return None
    for label in aliases:
        if label in df.index:
            v = df.at[label, column]
            if v is not None and v == v:
                return label
    return None


def _first_available(df, aliases: list[str]) -> Optional[float]:
    """Return the most recent (first column) value for the first matching
    row label found in a yfinance financial statement DataFrame."""
    if df is None or df.empty:
        return None
    for label in aliases:
        if label in df.index:
            series = df.loc[label].dropna()
            if not series.empty:
                return float(series.iloc[0])  # most recent period
    return None


def fetch_financials_for_ticker(ticker: str, polite_delay: float = 0.5) -> dict:
    """Ticker (with .NS or .BO suffix) -> extracted financial fields dict,
    same shape as edgar_client.fetch_financials_for_ticker's output."""
    t = yf.Ticker(ticker)
    time.sleep(polite_delay)  # be polite to Yahoo's endpoints

    balance_sheet = t.balance_sheet
    income_stmt = t.income_stmt

    out = {}
    for field, aliases in BALANCE_SHEET_ALIASES.items():
        out[field] = _first_available(balance_sheet, aliases)
    for field, aliases in INCOME_STMT_ALIASES.items():
        out[field] = _first_available(income_stmt, aliases)

    # yfinance gives us live market cap directly -- a real advantage over
    # EDGAR, which has no price data at all -- but only usable when it's in
    # the same currency as the statements (see _market_cap_and_currency).
    out["market_value_equity"], _, _ = _market_cap_and_currency(t)

    if out.get("total_assets") is not None and out.get("total_liabilities") is not None:
        out["book_value_equity"] = out["total_assets"] - out["total_liabilities"]
    else:
        out["book_value_equity"] = None

    # NOTE: the returned keys must stay exactly these nine -- this dict goes
    # straight into features.financials_from_dict -> Financials(**d), which
    # rejects unknown keys.
    return out


def _market_cap_and_currency(t) -> tuple[Optional[float], Optional[str], bool]:
    """(market_cap_or_None, statements_currency, currency_mismatch).

    The statements' currency can differ from the trading currency: Infosys
    and HCL Tech trade in INR on NSE, but Yahoo carries their USD
    statements. Mixing an INR market cap with USD liabilities inflated
    Infosys's Altman market-value ratio to ~700 (peers: 1.6-17) in the live
    training dataset of 2026-11-10. On a mismatch the market cap is dropped
    (None), and features.financials_from_dict falls back to book value of
    equity, exactly as it does for any missing market cap. Converting with
    an FX rate would need a rate source and a date policy; not worth it for
    a handful of companies. Costs one extra request (t.info)."""
    try:
        fi = t.fast_info
        market_cap = fi.get("marketCap")
        trading_currency = fi.get("currency")
    except Exception:
        market_cap, trading_currency = None, None

    info = {}
    try:
        info = t.info or {}
    except Exception:
        pass
    if market_cap is None:
        market_cap = info.get("marketCap")
    financial_currency = info.get("financialCurrency") or trading_currency
    mismatch = bool(financial_currency and trading_currency and financial_currency != trading_currency)
    return (None if mismatch else market_cap), financial_currency, mismatch


def _value_at(df, aliases: list[str], column) -> Optional[float]:
    """Value of the first alias row that is non-null in exactly `column`.
    Unlike _first_available(), never falls back to an older period."""
    if df is None or df.empty or column is None or column not in df.columns:
        return None
    for label in aliases:
        if label in df.index:
            v = df.at[label, column]
            if v is not None and v == v:  # not None / NaN
                return float(v)
    return None


def _latest_column(df, aliases: list[str]):
    """Newest period column in which the first available alias row has a value."""
    if df is None or df.empty:
        return None
    for label in aliases:
        if label in df.index:
            series = df.loc[label].dropna()
            if not series.empty:
                return series.index[0]
    return None


def fetch_financials_with_period(ticker: str, polite_delay: float = 0.5, with_name: bool = False) -> dict:
    """fetch_financials_for_ticker's fields plus, for display:
        as_of     period-end date of the latest annual balance sheet
        currency  currency of the financial statements (Yahoo's
                  financialCurrency; usually INR for .NS/.BO, but e.g. USD
                  for Infosys)
        currency_mismatch  True when that differs from the trading
                  currency; market_value_equity is then None (see below)
        name      company short name (only when with_name=True)
    Used by market_data.py for the dashboard's ticker auto-fill. Not used by
    training, which has its own as-of handling."""
    t = yf.Ticker(ticker)
    time.sleep(polite_delay)

    balance_sheet = t.balance_sheet
    income_stmt = t.income_stmt

    # Every figure comes from ONE fiscal year: the latest balance sheet's
    # period, and the income statement column for the same period-end (or
    # its newest column if the dates don't line up). A gap is left missing
    # rather than filled from an older year -- mixing years would put a
    # misleading "as of" label on the auto-filled form.
    bs_col = _latest_column(balance_sheet, BALANCE_SHEET_ALIASES["total_assets"])
    if income_stmt is not None and not income_stmt.empty:
        inc_col = bs_col if bs_col in income_stmt.columns else income_stmt.columns[0]
    else:
        inc_col = None

    out = {}
    for field, aliases in BALANCE_SHEET_ALIASES.items():
        out[field] = _value_at(balance_sheet, aliases, bs_col)
    for field, aliases in INCOME_STMT_ALIASES.items():
        out[field] = _value_at(income_stmt, aliases, inc_col)

    detail = {f: _value_at(balance_sheet, a, bs_col) for f, a in DETAIL_BALANCE_SHEET_ALIASES.items()}
    detail.update({f: _value_at(income_stmt, a, inc_col) for f, a in DETAIL_INCOME_STMT_ALIASES.items()})
    detail["ebit_row"] = _label_used(income_stmt, INCOME_STMT_ALIASES["ebit"], inc_col)
    detail["sales_row"] = _label_used(income_stmt, INCOME_STMT_ALIASES["sales"], inc_col)
    out["detail"] = detail

    out["market_value_equity"], out["currency"], out["currency_mismatch"] = _market_cap_and_currency(t)

    if out.get("total_assets") is not None and out.get("total_liabilities") is not None:
        out["book_value_equity"] = out["total_assets"] - out["total_liabilities"]
    else:
        out["book_value_equity"] = None

    out["as_of"] = bs_col.strftime("%Y-%m-%d") if hasattr(bs_col, "strftime") else (str(bs_col)[:10] if bs_col is not None else None)

    if with_name:
        try:
            info = t.info or {}
        except Exception:
            info = {}
        out["name"] = info.get("shortName") or info.get("longName")

    return out


def fetch_recent_news_headlines(ticker: str, max_items: int = 10) -> list[str]:
    """Pull recent headlines for a ticker via yfinance's news feed, for
    feeding into sentiment.py. Coverage for small/micro-caps is often thin --
    supplement with a dedicated news API for anything beyond a quick check."""
    t = yf.Ticker(ticker)
    try:
        news = t.news or []
    except Exception:
        news = []
    return [item.get("title", "") for item in news[:max_items] if item.get("title")]


if __name__ == "__main__":
    import sys
    import json

    if len(sys.argv) != 2:
        print("Usage: python nse_client.py TICKER.NS   (or TICKER.BO for BSE)")
        sys.exit(1)

    ticker = sys.argv[1]
    fields = fetch_financials_for_ticker(ticker)
    print(json.dumps(fields, indent=2))
    print("\nRecent headlines:")
    for h in fetch_recent_news_headlines(ticker):
        print(f"  - {h}")
