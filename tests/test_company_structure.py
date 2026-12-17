"""
Tests for the structure-adjusted Altman zone (src/company_structure.py,
data/company_structure.json, and its use in /predict and /market/overview).

Why: Altman's Z read Grasim -- which consolidates the lender Aditya Birla
Capital -- as "distress", along with most utilities and real-estate
companies. The dashboard must never count such a company as distressed
without saying why. These tests guard that:

  * every curated "group with a lending arm" cites an https source;
  * a curated group's zone is "not_comparable", a utility's or real-estate
    company's comes from Z'', everyone else keeps the classic Z zone;
  * a curated symbol only matches in its own market (NSE "F" is not Ford);
  * /market/overview counts structure-adjusted zones that add up, and
    /predict looks up the industry itself when the dashboard doesn't send it.

Run from the project root: python tests/test_company_structure.py
"""
import json
import os
import sys

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(_ROOT, "src"))
sys.path.insert(0, os.path.join(_ROOT, "tests"))

import company_structure as cs  # noqa: E402

with open(os.path.join(_ROOT, "data", "company_structure.json")) as f:
    DOC = json.load(f)


def test_curated_data_is_sourced_and_valid():
    assert DOC["as_of"] and DOC["method"].strip()
    assert set(DOC["industry_rules"]) == {"nse", "us"}
    for rules in DOC["industry_rules"].values():
        assert set(rules.values()) <= {"utility", "real_estate"}, rules
    seen = set()
    for g in DOC["financial_groups"]:
        key = (g["universe"], g["symbol"])
        assert key not in seen, f"duplicate {key}"
        seen.add(key)
        assert g["universe"] in {"nse", "us"}, key
        assert g["symbol"] == g["symbol"].upper().strip(), key
        assert g["lender"].strip() and g["stake_note"].strip(), key
        assert g["sources"], f"{key}: no source"
        for s in g["sources"]:
            assert s["label"].strip() and s["url"].startswith("https://"), (key, s)
    print(f"PASS: {len(seen)} curated groups, all sourced; industry rules valid")


def test_classify_and_effective_zone():
    g = cs.classify("GRASIM", "nse", "Construction Materials")
    assert g["kind"] == "financial_group" and g["basis"] is None
    assert "Aditya Birla Capital" in g["reason"] and g["sources"]
    assert cs.effective_zone(g, "distress", "distress") == "not_comparable"

    # Suffix implies NSE; a bare unique symbol with no market still matches.
    assert cs.classify("grasim.ns", None, None)["kind"] == "financial_group"
    assert cs.classify("GRASIM", None, None)["kind"] == "financial_group"
    # Market matters: Ford is "F" in the US only.
    assert cs.classify("F", "us", "Consumer Discretionary")["kind"] == "financial_group"
    assert cs.classify("F", "nse", "Test")["kind"] == "standard"

    u = cs.classify("NTPC", "nse", "Power")
    assert u["kind"] == "utility" and u["basis"] == "zpp"
    assert cs.effective_zone(u, "distress", "grey") == "grey"
    assert cs.classify("DLR", "us", "Real Estate")["kind"] == "real_estate"
    assert cs.classify("X", None, "Realty")["kind"] == "real_estate"  # market unknown
    # Industry labels are per index: NSE has no "Utilities" label.
    assert cs.classify("X", "nse", "Utilities")["kind"] == "standard"

    s = cs.classify("TCS", "nse", "Information Technology")
    assert s == {"kind": "standard", "label": "Standard", "reason": "", "basis": "z", "sources": []}
    assert cs.effective_zone(s, "safe", "distress") == "safe"
    print("PASS: groups -> not_comparable, utilities/real estate -> Z'', others -> Z; markets kept apart")


def _snapshot_with_structures():
    import market_data
    from test_market_overview import SAMPLES
    rows = [("GRASIM", "Construction Materials"), ("NTPC", "Power"), ("DLF", "Realty")]
    rows += [(s["ticker"], "Test") for s in SAMPLES[3:20]]
    companies = []
    for i, (sym, industry) in enumerate(rows):
        companies.append(market_data.normalise_record(dict(SAMPLES[i]["financials"]), {
            "symbol": sym, "yahoo_ticker": sym + ".NS", "name": f"{sym} Ltd",
            "industry": industry, "as_of": "2025-03-31", "currency": "INR"}))
    return {"index": "Nifty LargeMidcap 250", "universe": "nse", "generated_at": "2026-12-17T07:00:00Z",
            "companies": companies, "count": len(companies)}


def test_overview_and_predict_use_adjusted_zone():
    from test_market_overview import SAMPLES, _auth_header, _client
    client, _ = _client(_snapshot_with_structures())
    h = _auth_header()
    try:
        body = client.get("/market/overview", headers=h).json()
        assert sum(body["zones"].values()) == body["scored"] == 20, body["zones"]
        by = {c["symbol"]: c for c in body["companies"]}
        assert by["GRASIM"]["effective_zone"] == "not_comparable"
        assert by["GRASIM"]["structure"]["kind"] == "financial_group"
        assert by["GRASIM"]["structure"]["sources"][0]["url"].startswith("https://")
        assert by["NTPC"]["effective_zone"] == by["NTPC"]["z_double_prime_zone"]
        assert by["DLF"]["structure"]["kind"] == "real_estate"
        for c in body["companies"]:
            if c["structure"]["kind"] == "standard":
                assert c["effective_zone"] == c["z_score_zone"], c
        assert body["zones"]["not_comparable"] == 1
        assert body["structures"] == {"financial_group": 1, "utility": 1, "real_estate": 1, "standard": 17}

        fin = SAMPLES[1]["financials"]
        # No universe/industry sent: the industry comes from the snapshot.
        r = client.post("/predict", headers=h, json={"ticker": "NTPC", "financials": fin}).json()
        assert r["structure"]["kind"] == "utility" and r["effective_zone"] == r["z_double_prime_zone"], r
        r = client.post("/predict", headers=h, json={"ticker": "GRASIM.NS", "financials": fin}).json()
        assert r["effective_zone"] == "not_comparable", r
        # A company outside the index: the dashboard sends what it knows.
        r = client.post("/predict", headers=h, json={"ticker": "TORNTPOWER", "financials": fin,
                                                     "universe": "nse", "industry": "Power"}).json()
        assert r["structure"]["kind"] == "utility", r
        r = client.post("/predict", headers=h, json={"ticker": "UNKNOWN", "financials": fin}).json()
        assert r["structure"]["kind"] == "standard" and r["effective_zone"] == r["z_score_zone"], r
    finally:
        path = os.environ.pop("MARKET_SNAPSHOT_PATH", None)
        if path and os.path.exists(path):
            os.unlink(path)
    print(f"PASS: overview zones {body['zones']}; /predict finds the structure with or without context")


if __name__ == "__main__":
    test_curated_data_is_sourced_and_valid()
    test_classify_and_effective_zone()
    test_overview_and_predict_use_adjusted_zone()
    print("\nAll company structure tests passed.")
