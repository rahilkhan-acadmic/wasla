import { EffectiveZone } from "./api";

// Altman zones as the dashboard counts them: the classic Z zone for most
// companies, the Z'' zone for utilities and real estate, and "not
// comparable" for groups that consolidate a lender (src/company_structure.py).
// Status colours for the three real zones; a neutral one for "not
// comparable", which is deliberately not a verdict. Every zone is also named
// in text with an icon -- colour never carries the meaning alone.
export const ZONES: {
  key: EffectiveZone;
  label: string;
  icon: string;
  colorVar: string;
  toneClass: string;
  note: string;
}[] = [
  { key: "safe", label: "Safe zone", icon: "✓", colorVar: "var(--status-good)", toneClass: "zone-safe", note: "Z above 2.99" },
  { key: "grey", label: "Grey zone", icon: "!", colorVar: "var(--status-warning)", toneClass: "zone-grey", note: "Z 1.81–2.99" },
  { key: "distress", label: "Distress zone", icon: "✕", colorVar: "var(--status-critical)", toneClass: "zone-distress", note: "Z below 1.81" },
  {
    key: "not_comparable",
    label: "Not comparable",
    icon: "–",
    colorVar: "var(--baseline)",
    toneClass: "zone-not_comparable",
    note: "group with a lending arm",
  },
];

export const ZONE_BY_KEY = Object.fromEntries(ZONES.map((z) => [z.key, z])) as Record<EffectiveZone, (typeof ZONES)[number]>;
