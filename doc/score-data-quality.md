# Company Score data quality: the "score 0" RCA and the conglomerate problem

Written 2026-12-17. Two separate questions: why every company scored 0 from
the Dec 13 snapshot on, and why healthy groups like Grasim land in Altman's
distress zone.

---

## 1. RCA: Altman zone and model risk both 0 for every company

**Symptom.** Market status and Market Overview show 0 companies in every
Altman zone and every model risk band. Company Score fills the form for an
index company but leaves "Sales" empty.

**Evidence (S3, `distress-model-<account>/market-data/`):**

| Snapshot | Companies | Complete | Missing `sales` |
|---|---|---|---|
| NSE, 2026-12-06 | 250 | 203 | (a few) |
| NSE, 2026-12-13 (weekly) | 250 | **0** | **250** |
| NSE, 2026-12-17 (manual refresh) | 250 | **0** | **250** |
| S&P 500, 2026-12-13 (weekly) | 503 | **0** | **503** |

An incomplete company is never scored, so with `complete = 0` both views
count nothing. That is the 0.

**Root cause.** Every company's financials come from Yahoo Finance via
yfinance (`src/nse_client.py`, for both NSE and S&P 500). `sales` was read
from one income-statement row, `Total Revenue`. Around 2026-12-08 Yahoo
stopped returning that row (reported upstream as
[yfinance issue #3095](https://github.com/ranaroussi/yfinance/issues/3095)),
while `Operating Revenue` is still published. Nothing in our code changed.
The yfinance 1.8.0 bump (Dependabot) does not mention a fix.

**Fix (this PR).** `sales` now falls back to `Operating Revenue` when
`Total Revenue` is missing (`INCOME_STMT_ALIASES` in `src/nse_client.py`).
For most companies the two are the same figure; for a few, Operating Revenue
excludes other operating income, so their Z-score moves slightly. Test:
`tests/test_market_data.py` builds a Yahoo frame with only
`Operating Revenue`; it fails without the fix and passes with it.

**Not verifiable from this sandbox.** Yahoo is not an allowed host here, so
the fix is tested against a fake Yahoo frame built to match the issue
report. The real check comes after deploy: run "Refresh now" for both
universes and confirm `complete_count` is back near 200 (NSE) and 450+ (US).

**Second casualty: weekly retraining.** The India training rows use the same
`fetch_financials_for_ticker`, and incomplete rows are dropped. The
2026-12-15 training dataset (`datasets/real_companies.json`) has **32 records,
all US, no India rows at all**. The candidate model file shrank from 125 KB
(Dec 1) to 111 KB on Dec 8, consistent with India dropping out that week.
Production is unaffected: no model has been promoted since v1796148851
(Dec 1), so the live model still includes India. The fix restores the India
rows from the next retrain.

**What would have caught this sooner.** A snapshot whose `complete_count`
falls by more than half from the previous week should fail loudly (a
`refresh-status` error plus an alarm) instead of publishing an all-empty
`latest.json` over a good one. Recommended as a follow-up PR.

### A separate, older finding: stale US sales in training data

Not caused by Yahoo. While checking the training dataset: **6 of 32 US
records pair a balance sheet with sales from 2 to 10 years earlier**. For
example, CIK 356590 has assets for FY2023 and sales for FY2015. This is
likely the EDGAR revenue tag changing (`Revenues` →
`RevenueFromContractWithCustomer…`), with the code taking the last value of
the old tag. It is a point-in-time consistency bug in
`data/sources/us_edgar_labels.py`. It touches the training labels, so per
CLAUDE.md it is flagged here and not fixed in this PR.

---

## 2. Why Grasim shows "distress", and a strategy for groups like it

### What the numbers say (2026-12-06 snapshot, consolidated, Yahoo)

| Ratio | Grasim | Altman term |
|---|---|---|
| Working capital / TA | −0.011 | × 1.2 |
| Retained earnings / TA | 0.025 | × 1.4 |
| EBIT / TA | 0.031 | × 3.3 |
| Market cap / TL | 0.514 | × 0.6 |
| Sales / TA | 0.305 | × 1.0 |
| **Z** | **0.74** (distress < 1.81) | |

Grasim's cement subsidiary UltraTech scores 4.46 on its own. The group looks
distressed for three reasons, none of which is distress:

1. **A lender inside the balance sheet.** Grasim consolidates Aditya Birla
   Capital, an NBFC. A lender's loan book is assets and its borrowings are
   liabilities, with thin margins and near-zero "sales" relative to assets.
   Folded into a manufacturer, it inflates TA and TL, and every ratio above
   shrinks. Altman's model was fitted on manufacturers and is explicitly not
   meant for lenders. That is why the app already excludes Financial
   Services companies, but it cannot exclude the lender *inside* a group.
2. **Retained earnings look too small.** Under Ind AS, accumulated profits
   are split across "Other equity" (general reserve, retained earnings,
   other reserves). Yahoo's "Retained Earnings" appears to carry only one
   line. Grasim's 2.5% of assets and NTPC's 3.9% are implausibly low for
   decades-old profitable companies. This hits many Indian companies, not
   just conglomerates. *To verify against one annual report before acting.*
3. **Minority interest.** Consolidation counts 100% of subsidiaries' assets
   and debt, while Grasim's market cap reflects only its share of them.

### Grasim is one case of a wider pattern

On the Dec 6 snapshot, Altman's original Z puts **28 of 201** companies in the
distress zone. Only one looks like genuine distress (Vodafone Idea,
Z −0.23). The rest fall into structural groups:

| Group | Examples | Why Altman misfires |
|---|---|---|
| Groups with a lending arm | GRASIM, GODREJIND, ASHOKLEY | The lender's book is consolidated (above) |
| Lenders themselves | IRFC, BAJAJHFL, TATACAP, PIRAMALFIN, HDBFS, IREDA | Not applicable; the app already shows them as such |
| Regulated utilities and power | NTPC, NTPCGREEN, NHPC, POWERGRID, TATAPOWER, ADANIGREEN, JSWENERGY, NLCINDIA | Huge fixed assets, low sales/TA by design |
| Real estate and REITs | EMBASSY, GODREJPROP, PRESTIGE | Inventory and rental assets, low turnover |
| Oil PSUs, airports | ONGC, OIL, GMRAIRPORT | Asset-heavy; GMR is in a capex cycle |

The non-manufacturer Z'' (which the API already computes) moves 10 of these
22 non-lenders to grey, **but not Grasim** (Z'' 0.66). Switching formulas
alone does not solve it.

### Strategy, in order of cost and value

**Phase 1: stop showing a false verdict (small, ship first).** *Built
2026-12-17: `src/company_structure.py`, `data/company_structure.json`,
`tests/test_company_structure.py`.* Status of each item:
- The curated list has 10 sourced groups: GRASIM, GODREJIND, ASHOKLEY,
  M&M, LT and TVSMOTOR on NSE, plus F, GM, CAT and DE in the S&P 500.
  Bajaj Finserv isn't on it: it is a Financial Services company, which the
  app already excludes.
- The API's `/predict` and `/market/overview` now return each company's
  `structure` and `effective_zone`.
- The donut counts the adjusted zone and has a neutral "Not comparable"
  slice.
- The result card explains the structure and links the source.
- The overview table shows Z″ for utilities and real estate.
- On 27 real NSE companies, 6 groups moved to "not comparable", and 3 of
  the 7 utilities and real-estate companies moved from distress to grey.
  NTPC, POWERGRID and EMBASSY stay in distress even on Z″: their low
  retained earnings point to Phase 2's mapping problem.

The original Phase 1 plan:
- Add a `structure` tag per company: `financial_group` (consolidates a
  lender), `utility`, `real_estate` or `standard`. Start from the NSE
  industry plus a short curated list of groups with a listed lending
  subsidiary (Grasim, Godrej Industries, Ashok Leyland, M&M, L&T, Bajaj
  Finserv…), each with a sourced reason. The tests check every entry has one.
- For tagged companies, the UI says "Altman Z is not designed for this
  structure" and shows the zone greyed out, never red, with the reason. The
  Market Overview donut gets a "structure not comparable" slice instead of
  silently counting them as distressed.
- Use Z'' as the headline for utilities and real estate (it drops the
  sales/TA term that penalises them).

**Phase 2: fix the inputs (medium).**
- **Retained earnings.** Verify the Yahoo mapping against two or three annual
  reports. If confirmed, use total "Other equity" (book equity minus share
  capital) as the RE proxy for Indian filers, which is closer to Altman's
  intent.
- **Standalone financials for groups.** NSE publishes each listed company's
  results as XBRL, with standalone and consolidated filed separately.
  `nsearchives.nseindia.com` is already an allowed host; the exact file
  paths need confirming. For a `financial_group`, score the standalone
  parent and show consolidated next to it. Caveat: standalone hides
  guarantees given to subsidiaries, so show contingent liabilities with it.

**Phase 3: a second opinion that ignores accounting structure (medium).**
Signals that a holding structure cannot distort, shown next to the score:
- **Interest coverage** (EBIT / finance cost) and **net debt / EBITDA**,
  ex-finance arm where segment data allows.
- **Listed holdings cover.** Market value of the parent's stakes in listed
  subsidiaries ÷ the parent's standalone net debt. Grasim's UltraTech stake
  alone should cover its standalone debt many times over (to verify with
  shareholding data). A cover far above 1 means the group can raise cash
  without distress.
- **Credit rating** (CRISIL / ICRA / CARE, public rationales). A
  "disagreement" flag when the screen says distress but the rating is AA or
  better. That combination should send a company to review, not to red.
- **Market stress**: 1-year drawdown and volatility versus the index, from
  the NSE bhavcopy data the project already uses.

**Phase 4: teach the model (larger, needs labels).**
- Add the finance-arm share of assets and the structure tag as features, so
  the classifier can learn that a leveraged group with a lender is not a
  leveraged manufacturer.
- Segment-adjusted figures: Ind AS 108 segment reporting gives the financial
  services segment's assets and liabilities, which can be subtracted from
  consolidated totals.

**How to know it worked.** Take the 28 Dec 6 distress-zone names as the
review set. Success means:
- Vodafone Idea stays flagged;
- no AA-or-better rated company shows red without a stated reason;
- Insolvency Watch's companies, scored on their pre-insolvency years, still
  come out distressed (this guards against over-correcting).
