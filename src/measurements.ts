// One row of a data sheet's results table into measurements, named as the Open Filament Database
// names them.

import type { Measurement } from "./record";

/** A row's label and the property it is. Heat deflection is decided by its load. */
const properties: [RegExp, string][] = [
  [/^Density/, "density"],
  [/^Melt Index/, "melt_flow_rate"],
  [/^Melting Temperature/, "melting_temperature"],
  [/^Glass Transition/, "glass_transition"],
  [/^Crystallization/, "crystallization_temperature"],
  [/^Vica[rt] Softening/, "vicat_softening"],
  [/^Saturated Water Absorption/, "water_absorption"],
  [/^Young's Modulus/, "tensile_modulus"],
  [/^Tensile Strength/, "tensile_strength"],
  [/^Breaking Elongation/, "elongation_at_break"],
  [/^Bending Modulus/, "flexural_modulus"],
  [/^Bending Strength/, "flexural_strength"],
  [/^Impact Strength/, "impact_strength"],
];

const units = String.raw`g\/cm³|g\/10\s*min|°C|MPa|kJ\/m²|kJ\/m2|%`;
/** A result: "33 ± 3 MPa", "0.65%", or "> 650%" (`qualifier` set, so it is not taken). */
const result = new RegExp(
  String.raw`(?<qualifier>[<>≤≥]\s*)?(?<value>\d+(?:\.\d+)?)\s*(?:±\s*(?<pm>\d+(?:\.\d+)?)\s*)?(?<unit>${units})(?![\w/])`,
  "g",
);

/**
 * The measurements in a row. `"skip"` for a row the sheet leaves empty or one that is not
 * a result; `null` for a result that cannot be taken exactly, such as "> 650%", so a person
 * checks it.
 */
export function measurement(row: string, conditioning: string | null): Measurement[] | "skip" | null {
  const property = propertyOf(row);
  if (property === null) return "skip";
  // The sheets write an empty result as "N/A" or a lone "/".
  if (/(\bN\/A|\s\/)\s*$/.test(row)) return "skip";
  const directed = row.match(/^[^()]*?\((X-Y|Z)\)/);
  const label = directed?.[0] ?? row.match(/^.*?(Temperature|Index|Rate|Density)/)?.[0] ?? "";
  const direction = directed?.[1] === "X-Y" ? "XY" : directed?.[1] === "Z" ? "Z" : null;
  const found = [...row.slice(label.length).matchAll(result)];
  // A test method can hold numbers with units, such as "260 °C, 2.16 kg": the results are the last
  // ones in the row. Impact strength can give two, unnotched then notched.
  const notched = property === "impact_strength" && /notched/i.test(row) && found.length >= 2;
  const taken = notched ? found.slice(-2) : found.slice(-1);
  const first = taken[0];
  if (first === undefined || taken.some((match) => match.groups?.qualifier)) return null;
  const standard = methodOf(row.slice(label.length, label.length + (first.index ?? 0)));
  return taken.map((match, at) => ({
    property: at === 1 ? "impact_strength_notched" : property === "heat_deflection" ? hdt(row) : property,
    direction,
    value: Number(match.groups?.value),
    plus_minus: match.groups?.pm === undefined ? null : Number(match.groups.pm),
    unit: unitOf(match.groups?.unit ?? ""),
    standard,
    conditioning,
    source_quote: row,
  }));
}

function propertyOf(row: string): string | null {
  if (/^Heat Deflection/.test(row)) return "heat_deflection";
  return properties.find(([label]) => label.test(row))?.[1] ?? null;
}

/** Heat deflection at 1.8 MPa or 0.45 MPa, as the Open Filament Database names them. */
function hdt(row: string): string {
  return /0\.45\s*MPa/.test(row) ? "heat_deflection_045" : "heat_deflection_18";
}

function methodOf(text: string): string | null {
  const method = text.replace(/[,;\s]+$/, "").trim();
  return method === "" ? null : method;
}

function unitOf(unit: string): string {
  if (unit.startsWith("kJ")) return "kJ/m2";
  if (unit.startsWith("g/10")) return "g/10 min";
  return unit;
}
