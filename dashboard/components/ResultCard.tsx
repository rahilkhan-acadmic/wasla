import { AltmanInputs, PredictResponse, StandaloneScores, Structure } from "../lib/api";
import { formatCompact } from "../lib/financials";
import { ZONE_BY_KEY } from "../lib/zones";
import ZScoreGauge from "./ZScoreGauge";

/** Why the Altman zone shown isn't the classic Z zone, for the companies
 * whose structure the classic Z misreads. Nothing for ordinary companies. */
function StructureNote({ structure, zone }: { structure: Structure; zone: PredictResponse["effective_zone"] }) {
  const z = ZONE_BY_KEY[zone];
  return (
    <div className="structure-note">
      <p>
        <span className="chip">{structure.label}</span>{" "}
        <span className={`zone-label ${z.toneClass}`}>
          <span className="zone-icon" aria-hidden="true">
            {z.icon}
          </span>
          {structure.basis === "zpp"
            ? `${z.label} (from Z″)`
            : structure.basis === "standalone"
              ? `${z.label} (parent company alone)`
              : z.label}
        </span>
      </p>
      {structure.basis === "standalone" && structure.standalone && (
        <StandaloneLine s={structure.standalone} />
      )}
      <p className="muted-note">
        {structure.reason}
        {structure.basis === null && " Use the model score and other checks (debt cover, credit rating) instead."}
        {structure.sources.length > 0 && (
          <>
            {" "}
            Source:{" "}
            {structure.sources.map((s, i) => (
              <span key={s.url}>
                {i > 0 && " · "}
                <a href={s.url} target="_blank" rel="noreferrer">
                  {s.label}
                </a>
              </span>
            ))}
          </>
        )}
      </p>
    </div>
  );
}

/** The Altman values use the company's reserves, not Yahoo's retained-
 * earnings line (src/altman_inputs.py). Shown only when that changes the
 * figure materially. */
function ReservesNote({ inputs }: { inputs: AltmanInputs }) {
  const inr = (n: number) => formatCompact(n, "INR");
  return (
    <p className="muted-note reserves-note">
      <strong>Altman uses reserves.</strong> Yahoo reports only the &ldquo;retained earnings&rdquo; line (
      {inr(inputs.retained_earnings_reported)}); the zones above use total reserves from the same balance sheet (
      {inr(inputs.retained_earnings_used)}: owners&rsquo; equity less share capital and premium). With Yahoo&rsquo;s
      figure, Z would be {inputs.z_score_reported.toFixed(2)} and Z″ {inputs.z_double_prime_reported.toFixed(2)}. The
      model&rsquo;s probability still uses Yahoo&rsquo;s figure, as in its training data.
    </p>
  );
}

/** The parent's own figures behind a group's zone, with a link to the filing. */
function StandaloneLine({ s }: { s: StandaloneScores }) {
  const money = (n: number) => formatCompact(n, s.currency ?? "INR");
  const year = s.period_end
    ? new Date(`${s.period_end}T00:00:00Z`).toLocaleDateString("en-GB", {
        day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
      })
    : null;
  return (
    <p className="standalone-line">
      Parent company alone{year && <>, year to {year}</>}: <strong>Z {s.z_score.toFixed(2)}</strong> (Z″{" "}
      {s.z_double_prime.toFixed(2)}) on total assets {money(s.total_assets)} and liabilities{" "}
      {money(s.total_liabilities)}
      {s.source_url && (
        <>
          {" "}
          (
          <a href={s.source_url} target="_blank" rel="noreferrer">
            NSE results filing
          </a>
          )
        </>
      )}
      . The gauges below are the consolidated group, for reference.
    </p>
  );
}

// Same 0.33 / 0.66 cut-offs as before, named the way the Market Overview
// pie will name them (Low / Moderate / High risk).
function probabilityBand(p: number): { key: "low" | "medium" | "high"; label: string; icon: string } {
  if (p < 0.33) return { key: "low", label: "Low risk", icon: "✓" };
  if (p < 0.66) return { key: "medium", label: "Moderate risk", icon: "!" };
  return { key: "high", label: "High risk", icon: "✕" };
}

export default function ResultCard({ result, stale = false }: { result: PredictResponse; stale?: boolean }) {
  const band = probabilityBand(result.probability_distressed);
  const structure = result.structure && result.structure.kind !== "standard" ? result.structure : null;

  return (
    <section className={`card result-card ${stale ? "result-stale" : ""}`} aria-live="polite">
      <h2>Result — {result.ticker}</h2>
      {stale && (
        <p className="notice notice-info">
          The figures have changed since this score. Press <strong>Score</strong> to update it.
        </p>
      )}

      <div className="hero">
        <div className="hero-figure">{(result.probability_distressed * 100).toFixed(1)}%</div>
        <div className="hero-caption">probability of financial distress</div>
        <div className={`risk-label risk-${band.key}`}>
          <span className="zone-icon" aria-hidden="true">
            {band.icon}
          </span>
          {band.label}
        </div>
      </div>

      {structure && <StructureNote structure={structure} zone={result.effective_zone} />}

      <div
        className={`gauges ${structure?.basis === null || structure?.basis === "standalone" ? "gauges-muted" : ""}`}
      >
        <ZScoreGauge
          variant="z"
          score={result.z_score}
          zone={result.z_score_zone}
          role={structure?.basis === "standalone" ? "reference" : structure?.basis === null ? "none" : "secondary"}
        />
        <ZScoreGauge
          variant="z2"
          score={result.z_double_prime}
          zone={result.z_double_prime_zone}
          role={
            structure?.basis === "zpp"
              ? "lead"
              : structure?.basis === "standalone"
                ? "reference"
                : structure
                  ? "none"
                  : "secondary"
          }
        />
      </div>

      {result.altman_inputs?.material && <ReservesNote inputs={result.altman_inputs} />}

      <div className="chips">
        <span className={`chip ${result.cash_burning ? "chip-warn" : ""}`}>
          {result.cash_burning ? "Loss-making (EBIT below zero)" : "EBIT positive"}
        </span>
      </div>

      <p className="muted-note">
        A screening signal, not a credit rating. News sentiment is not used yet (always 0.0), and the model has seen
        few Indian companies, so treat scores for Indian tickers with extra caution.
      </p>
    </section>
  );
}
