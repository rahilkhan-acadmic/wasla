import data from "../data/insolvency_cases.json";

// Insolvency Watch cases still trading on NSE whose rows are in the model's
// training labels (data/sources/india_distress_labels.csv). Their India
// training rows are whatever Yahoo Finance has today (no point-in-time fetch
// for India), so a model score on their current figures is a score on data
// the model learned as "distressed" -- not an independent prediction.
const TRAINED_BY_SYMBOL = new Map<string, string>(
  data.cases
    .filter((c) => c.in_training_labels && c.current_symbol)
    .map((c) => [c.current_symbol as string, c.company])
);

/** The insolvency case's company name if the model trained on this NSE symbol. */
export function trainedInsolvencyCase(symbol: string | null | undefined): string | null {
  return (symbol && TRAINED_BY_SYMBOL.get(symbol.toUpperCase())) || null;
}
