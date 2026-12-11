// What makers call each result, and the names the Open Filament Database gives them. Checked in
// order: the first pattern that matches a row names it, so narrower names come first.

/** `thermal` results are in °C; any other number with °C in their row is a test condition. */
export type Kind = "thermal" | "other";

export type Term = { pattern: RegExp; property: string | null; kind: Kind };

const term = (pattern: RegExp, property: string | null, kind: Kind = "other"): Term => ({ pattern, property, kind });

export const vocabulary: Term[] = [
  // Rows that look like results but are not ones the catalog keeps.
  term(/deflection at|hardness|rockwell|shore|\bodou?r\b|composition|\bcolou?r\b|resistivity|conductivity/i, null),
  term(/melt\s*(mass[- ]?flow|flow|volume)?\s*(rate|index)|\bMF[RI]\b/i, "melt_flow_rate"),
  term(/glass\s*transition|\bTg\b/i, "glass_transition", "thermal"),
  term(/crystalli[sz]ation/i, "crystallization_temperature", "thermal"),
  term(/melting\s*(temperature|point)/i, "melting_temperature", "thermal"),
  term(/vica[tr]|\bVST\b/i, "vicat_softening", "thermal"),
  term(/heat\s*(deflection|distortion)|\bHDT\b|deflection\s*temperature/i, "heat_deflection", "thermal"),
  term(/(water|moisture)\s*absorption/i, "water_absorption"),
  term(/density/i, "density"),
  term(/(flexural|flexular|bending)\s*modulus/i, "flexural_modulus"),
  term(/(flexural|flexular|bending)\s*strength/i, "flexural_strength"),
  term(/(young'?s|tensile|elastic|e-)\s*modulus|modulus\s*of\s*elasticity/i, "tensile_modulus"),
  term(/yield\s*strength|strength\s*(@|at)\s*yield|tensile\s*yield/i, "tensile_strength_yield"),
  term(/tensile\s*strength/i, "tensile_strength"),
  term(/elongation\s*(@|at)\s*yield/i, "elongation_at_yield"),
  term(/elongation/i, "elongation_at_break"),
  term(/izod/i, "izod_impact_strength"),
  term(/charpy|impact\s*stre(ngth|nght)/i, "impact_strength"),
];

/** The term naming a row, and where its label ends; `undefined` when none does. */
export function termOf(row: string): { term: Term; start: number; end: number } | undefined {
  for (const candidate of vocabulary) {
    const match = candidate.pattern.exec(row);
    if (match) return { term: candidate, start: match.index, end: match.index + match[0].length };
  }
  return undefined;
}

/**
 * Properties of the plastic itself, measured on pellets or a melt, not on a test piece. Every
 * other result depends on how its test piece was made, and is kept only from printed pieces.
 */
const material = new Set([
  "density",
  "melt_flow_rate",
  "glass_transition",
  "crystallization_temperature",
  "melting_temperature",
  "water_absorption",
]);

/** Whether a result is kept only when its test pieces were printed. */
export const needsPrintedSpecimen = (property: string) => !material.has(property);
