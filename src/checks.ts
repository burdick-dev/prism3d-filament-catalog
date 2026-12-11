// The checks every published value passes, in place of a person reading each record against its
// sheet. They are independent of the reader that took the value: a reader's mistake, or a value
// Claude made up, fails them.
//
//   1. A result's quote is in the sheet's text, word for word. A quote rebuilt from a table's
//      layout lists its cells apart by " | ", and each cell must be there.
//   2. The quote holds the result: its value, its ± and its unit, and its direction when it has one.
//   3. Every value is within what that property can be for a filament.
//   4. A result agrees with the Open Filament Database's, where both have the same one.
//
// A value that fails is held back, never published.

import type { DatasheetRecord, Measurement, Range } from "./record";
import { keepPrinted } from "./specimens";
import { normalize } from "./text";

/** One value that failed, and why. `field` is a setting's name, or a result's property. */
export type Problem = { field: string; quote: string | null; reason: string };

/** The parts of an Open Filament Database filament these checks read. */
export type OfdbFilament = {
  mechanical?: { property: string; direction: string | null; value: number; unit: string }[] | null;
};

/** What a property can be, in the unit the records use. */
const bounds: Record<string, { unit: string; min: number; max: number }> = {
  tensile_strength: { unit: "MPa", min: 1, max: 250 },
  tensile_modulus: { unit: "MPa", min: 1, max: 25000 },
  tensile_strength_yield: { unit: "MPa", min: 1, max: 250 },
  elongation_at_yield: { unit: "%", min: 0.1, max: 100 },
  flexural_strength: { unit: "MPa", min: 1, max: 400 },
  flexural_modulus: { unit: "MPa", min: 1, max: 25000 },
  elongation_at_break: { unit: "%", min: 0.1, max: 1500 },
  impact_strength: { unit: "kJ/m2", min: 0.1, max: 300 },
  impact_strength_notched: { unit: "kJ/m2", min: 0.1, max: 300 },
  izod_impact_strength: { unit: "kJ/m2", min: 0.1, max: 300 },
  izod_impact_strength_notched: { unit: "kJ/m2", min: 0.1, max: 300 },
  heat_deflection_18: { unit: "°C", min: 20, max: 350 },
  heat_deflection_045: { unit: "°C", min: 20, max: 350 },
  vicat_softening: { unit: "°C", min: 20, max: 350 },
  melt_flow_rate: { unit: "g/10 min", min: 0.1, max: 200 },
  melting_temperature: { unit: "°C", min: 50, max: 450 },
  glass_transition: { unit: "°C", min: -100, max: 350 },
  crystallization_temperature: { unit: "°C", min: 20, max: 350 },
  water_absorption: { unit: "%", min: 0, max: 20 },
};

/** What a setting can be. */
const settings: Record<string, { min: number; max: number }> = {
  density: { min: 0.7, max: 5 },
  nozzle: { min: 150, max: 500 },
  bed: { min: 0, max: 150 },
  chamber: { min: 0, max: 100 },
  drying_temperature: { min: 30, max: 150 },
  drying_hours: { min: 0.5, max: 48 },
  fan: { min: 0, max: 100 },
  print_speed: { min: 1, max: 1000 },
  min_nozzle: { min: 0.1, max: 1.2 },
};

/** The sha256 of no bytes at all. */
const emptyFile = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";

/** Whitespace closed up, so a row the PDF wrapped still matches. */
const squeeze = (text: string) => text.replace(/\s+/g, " ").trim();

/** A unit as plain letters, so "kJ/m²" and "kJ/m2" are one unit. */
const unitKey = (text: string) =>
  text.replaceAll("㎡", "m2").replaceAll("²", "2").replaceAll("³", "3").replace(/\s+/g, "").toLowerCase();

/** Every number written in `quote`, read with a decimal point, with a decimal comma, and with thousands separators. */
function numbersIn(quote: string): number[] {
  const found: number[] = [];
  // A minus sign counts only before a number, not as a dash after one, as in "ISO 527-2".
  for (const match of quote.replaceAll("−", "-").matchAll(/(?:(?<![0-9A-Za-z])-)?\d+(?:[.,]\d+)*/g)) {
    const written = match[0];
    found.push(Number(written.replaceAll(",", "")));
    if (/^-?\d+,\d+$/.test(written)) found.push(Number(written.replace(",", ".")));
  }
  return found.filter((number) => Number.isFinite(number));
}

const same = (a: number, b: number) => Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a));

/** Whether `quote` writes `value`, allowing for GPa a record holds as MPa. */
function writes(quote: string, value: number, unit: string): boolean {
  const numbers = numbersIn(quote);
  if (numbers.some((number) => same(number, value))) return true;
  return unit === "MPa" && /GPa/.test(quote) && numbers.some((number) => same(number * 1000, value));
}

/** Checks 2 and 3 for one result. */
function resultProblems(result: Measurement): string[] {
  const problems: string[] = [];
  const quote = result.source_quote;
  if (!writes(quote, result.value, result.unit)) problems.push(`the quote does not hold ${result.value}`);
  if (result.plus_minus !== null && !writes(quote, result.plus_minus, result.unit)) {
    problems.push(`the quote does not hold ± ${result.plus_minus}`);
  }
  const unitWritten = unitKey(quote).includes(unitKey(result.unit)) || (result.unit === "MPa" && /GPa/.test(quote));
  if (!unitWritten) problems.push(`the quote does not give the unit ${result.unit}`);
  if (result.direction === "XY" && !/X\s*-?\s*Y/.test(quote)) problems.push("the quote does not say X-Y");
  if (result.direction === "Z" && !/(?<![A-Za-z])Z(?![A-Za-z])/.test(quote)) problems.push("the quote does not say Z");
  const bound = bounds[result.property];
  if (bound === undefined) problems.push(`${result.property} is not a property these checks know`);
  else if (bound.unit !== result.unit)
    problems.push(`${result.property} should be in ${bound.unit}, not ${result.unit}`);
  else if (result.value < bound.min || result.value > bound.max) {
    problems.push(`${result.value} ${result.unit} is outside ${bound.min} to ${bound.max}`);
  }
  if (result.plus_minus !== null && (result.plus_minus < 0 || result.plus_minus > Math.abs(result.value))) {
    problems.push(`± ${result.plus_minus} is larger than the value`);
  }
  return problems;
}

/** Check 3 for the settings, which come from tables without a quote. */
function settingProblems(record: DatasheetRecord): Problem[] {
  const problems: Problem[] = [];
  const within = (field: string, value: number | null) => {
    const bound = settings[field];
    if (value === null || bound === undefined) return;
    if (value < bound.min || value > bound.max) {
      problems.push({ field, quote: null, reason: `${value} is outside ${bound.min} to ${bound.max}` });
    }
  };
  const range = (field: string, value: Range | null) => {
    if (value === null) return;
    within(field, value.min);
    within(field, value.max);
    if (value.min !== null && value.max !== null && value.min > value.max) {
      problems.push({ field, quote: null, reason: `its lowest, ${value.min}, is above its highest, ${value.max}` });
    }
  };
  within("density", record.density);
  range("nozzle", record.nozzle);
  range("bed", record.bed);
  range("chamber", record.chamber);
  range("fan", record.fan);
  range("print_speed", record.print_speed);
  within("min_nozzle", record.min_nozzle);
  within("drying_temperature", record.drying?.temperature ?? null);
  within("drying_hours", record.drying?.hours ?? null);
  return problems;
}

/** Check 4: the database's result for the same property and direction, when it differs. */
function disagreement(result: Measurement, ofdb: OfdbFilament | undefined): string | null {
  const theirs = ofdb?.mechanical?.find(
    (other) =>
      other.property === result.property &&
      (other.direction === "unknown" ? null : other.direction) === result.direction &&
      unitKey(other.unit) === unitKey(result.unit),
  );
  if (theirs === undefined || same(theirs.value, result.value)) return null;
  return `the Open Filament Database gives ${theirs.value} ${theirs.unit}`;
}

/**
 * Every problem with `record`. `text` is its sheet's text as extracted, or `null` when the sheet
 * could not be fetched again, which skips check 1. `ofdb` is the database's filament, if it has it.
 */
export function check(record: DatasheetRecord, text: string | null, ofdb?: OfdbFilament): Problem[] {
  const sheet = text === null ? null : squeeze(normalize(text));
  const inSheet = (quote: string) =>
    sheet === null || quote.split(/; | \| /).every((part) => sheet.includes(squeeze(part)));
  const problems = settingProblems(record);
  if (record.sheet.sha256 === emptyFile) {
    problems.push({
      field: "sheet",
      quote: null,
      reason: "its sha256 is an empty file's, so the sheet read is not pinned",
    });
  }
  for (const result of record.measurements) {
    const reasons = resultProblems(result);
    if (!inSheet(result.source_quote)) reasons.push("the quote is not in the sheet");
    const other = disagreement(result, ofdb);
    if (other) reasons.push(other);
    for (const reason of reasons) problems.push({ field: result.property, quote: result.source_quote, reason });
  }
  if (record.specimen && !inSheet(record.specimen.source_quote)) {
    problems.push({ field: "specimen", quote: record.specimen.source_quote, reason: "the quote is not in the sheet" });
  }
  return problems;
}

/**
 * `record` with every value that failed held back: a result moves to `unparsed` with its reason, a
 * setting becomes `null`, and results that needed the specimen's quote go to `excluded`.
 */
export function holdBack(record: DatasheetRecord, problems: Problem[]): DatasheetRecord {
  if (problems.length === 0) return record;
  const held = structuredClone(record);
  const failed = new Map<string, string[]>();
  for (const problem of problems) {
    if (problem.quote === null || problem.field === "specimen") continue;
    const key = `${problem.field}\u0000${problem.quote}`;
    failed.set(key, [...(failed.get(key) ?? []), problem.reason]);
  }
  held.measurements = held.measurements.filter((result) => {
    const reasons = failed.get(`${result.property}\u0000${result.source_quote}`);
    if (reasons === undefined) return true;
    held.unparsed.push(`(held back: ${reasons.join("; ")}) ${result.source_quote}`);
    return false;
  });
  for (const problem of problems) {
    if (problem.quote !== null) continue;
    if (problem.field === "density") held.density = null;
    else if (problem.field === "drying_temperature" || problem.field === "drying_hours") held.drying = null;
    else if (problem.field === "min_nozzle") held.min_nozzle = null;
    else if (problem.field in held) (held as Record<string, unknown>)[problem.field] = null;
  }
  if (problems.some((problem) => problem.field === "specimen")) {
    held.unparsed.push(`(held back: the quote is not in the sheet) ${held.specimen?.source_quote}`);
    held.specimen = null;
    keepPrinted(held);
  }
  return held;
}
