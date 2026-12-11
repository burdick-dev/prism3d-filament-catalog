// Reads Bambu Lab's technical data sheets (templates V1.0 to V4.0): a title, then sections that
// each start with "• ", holding two- or three-column tables flattened to one row per line.

import { measurement } from "./measurements";
import type { Measurement, Range, Reading } from "./record";
import { range, rowsOf, sections } from "./text";

/** Rows that start a recommended setting. Others in that section continue the row above. */
const settingLabels = [
  /^Drying Settings/,
  /^Printing and (Storage|Keeping)/,
  /^Nozzle Size/,
  /^Nozzle Temperature/,
  /^(Build Plate Type|Bed Type)/,
  /^Bed Surface Preparation/,
  /^Bed Temperature/,
  /^Cooling Fan/,
  /^Printing Speed/,
  /^Retraction/,
  /^Chamber Temperature/,
  /^Max (Overhang|Bridging)/,
  /^Support/,
  /^Glue/,
  /^Printers Compatibility/,
];

/** A table's own heading, such as "Mechanical Properties (Dry state)". */
const heading = /^[A-Z][a-z]+( [A-Za-z]+)* Properties/;

/** Rows that start a result in the Properties section. */
const propertyLabels = [
  /^Density/,
  /^Melt Index/,
  /^Melting Temperature/,
  /^Glass Transition/,
  /^Crystallization/,
  /^Vica[rt] Softening/,
  /^Heat Deflection/,
  /^Saturated Water Absorption/,
  /^Young's Modulus/,
  /^Tensile Strength/,
  /^Breaking Elongation/,
  /^Bending (Modulus|Strength)/,
  /^Impact Strength/,
  heading,
  /^Subjects/,
];

/** The sheet's text as read from the PDF, or `null` when it is not this template. */
export function readBambu(text: string): Reading | null {
  const lines = normalize(text).split("\n");
  const version = lines.join(" ").match(/Technical Data Sheet (V\d+(\.\d+)?)/)?.[1] ?? null;
  const parts = sections(lines);
  const settings = parts.get("Recommended Printing Settings");
  const properties = parts.get("Properties");
  if (version === null || settings === undefined || properties === undefined) return null;
  const title = lines[lines.findIndex((line) => /Technical Data Sheet/.test(line)) + 1]?.trim() ?? "";
  const reading: Reading = {
    title,
    version,
    density: null,
    nozzle: null,
    bed: null,
    chamber: null,
    drying: null,
    fan: null,
    print_speed: null,
    min_nozzle: null,
    measurements: [],
    unparsed: [],
  };
  for (const row of rowsOf(settings, settingLabels)) setting(reading, row);
  results(reading, properties);
  return reading;
}

/** One recommended setting into `reading`. */
function setting(reading: Reading, row: string) {
  const rangeOf = (pattern: RegExp): Range | null => (pattern.test(row) ? range(row) : null);
  reading.nozzle ??= rangeOf(/^Nozzle Temperature/);
  reading.bed ??= rangeOf(/^Bed Temperature/);
  reading.chamber ??= rangeOf(/^Chamber Temperature/);
  reading.fan ??= rangeOf(/^Cooling Fan/);
  reading.print_speed ??= rangeOf(/^Printing Speed/);
  if (/^Nozzle Size/.test(row)) {
    const sizes = [...row.matchAll(/\d+(\.\d+)?/g)].map((match) => Number(match[0]));
    reading.min_nozzle = sizes.length ? Math.min(...sizes) : null;
  }
  const drying = row.match(/^Drying Settings.*?(\d+(?:\.\d+)?)\s*°C,\s*(\d+(?:\.\d+)?)/);
  if (drying && reading.drying === null) {
    reading.drying = { temperature: Number(drying[1]), hours: Number(drying[2]) };
  }
}

/** The Properties section's results. The first of a property and direction wins. */
function results(reading: Reading, lines: string[]) {
  let conditioning: string | null = null;
  const seen = new Set<string>();
  for (const row of rowsOf(lines, propertyLabels)) {
    if (heading.test(row)) {
      conditioning = /Dry state/i.test(row) ? "dry" : null;
      continue;
    }
    if (/^Subjects/.test(row)) continue;
    const taken = measurement(row, conditioning);
    if (taken === "skip") continue;
    if (taken === null) {
      reading.unparsed.push(row);
      continue;
    }
    for (const result of taken) keep(reading, result, seen);
  }
}

function keep(reading: Reading, result: Measurement, seen: Set<string>) {
  if (result.property === "density") {
    reading.density ??= result.value;
    return;
  }
  const key = `${result.property}:${result.direction}`;
  if (seen.has(key)) {
    reading.unparsed.push(`(repeated) ${result.source_quote}`);
    return;
  }
  seen.add(key);
  reading.measurements.push(result);
}

/** Full-width punctuation and the sheets' spelling variants, made plain. */
export function normalize(text: string): string {
  return (
    text
      .replaceAll("＜", "<")
      .replaceAll("＞", ">")
      .replaceAll("（", "(")
      .replaceAll("）", ")")
      .replaceAll("，", ",")
      .replaceAll("；", ";")
      .replaceAll("：", ":")
      .replace(/[–—]/g, "-")
      .replaceAll("℃", "°C")
      // "6.3% ± 1.2%" as "6.3 ± 1.2 %", the way most rows write it.
      .replace(/(\d+(?:\.\d+)?)\s*(%|MPa|°C|kJ\/m²)\s*±\s*(\d+(?:\.\d+)?)\s*\2/g, "$1 ± $3 $2")
      .replace(/N\s*\/\s*A/g, "N/A")
      .replace(/\bMPA\b/g, "MPa")
      .replaceAll("\r", "")
  );
}
