"""
Display-only corrections to the inputs of the Altman zone (Grasim strategy
Phase 2, doc/score-data-quality.md).

Retained earnings for Indian filers. Yahoo's "Retained Earnings" for an Ind AS
balance sheet is only the "Retained earnings" sub-line of Other equity. Profits
moved to a general reserve, typical of government-owned companies, are left
out. Checked against NSE filings for FY2026: Yahoo's figure was 7x too small for
GRASIM and 9x for NTPC, while total assets, liabilities and book equity matched
exactly. Across the Nifty LargeMidcap 250 (2026-12-17 snapshot), 37 of 201
companies were understated by more than 1.5x (POWERGRID 21x, ONGC 8.7x).

Altman's B term is meant to be earned (not contributed) equity, so for these
companies the Altman zone uses:

    reserves = owners' equity - share capital - securities premium

all three read from the same Yahoo balance sheet (the snapshot's `detail`
block, see nse_client.DETAIL_BALANCE_SHEET_ALIASES).

This affects ONLY the Altman Z / Z'' values and zones shown on the
dashboard. The model's probability is still computed from Yahoo's own
retained earnings, because India training rows use that same field. Feeding
the model a corrected figure would give it inputs unlike anything it was
trained on (train/serve skew). Changing the model input means re-fetching the
India training rows the same way and retraining, which is a separate,
deliberate step.
"""

from typing import Optional

from features import build_feature_row, financials_from_dict
from altman_zscore import classify_zone

INDIAN_SUFFIXES = (".NS", ".BO")

# The dashboard flags the correction only when it moves retained earnings by
# more than this share of Yahoo's figure (most companies differ by ~10%,
# which isn't worth a note).
MATERIAL_SHARE = 0.25


def is_indian(yahoo_ticker: Optional[str]) -> bool:
    return bool(yahoo_ticker) and yahoo_ticker.upper().endswith(INDIAN_SUFFIXES)


def reserves_from_detail(detail: Optional[dict], yahoo_ticker: Optional[str]) -> Optional[float]:
    """Retained earnings for the Altman zone, or None to keep Yahoo's figure:
    for an Indian filer whose owners' equity and share capital are both known."""
    if not detail or not is_indian(yahoo_ticker):
        return None
    equity, capital = detail.get("stockholders_equity"), detail.get("share_capital")
    if not isinstance(equity, (int, float)) or not isinstance(capital, (int, float)):
        return None
    premium = detail.get("share_premium")
    premium = premium if isinstance(premium, (int, float)) else 0.0
    return float(equity - capital - premium)


def apply(scores: dict, fin_dict: dict, retained_earnings: Optional[float]) -> dict:
    """`scores` from scoring.score_one/score_many, with the Altman values and
    zones recomputed using `retained_earnings`, and an `altman_inputs` entry
    saying what was changed. The probability is left untouched. A None
    `retained_earnings`, or one equal to the submitted figure, is a no-op."""
    reported = fin_dict.get("retained_earnings")
    if retained_earnings is None or reported is None or retained_earnings == reported:
        return {**scores, "altman_inputs": None}
    feats = build_feature_row(financials_from_dict({**fin_dict, "retained_earnings": retained_earnings}), [])
    z, zpp = feats["z_score"], feats["z_double_prime"]
    return {
        **scores,
        "z_score": round(z, 3),
        "z_score_zone": classify_zone(z, "z"),
        "z_double_prime": round(zpp, 3),
        "z_double_prime_zone": classify_zone(zpp, "zpp"),
        "altman_inputs": {
            "retained_earnings_used": retained_earnings,
            "retained_earnings_reported": reported,
            "z_score_reported": scores["z_score"],
            "z_double_prime_reported": scores["z_double_prime"],
            "material": abs(retained_earnings - reported) > MATERIAL_SHARE * max(abs(reported), 1.0),
        },
    }
