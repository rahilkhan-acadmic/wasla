"""
Tests for a financial group's standalone (parent-only) Altman zone, from its
NSE results filing (src/nse_filings.py, the "filings" entries in
data/company_structure.json).

Why: GRASIM, M&M and other groups consolidate a lender whose loan book swamps
the consolidated ratios, so their consolidated Altman zone means nothing.
The parent company's own figures are the comparable ones. These tests guard:

  * the parser reads the full-year column, in rupees, from a real (trimmed)
    filing, and refuses a page that is the wrong company, the consolidated
    report, or the wrong year, rather than scoring it;
  * retained earnings exclude securities premium and EBIT = PBT + finance
    costs, as for every other Indian filer;
  * every curated filing link is an NSE archive page, and goes stale (this
    test fails) 15 months after its period end, so next year's update can't
    be forgotten silently;
  * the snapshot job never fails because of a filing, and /market/overview
    and /predict show the standalone zone for a group that has one, and
    "not comparable" for a group that doesn't.

Run from the project root: python tests/test_nse_filings.py
"""
import json
import os
import re
import sys
from datetime import date

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(_ROOT, "src"))
sys.path.insert(0, os.path.join(_ROOT, "tests"))

import nse_filings as nf  # noqa: E402

CR = 1e7
LAKH = 1e5
with open(os.path.join(_ROOT, "tests", "fixtures", "nse_filing_grasim_standalone.html")) as f:
    GRASIM_PAGE = f.read()
with open(os.path.join(_ROOT, "data", "company_structure.json")) as f:
    DOC = json.load(f)

# GRASIM, FY2026 consolidated, as in the 2026-12-17 snapshot (Yahoo).
GRASIM_FIN = {
    "total_assets": 5695545600000, "total_liabilities": 3996893100000,
    "current_assets": 1130662700000, "current_liabilities": 1195998000000,
    "retained_earnings": 143506000000, "ebit": 179072300000, "sales": 1739245300000,
    "market_value_equity": 2108666001705.2, "book_value_equity": 1698652500000,
}
GRASIM_DETAIL = {"stockholders_equity": 103470 * CR, "share_capital": 136 * CR, "share_premium": 35470 * CR}
GRASIM_FILINGS = next(g["filings"] for g in DOC["financial_groups"] if g["symbol"] == "GRASIM")
STALE_AFTER_DAYS = 456  # ~15 months


def test_parses_full_year_in_rupees():
    r = nf.parse_filing(GRASIM_PAGE)
    assert (r["symbol"], r["nature"], r["period_start"], r["period_end"]) == \
        ("GRASIM", "standalone", "2025-04-01", "2026-03-31"), r
    f = r["figures"]
    assert f["sales"] == 41_03_948 * LAKH          # the year, not the quarter (11,77,425)
    assert f["pretax_income"] == 44_445 * LAKH     # the quarter was a loss: (23,951)
    assert f["finance_costs"] == 89_470 * LAKH     # not the cash-flow "Adjustments for finance costs"
    assert f["total_assets"] == 81_03_210 * LAKH and f["total_liabilities"] == 25_75_492 * LAKH
    assert f["current_assets"] == 15_81_513 * LAKH and f["current_liabilities"] == 12_50_881 * LAKH
    assert f["other_equity"] == 55_14_107 * LAKH and f["total_equity"] == 55_27_718 * LAKH
    print("PASS: full-year column, in rupees; quarter loss and cash-flow repeats skipped")


def test_refuses_a_page_it_cannot_trust():
    for bad, why in [
        (GRASIM_PAGE.replace("Lakhs", "Furlongs"), "rounding"),
        (re.sub(r"<tr[^>]*>(?:(?!</tr>).)*Total current liabilities.*?</tr>", "", GRASIM_PAGE, flags=re.S), "lacks"),
        (GRASIM_PAGE.replace("NSE Symbol", "Symbol of something"), "symbol"),
    ]:
        try:
            nf.parse_filing(bad)
        except nf.FilingError as e:
            assert why in str(e), (why, e)
        else:
            raise AssertionError(f"parsed a page with bad {why}")

    rec = {"symbol": "GRASIM", "financials": GRASIM_FIN, "detail": GRASIM_DETAIL}
    cases = [
        ({"symbol": "M&M"}, GRASIM_FILINGS, GRASIM_PAGE, "not M&M"),
        (rec, {**GRASIM_FILINGS, "period_end": "2027-03-31"}, GRASIM_PAGE, "curated as 2027-03-31"),
        (rec, GRASIM_FILINGS, GRASIM_PAGE.replace(">Standalone<", ">Consolidated<"), "not standalone"),
    ]
    for record, filings, page, why in cases:
        out = nf.standalone_for({**rec, **record}, filings, lambda url, p=page: p)
        assert "financials" not in out and why in out["error"], (why, out)

    def down(url):
        raise ConnectionError("nsearchives unreachable")
    out = nf.standalone_for(rec, GRASIM_FILINGS, down)
    assert "unreachable" in out["error"] and out["source_url"] == GRASIM_FILINGS["standalone"]
    print("PASS: wrong company, year, report type, rounding or missing rows -> an error, never a score")


def test_altman_inputs_match_indian_filer_rule():
    fin = nf.altman_financials(nf.parse_filing(GRASIM_PAGE)["figures"], GRASIM_FIN["market_value_equity"],
                               GRASIM_DETAIL["share_premium"])
    assert fin["retained_earnings"] == 55_14_107 * LAKH - 35470 * CR
    assert fin["ebit"] == (44_445 + 89_470) * LAKH
    assert fin["market_value_equity"] == GRASIM_FIN["market_value_equity"]
    assert fin["book_value_equity"] == 55_27_718 * LAKH
    print("PASS: RE = other equity - premium; EBIT = PBT + finance costs; market cap is the parent's")


def test_curated_filings_are_nse_pages_and_current():
    url = re.compile(r"^https://nsearchives\.nseindia\.com/corporate/ixbrl/INTEGRATED_FILING_INDAS_\d+_\d{14}_iXBRL_WEB\.html$")
    seen = 0
    for g in DOC["financial_groups"]:
        f = g.get("filings")
        if g["universe"] != "nse":
            assert f is None, g["symbol"]  # NSE filings only
            continue
        assert f, f"{g['symbol']}: no filings entry"
        seen += 1
        end = date.fromisoformat(f["period_end"])
        age = (date.today() - end).days
        assert age <= STALE_AFTER_DAYS, (
            f"{g['symbol']}: curated filings end {end}, {age} days ago. Find this year's results "
            "filings (standalone and consolidated) on NSE and update data/company_structure.json.")
        assert url.match(f["consolidated"]), g["symbol"]
        assert f["standalone"] is None or url.match(f["standalone"]), g["symbol"]
        assert f["standalone"] != f["consolidated"], g["symbol"]
    assert seen == 6
    print(f"PASS: {seen} NSE groups, every filing an NSE archive page, none older than 15 months")


def test_attach_never_fails_the_snapshot():
    import market_data
    recs = [market_data.normalise_record({**GRASIM_FIN, "detail": GRASIM_DETAIL},
                                         {"symbol": "GRASIM", "yahoo_ticker": "GRASIM.NS", "name": "Grasim"}),
            market_data.normalise_record(dict(GRASIM_FIN), {"symbol": "LT", "yahoo_ticker": "LT.NS", "name": "L&T"}),
            market_data.normalise_record(dict(GRASIM_FIN), {"symbol": "TCS", "yahoo_ticker": "TCS.NS", "name": "TCS"})]
    fetched = []
    assert nf.attach_standalone(recs, "nse", lambda u: fetched.append(u) or GRASIM_PAGE) == 1
    assert fetched == [GRASIM_FILINGS["standalone"]]  # LT has no standalone filing; TCS isn't a group
    assert "financials" in recs[0]["standalone"] and "standalone" not in recs[1] and "standalone" not in recs[2]

    def boom(url):
        raise TimeoutError("slow")
    snap = market_data.build_snapshot([{"symbol": "GRASIM", "name": "Grasim"}], "test",
                                      fetcher=lambda t: {**GRASIM_FIN, "detail": GRASIM_DETAIL}, workers=1,
                                      filing_fetcher=boom)
    assert snap["complete_count"] == 1 and "slow" in snap["companies"][0]["standalone"]["error"]
    print("PASS: only curated groups with a standalone filing are fetched; a failed fetch is recorded, not raised")


def _snapshot():
    import market_data
    from test_market_overview import SAMPLES
    grasim = market_data.normalise_record({**GRASIM_FIN, "detail": GRASIM_DETAIL}, {
        "symbol": "GRASIM", "yahoo_ticker": "GRASIM.NS", "name": "Grasim Industries",
        "industry": "Construction Materials", "as_of": "2026-03-31", "currency": "INR"})
    nf.attach_standalone([grasim], "nse", lambda u: GRASIM_PAGE)
    lt = market_data.normalise_record(dict(SAMPLES[0]["financials"]), {
        "symbol": "LT", "yahoo_ticker": "LT.NS", "name": "Larsen & Toubro", "industry": "Construction",
        "as_of": "2026-03-31", "currency": "INR"})
    companies = [grasim, lt]
    for s in SAMPLES[1:10]:
        companies.append(market_data.normalise_record(dict(s["financials"]), {
            "symbol": s["ticker"], "yahoo_ticker": s["ticker"] + ".NS", "name": s["ticker"],
            "industry": "Test", "as_of": "2026-03-31", "currency": "INR"}))
    return {"index": "Nifty LargeMidcap 250", "universe": "nse", "generated_at": "2026-12-17T18:00:00Z",
            "companies": companies, "count": len(companies)}


def test_overview_and_predict_use_standalone_zone():
    from test_market_overview import _auth_header, _client
    client, _ = _client(_snapshot())
    h = _auth_header()
    try:
        body = client.get("/market/overview", headers=h).json()
        by = {c["symbol"]: c for c in body["companies"]}
        g = by["GRASIM"]
        sa = g["structure"]["standalone"]
        assert g["structure"]["basis"] == "standalone" and g["effective_zone"] == sa["z_score_zone"], g
        assert sa["z_score_zone"] == "safe" and g["z_score_zone"] == "distress", (sa, g["z_score_zone"])
        assert sa["source_url"] == GRASIM_FILINGS["standalone"] and sa["period_end"] == "2026-03-31"
        assert "guarantees" in g["structure"]["reason"]
        assert by["LT"]["effective_zone"] == "not_comparable" and by["LT"]["structure"]["basis"] is None
        assert body["zones"]["not_comparable"] == 1

        r = client.post("/predict", headers=h, json={"ticker": "GRASIM", "financials": GRASIM_FIN,
                                                     "universe": "nse"}).json()
        assert r["structure"]["basis"] == "standalone" and r["effective_zone"] == "safe", r
        assert r["structure"]["standalone"]["z_score"] == sa["z_score"]
        assert r["probability_distressed"] == g["probability_distressed"]  # the model never sees the filing
    finally:
        path = os.environ.pop("MARKET_SNAPSHOT_PATH", None)
        if path and os.path.exists(path):
            os.unlink(path)
    print(f"PASS: GRASIM shows its standalone zone (Z {sa['z_score']}, {sa['z_score_zone']}); "
          "LT, with no standalone filing, stays not comparable")


if __name__ == "__main__":
    test_parses_full_year_in_rupees()
    test_refuses_a_page_it_cannot_trust()
    test_altman_inputs_match_indian_filer_rule()
    test_curated_filings_are_nse_pages_and_current()
    test_attach_never_fails_the_snapshot()
    test_overview_and_predict_use_standalone_zone()
    print("\nAll NSE filing tests passed.")
