"use client";

import { useEffect, useMemo, useState } from "react";
import {
  MarketOverviewResponse,
  PredictResponse,
  RiskBand,
  UNIVERSES,
  Universe,
  getMarketOverview,
  isUniverse,
} from "../lib/api";
import { routeHref } from "../lib/routes";
import { ZONES } from "../lib/zones";
import RiskDonut from "./RiskDonut";
import StatusDonut from "./StatusDonut";

// Company Score's third column: where the whole market stands, so a single
// company's score has context. Same data as Market Overview (every index
// company with complete figures, scored with the current model).

type View = "zone" | "risk";

// Altman zones, structure-adjusted (lib/zones.ts): classic Z for most
// companies, Z'' for utilities and real estate, "not comparable" for groups
// that consolidate a lender.

/** .NS/.BO tickers are Indian; a bare ticker could be either market. */
function tickerMarket(ticker: string): Universe | null {
  return /\.(NS|BO)$/i.test(ticker.trim()) ? "nse" : null;
}

function band(p: number, t: { moderate: number; high: number }): RiskBand {
  return p < t.moderate ? "low" : p < t.high ? "moderate" : "high";
}

export default function MarketStatusCard({
  result,
  companyUniverse = null,
}: {
  result: PredictResponse | null;
  // Market of the company loaded into the form, when known: the card
  // switches to it, and only marks the company in its own index.
  companyUniverse?: Universe | null;
}) {
  const [universe, setUniverse] = useState<Universe>("nse");
  const [byUniverse, setByUniverse] = useState<Partial<Record<Universe, MarketOverviewResponse>>>({});
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>("zone");
  const data = byUniverse[universe] ?? null;

  // The market a score belongs to, fixed when the score arrives: the loaded
  // company's market if known, else an .NS/.BO ticker's, else whichever
  // index was on screen (manually typed figures). Each new score switches
  // the card to its market; a later manual switch to the other index then
  // shows no marker, since the company isn't in it.
  const [resultUniverse, setResultUniverse] = useState<Universe | null>(null);
  useEffect(() => {
    if (!result) {
      setResultUniverse(null);
      return;
    }
    const u = companyUniverse ?? tickerMarket(result.ticker) ?? universe;
    setResultUniverse(u);
    setUniverse(u);
    // Only a new result re-decides; companyUniverse/universe are read as of then.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result]);

  useEffect(() => {
    if (byUniverse[universe]) return; // loaded once per page view
    let cancelled = false;
    setError(null);
    getMarketOverview(universe)
      .then((d) => !cancelled && setByUniverse((m) => ({ ...m, [universe]: d })))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : "Could not load market data"));
    return () => {
      cancelled = true;
    };
  }, [universe, byUniverse]);

  // Never mark an Indian company on the S&P 500 donut or vice versa.
  const marked = result && resultUniverse === universe ? result : null;

  const zoneCounts = useMemo(() => {
    const c: Record<string, number> = { safe: 0, grey: 0, distress: 0, not_comparable: 0 };
    for (const co of data?.companies ?? []) {
      const z = co.effective_zone ?? co.z_score_zone;
      c[z] = (c[z] ?? 0) + 1;
    }
    return c;
  }, [data]);
  const zppCount = (data?.structures?.utility ?? 0) + (data?.structures?.real_estate ?? 0);
  const standaloneCount = (data?.companies ?? []).filter((c) => c.structure?.basis === "standalone").length;

  const notApplicable = data?.unscored.filter((u) => u.category === "not_applicable").length ?? 0;

  return (
    <section className="card market-status">
      <h2>Market status</h2>
      <label className="universe">
        <span className="sr-only">Universe</span>
        <select
          value={universe}
          onChange={(e) => isUniverse(e.target.value) && setUniverse(e.target.value)}
          aria-label="Universe"
        >
          {UNIVERSES.map((u) => (
            <option key={u.id} value={u.id}>
              {u.label}
            </option>
          ))}
        </select>
      </label>

      <div className="segmented" role="group" aria-label="Group companies by">
        <button type="button" aria-pressed={view === "zone"} onClick={() => setView("zone")}>
          Altman Z zone
        </button>
        <button type="button" aria-pressed={view === "risk"} onClick={() => setView("risk")}>
          Model risk
        </button>
      </div>

      {error && <p className="error-note">{error}</p>}
      {!error && !data && <p className="muted-note">Loading market…</p>}
      {data && !data.available && (
        <p className="muted-note">
          The {data.index} data hasn’t been collected yet. It refreshes every Sunday, or{" "}
          <a href={routeHref("market", universe === "nse" ? undefined : universe)}>refresh it now</a> from Market
          Overview.
        </p>
      )}

      {data?.available &&
        (view === "zone" ? (
          <StatusDonut
            size={150}
            centerLabel="companies"
            segments={ZONES.filter((z) => z.key !== "not_comparable" || zoneCounts.not_comparable > 0).map(
              (z) => ({ ...z, count: zoneCounts[z.key] ?? 0 })
            )}
            highlight={marked ? marked.effective_zone ?? marked.z_score_zone : null}
            highlightLabel={marked ? marked.ticker : "this company"}
          />
        ) : (
          <RiskDonut
            size={150}
            bands={data.bands}
            thresholds={data.thresholds}
            highlight={marked ? band(marked.probability_distressed, data.thresholds) : null}
            highlightLabel={marked ? marked.ticker : undefined}
          />
        ))}

      {data?.available && (
        <p className="muted-note">
          {data.scored} of {data.total} companies with complete figures
          {notApplicable > 0 && (
            <>
              ; {notApplicable} {universe === "nse" ? "banks/NBFCs/insurers" : "banks/insurers"} excluded (model
              doesn’t apply)
            </>
          )}
          .{" "}
          {view === "zone" && (zppCount > 0 || standaloneCount > 0 || zoneCounts.not_comparable > 0) && (
            <>
              Zones are structure-adjusted:{" "}
              {[
                zppCount > 0 && `${zppCount} utilities and real-estate companies use Z″`,
                standaloneCount > 0 &&
                  `${standaloneCount} ${standaloneCount === 1 ? "group" : "groups"} with a lending arm use the parent company’s own figures`,
                zoneCounts.not_comparable > 0 &&
                  `${zoneCounts.not_comparable} ${zoneCounts.not_comparable === 1 ? "group" : "groups"} with a lending arm aren’t comparable`,
              ]
                .filter(Boolean)
                .join("; ")}
              .{" "}
            </>
          )}
          Model {data.model_version ?? "—"}.{" "}
          {marked ? (
            <>
              <strong>{marked.ticker}</strong> is outlined in its {view === "zone" ? "zone" : "band"}.{" "}
            </>
          ) : result && resultUniverse ? (
            <>
              <strong>{result.ticker}</strong> is scored against the{" "}
              {UNIVERSES.find((u) => u.id === resultUniverse)?.short}, so it isn’t marked here.{" "}
            </>
          ) : (
            "Score a company to see where it sits. "
          )}
          <a href={routeHref("market", universe === "nse" ? undefined : universe)}>Full market overview</a>
        </p>
      )}
    </section>
  );
}
