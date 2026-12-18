"""
Which Altman zone is fair to show for a company, given how it is built.

Altman's original Z was fitted on manufacturers. For three structures it
reads healthy companies as distressed (see doc/score-data-quality.md: of
the 28 companies in the distress zone on the 2026-12-06 NSE snapshot, only
Vodafone Idea looked genuinely distressed):

  financial_group  consolidates a lending subsidiary (Grasim -> Aditya Birla
                   Capital). Its loan book and borrowings swamp the
                   consolidated ratios, so the zone shown is the parent
                   company's own (standalone) classic Z zone, from its NSE
                   results filing (nse_filings.py), basis "standalone".
                   Without a curated standalone filing the zone is
                   "not_comparable". Curated, sourced list only.
  utility          huge fixed assets, low sales/total assets by design;
  real_estate      inventory and rental assets, same effect.
                   Both use Z'' (the non-manufacturer score, which drops the
                   sales/total assets term). Assigned by index industry.

Everything else is "standard" and keeps the classic Z zone. The raw Z and
Z'' zones are always still returned alongside; this only decides which one
the dashboard leads with and counts.

Curated data: data/company_structure.json (validated by
tests/test_company_structure.py).
"""

import json
import os
from functools import lru_cache
from typing import Optional

_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "company_structure.json")

LABELS = {
    "standard": "Standard",
    "financial_group": "Group with a lending arm",
    "utility": "Utility / power",
    "real_estate": "Real estate",
}


@lru_cache(maxsize=1)
def _load() -> dict:
    with open(_DATA) as f:
        doc = json.load(f)
    groups = {(g["universe"], g["symbol"].upper()): g for g in doc["financial_groups"]}
    return {"rules": doc["industry_rules"], "groups": groups}


def normalise(symbol: str, universe: Optional[str]) -> tuple[str, Optional[str]]:
    """'GRASIM.NS' -> ('GRASIM', 'nse'); a bare ticker keeps the universe given."""
    s = (symbol or "").strip().upper()
    for suffix in (".NS", ".BO"):
        if s.endswith(suffix):
            return s[: -len(suffix)], "nse"
    return s, universe


def group_for(symbol: str, universe: Optional[str]) -> Optional[dict]:
    """The curated financial-group entry for a symbol, or None. A bare ticker
    with no market only matches an unambiguous curated symbol."""
    sym, uni = normalise(symbol, universe)
    groups = _load()["groups"]
    if uni:
        return groups.get((uni, sym))
    hits = [g for (u, s), g in groups.items() if s == sym]
    return hits[0] if len(hits) == 1 else None


def classify(symbol: str, universe: Optional[str], industry: Optional[str],
             standalone: Optional[dict] = None) -> dict:
    """{kind, label, reason, basis, sources[, standalone]}. basis is "z",
    "zpp", "standalone" or None (no comparable zone). `standalone` is the
    parent's own Altman scores (app._standalone_scores), used only for a
    curated financial group."""
    sym, uni = normalise(symbol, universe)
    data = _load()
    group = group_for(symbol, universe)
    if group:
        lead = f"Consolidates the lender {group['lender']}: {group['stake_note']}."
        if standalone:
            return {
                "kind": "financial_group",
                "label": LABELS["financial_group"],
                "reason": (f"{lead} Its loans and borrowings swamp the consolidated ratios, so the zone shown "
                           "is the parent company's own, from its standalone results. Standalone figures leave "
                           "out guarantees the parent has given its subsidiaries."),
                "basis": "standalone",
                "sources": group["sources"],
                "standalone": standalone,
            }
        return {
            "kind": "financial_group",
            "label": LABELS["financial_group"],
            "reason": (f"{lead} Its loans and borrowings swamp the industrial ratios, so no Altman zone is "
                       "comparable."),
            "basis": None,
            "sources": group["sources"],
        }
    kind = None
    if industry:
        if uni in data["rules"]:
            kind = data["rules"][uni].get(industry)
        else:  # market unknown: the industry labels don't overlap between indexes
            kind = next((r[industry] for r in data["rules"].values() if industry in r), None)
    if kind in ("utility", "real_estate"):
        what = "fixed assets" if kind == "utility" else "property and inventory"
        return {
            "kind": kind,
            "label": LABELS[kind],
            "reason": (f"Large {what} make sales/total assets low by design, which the classic Z penalises; "
                       "the zone shown is from Z″ (Altman's non-manufacturer score)."),
            "basis": "zpp",
            "sources": [],
        }
    return {"kind": "standard", "label": LABELS["standard"], "reason": "", "basis": "z", "sources": []}


def effective_zone(structure: dict, z_zone: str, zpp_zone: str) -> str:
    if structure["basis"] == "z":
        return z_zone
    if structure["basis"] == "zpp":
        return zpp_zone
    if structure["basis"] == "standalone":
        return structure["standalone"]["z_score_zone"]
    return "not_comparable"
