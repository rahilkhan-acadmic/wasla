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

**Phase 2 progress (2026-12-17): the mapping is verified against filings.**
NSE's own FY2026 results filings (`nsearchives.nseindia.com/corporate/ixbrl/`
pages, Rs lakh) compared with the snapshot's Yahoo values (Rs crore below):

| | GRASIM consol. | NTPC consol. |
|---|---|---|
| Equity share capital (filing) | 136 | 9,697 |
| Other equity, i.e. reserves (filing) | 1,03,334 | 1,93,479 |
| Non-controlling interest (filing) | 66,395 | 7,977 |
| Total equity (filing) / our BVE (Yahoo) | 1,69,865 / 1,69,865 | 2,11,153 / 2,11,153 |
| **Retained earnings used by the score (Yahoo)** | **14,351** | **21,584** |
| PBT + finance costs (filing) | 17,823 | 38,070 |
| EBIT used by the score (Yahoo) | 17,907 | 39,504 |

- **Retained earnings: confirmed wrong for Indian filers.** Yahoo's value is
  the Ind AS "Retained earnings" sub-line, not total reserves: 7× too small
  for Grasim, 9× for NTPC. Total assets, total liabilities and book equity
  match the filings exactly.
- **EBIT: fine.** Yahoo's EBIT is within 0.5% (Grasim) and 4% (NTPC) of
  PBT plus finance costs. Grasim's separate "finance cost of the NBFC/HFC
  business" (11,604 Cr) is an operating cost of the lender, so leaving it
  inside EBIT is right. No EBIT change needed.
- **Effect of the fix.** With Other equity as RE, NTPC's Z'' moves from
  0.97 (distress) to 1.98 (grey), and Z from 1.10 to 1.53 (still distress).
  Grasim's Z moves from 0.75 to 0.97, but it is a financial group, so it
  shows "not comparable" either way.
- **Proposed rule.** RE′ = equity attributable to owners − share capital,
  less securities premium where Yahoo reports it (premium is contributed
  capital, not earnings). Used only for the Altman zone shown on the
  dashboard, for NSE companies.
- **Train/serve skew: not changed yet, needs a decision.** The model's
  features include `retained_earnings_ratio`, Z and Z'', and India training
  rows use the same Yahoo field. Changing RE for live scoring only would
  feed the model inputs it never saw in training. So the model's input stays
  as it is; a model change means re-fetching India training rows the same
  way and retraining, which is a separate, flagged step.
- **Standalone filings are reachable.** The same iXBRL pages exist for the
  standalone parent (GRASIM standalone: total assets 81,032 Cr, liabilities
  25,755 Cr, equity 55,277 Cr, PBT 444 Cr, finance costs 895 Cr). Finding a
  company's filing ID still needs the NSE listing API, which is blocked
  from here (Akamai), so this is not automated yet.
- **Across the index (2026-12-17 refresh, 203 complete NSE companies, all
  with the detail rows).** RE′ ÷ Yahoo RE has a median of 1.13: for most
  companies Yahoo's figure is close enough. 37 of 201 are understated by
  more than 1.5×, mostly government-owned companies that move profits to a
  general reserve: POWERGRID 21×, ONGC 8.7×, NTPC 8.5×, BPCL 4×, OIL 2.5×.
- **The EBIT cross-check is circular.** Yahoo's EBIT equals pretax income
  plus interest expense for all 203 companies, so that comparison proves
  nothing. The filing check above (within 0.5–4%) is the real one.
- **Built (this PR): the Altman zone uses RE′ for Indian filers.**
  `src/altman_inputs.py` computes RE′ from the snapshot's `detail` block
  (`.NS`/`.BO` tickers only, and only when owners' equity and share capital
  are both known). It recomputes Z, Z″ and their zones; the model's
  probability is untouched. `/companies` and `/lookup` return
  `altman_retained_earnings`. The dashboard sends it with `/predict` only
  while the retained-earnings box still holds the loaded figure, so a value
  the user typed is scored as typed. The result card shows a note when RE′
  differs from Yahoo's figure by more than 25%. The overview table marks
  those rows with †.
- **Effect: 8 zone changes, all upward.** Distress → grey: NTPC (Z″ 0.97 →
  1.91), POWERGRID (0.75 → 1.65), JSWENERGY (0.89 → 1.10), ONGC (Z 1.55 →
  2.12), OIL (1.52 → 1.90), TATASTEEL (1.72 → 1.85). Grey → safe: BPCL
  (2.86 → 3.24), BHEL (2.67 → 3.22). Vodafone Idea gets worse (−0.25 →
  −0.67), as it should. EMBASSY (a REIT: unit capital and distributions
  make its reserves negative) falls from 0.28 to −0.17 and needs its own
  treatment, not this one.
- **Built: standalone zone for groups (2026-12-17).** NSE's results API
  is bot-protected (Akamai) from both this sandbox and BSE's equivalent, so
  filing IDs are curated by hand in `data/company_structure.json`
  (`filings`), found by web search after each year's results.
  `tests/test_nse_filings.py` fails 15 months after a filing's period end,
  so a missed update shows up in CI. The weekly NSE snapshot fetches each
  group's standalone filing (`src/nse_filings.py`) and checks it is the
  right company, the standalone report and the curated year. A failed fetch
  is recorded on the company, never fails the job. The group's zone is then
  the parent company's own classic Z: RE = other equity − premium, EBIT =
  PBT + finance costs, and market value = the listed parent's market cap.
  The consolidated gauges stay on the card "for reference". The model's
  probability is unchanged.

  | Group | Standalone filing | Parent alone (FY2026) |
  |---|---|---|
  | GRASIM | 159219 | Z 5.86, safe (consolidated Z 0.88) |
  | M&M | 155573 | parsed; scored after the next refresh |
  | TVSMOTOR | 157377 | parsed; scored after the next refresh |
  | LT, ASHOKLEY, GODREJIND | not found yet | stay "not comparable" |

  Caveats shown on the card: standalone figures leave out guarantees the
  parent has given its subsidiaries, and the market-value term (market cap
  ÷ standalone liabilities) dominates a holding parent's Z, because the
  market cap includes the subsidiaries the balance sheet carries at cost.
  GODREJIND moved Godrej Capital to its wholly owned Godrej Investment in
  Jan 2026; it still consolidates the lender, so its entry stays.
- **Still open.** (a) The model's own input: re-fetch India training rows
  with RE′ and retrain, a separate, deliberate step. (b) Standalone filings
  for LT, ASHOKLEY and GODREJIND. (c) REITs/InvITs (EMBASSY) need their own
  structure kind.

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

---

## 3. Peer review: Alok Industries (ALOKINDS), 2026-12-17

A reviewer checked the dashboard's ALOKINDS inputs against Alok's FY26
consolidated statements. The verdict is unchanged: **deep in distress on
paper**, with Z −5.16. Here is what the review found and what it changes in
the plan.

### What held up, what didn't

| Input | Screener (Yahoo) | Reported FY26 (per the review) | Verdict |
|---|---|---|---|
| Total assets / liabilities | ₹64.7B / ₹280.0B | ₹64.75B / ₹280.02B | Exact |
| Current assets / liabilities | ₹14.4B / ₹23.5B | ₹14.39B / ₹23.49B | Exact |
| Retained earnings | −₹249.9B | Reserves & surplus −₹220.24B | Yahoo takes the P&L deficit line only |
| Sales | ₹36.4B | ₹37.15B | Operating Revenue, our new fallback, is slightly lower |
| EBIT | −₹4.5B | about −₹1.45B (PBT −₹7.45B + ~₹6.0B interest) | Yahoo's EBIT is about ₹3B lower |

- **Math reproduced here:** Z −5.16 on the screener's inputs and −4.36 on
  the reported ones. Both are far below 1.81.
- **Not checked line by line:** the reported figures come from the review's
  sources (Alok's annual report and aggregators), which I didn't re-check
  against the annual report.

**What this means for the plan:**
- **Phase 2's retained-earnings suspicion is confirmed in kind.** Yahoo's
  "Retained Earnings" for an Ind AS filer is one line of Other equity, not
  total reserves. For Alok the gap is ~12%; for Grasim it is likely much
  larger. Phase 2 should use total Other equity, i.e. book equity minus
  share capital.
- **EBIT needs its own check.** Recompute it as profit before tax plus
  finance cost, and flag a gap of more than ~25% against Yahoo's figure.
  Alok's finance cost also includes non-cash dividends accrued on Reliance's
  9% preference shares, so EBIT-based ratios overstate cash stress.
- **The Operating Revenue fallback slightly understates sales** where
  "other operating revenue" exists (~2% here). That is acceptable for
  screening, and it was already noted in the RCA.

### What the score can't see: support from a parent company

Verified against CARE's own releases:
- [Jan 2026](https://www.careratings.com/upload/CompanyFiles/PR/202601120117_Alok_Industries_Limited.pdf):
  Alok's bank facilities rated **CARE AA+/Stable**.
- [May 2025](https://www.careratings.com/upload/CompanyFiles/PR/202505120514_Alok_Industries_Limited.pdf):
  Reliance Industries holds **40.01%** and has given **unconditional,
  irrevocable corporate guarantees** on the term debt.

CRISIL rated it A/Stable in [Oct 2024](https://crisil.com/mnt/winshare/Ratings/RatingList/RatingDocs/AlokIndustries_October%2015_%202024_RR_353229.html).
The review's lender split (₹3,500 Cr, SBI and Axis) and its cash-flow
figures were not verified here.

This is not a structure that *misreads* Altman, unlike Grasim. Alok really
is insolvent on its own balance sheet. The difference is that a AAA parent
stands behind its debt. So it should **not** be greyed out as "not
comparable". It should keep its red zone and gain context, which is exactly
the Phase 3 "rating disagreement" flag. Alok is the first real case for it.
Note that the model trained on ALOKINDS, and the dashboard already warns
about that.

### Phase 3, extended with the review's checklist

| # | Signal | Distress if | Source | Automatable? |
|---|---|---|---|---|
| 1 | Operating cash flow vs **cash** interest paid | CFO can't cover cash interest, repeatedly | Yahoo cash-flow statement | Yes |
| 2 | Debt due within 12 months vs cash and undrawn lines | A "debt wall" | Rating rationales | Partly (manual) |
| 3 | Credit rating, recent downgrades | D/C grade, multi-notch cuts; or AA+ while the screen says distress (disagreement) | CARE / CRISIL / ICRA releases | Curated list first |
| 4 | Promoter pledge | More than ~50% of promoter shares pledged | NSE shareholding pattern (nseindia allowed) | Yes, to build |
| 5 | Auditor "going concern" / emphasis of matter | Present | Annual report | Manual |
| 6 | Contingent liabilities, guarantees given | Large relative to net worth | Notes to accounts | Manual |
| 7 | Receivable and payable days, 3–5 years | Rising receivable days or ballooning payable days | Yahoo balance sheet + income statement | Yes |

**Suggested order:**
1. Signals 1 and 7 (Yahoo data the project already fetches).
2. Signal 3 as a small curated list in the same pattern as
   `data/company_structure.json`, with a `credit_support` entry:
   ALOKINDS → Reliance guarantee, CARE AA+.
3. Signal 4 from NSE.
4. Signals 2, 5 and 6 stay a manual checklist shown with the score.
