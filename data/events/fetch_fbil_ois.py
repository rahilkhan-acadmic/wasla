"""
Builds data/events/ois_daily.csv: FBIL's daily MIBOR-OIS benchmark rates
(1M, 3M, 6M, 1Y), from FBIL's public archive API
(www.fbil.org.in/wasdm/miborois/fetchfiltered, the same call its website
makes; ISO dates; authenticated=false).

Why: the change in short OIS rates on an RBI decision day measures how
much of the decision was a surprise (RBI WP 03/2024 uses OIS the same
way). FBIL publishes OIS at 17:45 IST, after the 10:00 decision, so
OIS(decision day) - OIS(previous publication day) captures the reaction.
Used by src/event_study.py.

Incremental: months already complete in the CSV are not fetched again.

Usage (from the project root):
    python data/events/fetch_fbil_ois.py [--start 2020-12-01] [--end today]
"""

import argparse
import csv
import datetime
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "ois_daily.csv")
URL = ("https://www.fbil.org.in/wasdm/miborois/fetchfiltered"
       "?fromDate={start}&toDate={end}&authenticated=false")
TENORS = ("1M", "3M", "6M", "1Y")
UA = {"User-Agent": "Mozilla/5.0 (research script; FBIL MIBOR-OIS archive)"}


def parse(records: list) -> list[dict]:
    rows = []
    for r in records:
        tenor = (r.get("tenorName") or "").strip()
        if tenor not in TENORS or r.get("rate") is None:
            continue
        rows.append({"date": r["processRunDate"][:10], "tenor": tenor, "rate": float(r["rate"])})
    return rows


def months(start: datetime.date, end: datetime.date):
    d = start.replace(day=1)
    while d <= end:
        nxt = (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
        yield max(d, start), min(nxt - datetime.timedelta(days=1), end)
        d = nxt


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2020-12-01")
    ap.add_argument("--end", default="today")
    a = ap.parse_args(argv)
    start = datetime.date.fromisoformat(a.start)
    end = datetime.date.today() if a.end == "today" else datetime.date.fromisoformat(a.end)

    existing = []
    if os.path.exists(OUT):
        with open(OUT) as f:
            existing = list(csv.DictReader(f))
    have_months = {r["date"][:7] for r in existing}
    this_month = datetime.date.today().isoformat()[:7]

    new, errors = [], []
    for m_start, m_end in months(start, end):
        key = m_start.isoformat()[:7]
        if key in have_months and key != this_month:
            continue  # complete month already stored
        try:
            req = urllib.request.Request(URL.format(start=m_start, end=m_end), headers=UA)
            data = json.loads(urllib.request.urlopen(req, timeout=40).read())
            if not isinstance(data, list):
                raise ValueError(f"unexpected response: {str(data)[:120]}")
            new += parse(data)
        except Exception as e:
            errors.append(f"{key}: {type(e).__name__}: {e}")
        time.sleep(0.3)

    refetched = {r["date"][:7] for r in new}
    rows = [r for r in existing if r["date"][:7] not in refetched] + new
    dedup = {(r["date"], r["tenor"]): r for r in rows}
    rows = sorted(dedup.values(), key=lambda r: (r["date"], TENORS.index(r["tenor"])))
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "tenor", "rate"])
        w.writeheader()
        w.writerows(rows)
    days = len({r["date"] for r in rows})
    print(f"{len(new)} rows fetched; {days} publication days in {OUT}")
    if errors:
        print(f"{len(errors)} errors:", *errors, sep="\n  ")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
