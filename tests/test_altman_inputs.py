"""
Tests for the reserves correction to the Altman zone (src/altman_inputs.py).

Why: Yahoo's "retained earnings" for an Indian filer is only the Ind AS
"Retained earnings" sub-line, not total reserves. NSE's FY2026 filings put
NTPC's reserves 9x above it, so NTPC showed Z'' "distress" when its real
figures give "grey". The Altman zone now uses owners' equity - share
capital - securities premium for Indian filers. These tests guard that:

  * the correction applies only to .NS/.BO tickers, and only when owners'
    equity and share capital are both known;
  * it changes the Altman values and zones, never the model probability
    (the model was trained on Yahoo's figure: train/serve skew otherwise);
  * /market/overview, /companies/{symbol} and /predict all agree, and
    /predict without altman_retained_earnings behaves exactly as before.

Run from the project root: python tests/test_altman_inputs.py
"""
import os
import sys

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(_ROOT, "src"))
sys.path.insert(0, os.path.join(_ROOT, "tests"))

import altman_inputs as ai  # noqa: E402

CR = 1e7  # rupees per crore

# NTPC, FY2026 consolidated, as in the 2026-12-17 snapshot (Yahoo).
NTPC_FIN = {
    "total_assets": 5586435600000, "total_liabilities": 3474905000000,
    "current_assets": 945053500000, "current_liabilities": 1171225400000,
    "retained_earnings": 215839500000, "ebit": 395043500000, "sales": 1840152700000,
    "market_value_equity": 3091297045151.69, "book_value_equity": 2111530600000,
}
NTPC_DETAIL = {"stockholders_equity": 203176 * CR, "share_capital": 9697 * CR, "share_premium": 10938 * CR,
               "minority_interest": 7977 * CR, "ebit_row": "EBIT", "sales_row": "Total Revenue"}
NTPC_RESERVES = (203176 - 9697 - 10938) * CR


def test_reserves_only_for_indian_filers_with_equity_rows():
    assert ai.reserves_from_detail(NTPC_DETAIL, "NTPC.NS") == NTPC_RESERVES
    assert ai.reserves_from_detail(NTPC_DETAIL, "ntpc.bo") == NTPC_RESERVES
    assert ai.reserves_from_detail(NTPC_DETAIL, "NTPC") is None  # a US ticker: Yahoo's RE is fine there
    assert ai.reserves_from_detail(None, "NTPC.NS") is None
    assert ai.reserves_from_detail({**NTPC_DETAIL, "share_capital": None}, "NTPC.NS") is None
    assert ai.reserves_from_detail({**NTPC_DETAIL, "stockholders_equity": None}, "NTPC.NS") is None
    no_premium = {k: v for k, v in NTPC_DETAIL.items() if k != "share_premium"}
    assert ai.reserves_from_detail(no_premium, "NTPC.NS") == (203176 - 9697) * CR
    print("PASS: reserves = equity - capital - premium, Indian tickers only, never guessed")


def test_apply_changes_altman_not_probability():
    import scoring
    from test_market_overview import _client  # noqa: F401  (loads a model the same way the API does)
    import app as app_module
    model = app_module.get_model()
    base = scoring.score_one(model, NTPC_FIN)
    out = ai.apply(base, NTPC_FIN, NTPC_RESERVES)
    assert out["probability_distressed"] == base["probability_distressed"]
    assert base["z_double_prime_zone"] == "distress" and out["z_double_prime_zone"] == "grey", (base, out)
    assert out["z_double_prime"] > base["z_double_prime"] and out["z_score"] > base["z_score"]
    info = out["altman_inputs"]
    assert info["retained_earnings_reported"] == NTPC_FIN["retained_earnings"]
    assert info["retained_earnings_used"] == NTPC_RESERVES
    assert info["z_double_prime_reported"] == base["z_double_prime"] and info["material"] is True
    assert ai.apply(base, NTPC_FIN, None) == {**base, "altman_inputs": None}
    assert ai.apply(base, NTPC_FIN, NTPC_FIN["retained_earnings"])["altman_inputs"] is None
    small = ai.apply(base, NTPC_FIN, NTPC_FIN["retained_earnings"] * 1.1)["altman_inputs"]
    assert small["material"] is False
    print(f"PASS: NTPC Z'' {base['z_double_prime']} -> {out['z_double_prime']} "
          f"({base['z_double_prime_zone']} -> {out['z_double_prime_zone']}); probability unchanged")


def _snapshot():
    import market_data
    from test_market_overview import SAMPLES
    companies = [market_data.normalise_record({**NTPC_FIN, "detail": NTPC_DETAIL}, {
        "symbol": "NTPC", "yahoo_ticker": "NTPC.NS", "name": "NTPC Ltd", "industry": "Power",
        "as_of": "2026-03-31", "currency": "INR"})]
    for s in SAMPLES[:10]:
        companies.append(market_data.normalise_record(dict(s["financials"]), {
            "symbol": s["ticker"], "yahoo_ticker": s["ticker"] + ".NS", "name": s["ticker"],
            "industry": "Test", "as_of": "2026-03-31", "currency": "INR"}))
    return {"index": "Nifty LargeMidcap 250", "universe": "nse", "generated_at": "2026-12-17T16:00:00Z",
            "companies": companies, "count": len(companies)}


def test_endpoints_agree():
    from test_market_overview import _auth_header, _client
    client, _ = _client(_snapshot())
    h = _auth_header()
    try:
        body = client.get("/market/overview", headers=h).json()
        by = {c["symbol"]: c for c in body["companies"]}
        ntpc = by["NTPC"]
        assert ntpc["reserves_adjusted"] is True and ntpc["effective_zone"] == "grey", ntpc
        assert not any(c["reserves_adjusted"] for s, c in by.items() if s != "NTPC")

        company = client.get("/companies/NTPC", headers=h).json()
        assert company["altman_retained_earnings"] == NTPC_RESERVES, company
        assert company["financials"]["retained_earnings"] == NTPC_FIN["retained_earnings"]

        plain = client.post("/predict", headers=h, json={"ticker": "NTPC", "financials": NTPC_FIN}).json()
        assert plain["altman_inputs"] is None and plain["effective_zone"] == "distress", plain
        fixed = client.post("/predict", headers=h, json={
            "ticker": "NTPC", "financials": NTPC_FIN,
            "altman_retained_earnings": company["altman_retained_earnings"]}).json()
        assert fixed["effective_zone"] == "grey" and fixed["altman_inputs"]["material"] is True, fixed
        assert fixed["probability_distressed"] == plain["probability_distressed"] == ntpc["probability_distressed"]
        assert fixed["z_double_prime"] == ntpc["z_double_prime"]
    finally:
        path = os.environ.pop("MARKET_SNAPSHOT_PATH", None)
        if path and os.path.exists(path):
            os.unlink(path)
    print("PASS: overview, /companies and /predict agree; the model's probability never moves")


if __name__ == "__main__":
    test_reserves_only_for_indian_filers_with_equity_rows()
    test_apply_changes_altman_not_probability()
    test_endpoints_agree()
    print("\nAll Altman input tests passed.")
