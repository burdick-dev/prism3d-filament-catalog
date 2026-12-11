// One row of any maker's results table into measurements, whatever order its columns come in.
//
// A row is taken apart piece by piece: its label, direction, test standards, test conditions,
// unit, and what is left, which must be exactly one result (or, where the maker says so, one per
// column). Anything else is handed to a person rather than guessed.

import type { Measurement } from "./record";
import { normalize } from "./text";
import { termOf } from "./vocabulary";

export type RowOptions = {
  /** How the table's specimens were kept, such as `dry`, when its heading says. */
  conditioning?: string | null;
  /** The direction of each value column, for a table with one column per direction. */
  columns?: ("XY" | "Z")[];
};

/** A piece of a row that is not its result, by where it sits. */
type Piece = { start: number; end: number; text: string };

const number = String.raw`-?\d+(?:\.\d+)?`;
const standards =
  /\b(?:ISO|ASTM|GB\s*\/\s*T|DIN|EN|IEC|UL)\s*[A-Z]?\s*\d+(?:[.\-/:]\d+)*(?:-[A-Z]\b)?|\b(?:DSC|TGA)\b/g;
const conditions = [
  new RegExp(String.raw`${number}\s*°C\s*[,/]\s*${number}\s*kg`, "g"),
  new RegExp(String.raw`${number}\s*°C\s*,\s*${number}\s*%\s*RH`, "g"),
  new RegExp(String.raw`${number}\s*(?:mm|°C)\s*/\s*(?:min|h)\b`, "g"),
  new RegExp(String.raw`${number}\s*(?:kg|J|N)\b`, "g"),
  new RegExp(String.raw`(?:@|\bat)\s*${number}\s*°C`, "g"),
];
/** Units as makers write them, and as the records write them. */
const units: [RegExp, string][] = [
  [/g\s*\/\s*10\s*min/g, "g/10 min"],
  [/g\s*\/\s*(?:cm\s*[3³]?|cc)(?![a-z])/g, "g/cm³"],
  [/k[jJ]\s*\/\s*(?:m\s*[2²]|㎡)/g, "kJ/m2"],
  [/J\s*\/\s*m\b/g, "J/m"],
  [/GPa/g, "GPa"],
  [/MPa/g, "MPa"],
  [/°C/g, "°C"],
  [/%/g, "%"],
];
const result = new RegExp(
  String.raw`(?<bound>[<>≤≥~]\s*)?(?<value>${number})(?:\s*(?:±|\+/-)\s*(?<pm>\d+(?:\.\d+)?))?`,
  "g",
);

/**
 * The measurements in a row. `"skip"` for a row that is not a result the catalog keeps, or one
 * the maker left empty; `null` for one that cannot be taken exactly, so a person checks it.
 */
export function readRow(source: string, options: RowOptions = {}): Measurement[] | "skip" | null {
  const row = plain(source);
  const named = termOf(row);
  if (named?.term.property == null) return "skip";
  let rest = blank(row, named);
  const direction = directionOf(rest);
  rest = rest.replace(/\((?:X-?Y|X-?Z|Z-?X|Z)\)|\b(?:X-Y|X-Z|Z-X)\b/g, (found) => " ".repeat(found.length));
  const method: Piece[] = [];
  let property = named.term.property;
  if (property === "heat_deflection") {
    // The load can sit in the label itself, as in "HDT/B".
    const load = loadOf(row);
    if (load === null) return null;
    property = load.property;
    method.push(load.piece);
    rest = blank(rest, load.piece);
  }
  for (const pattern of [
    standards,
    ...conditions,
    ...(named.term.kind === "thermal" ? [] : [/-?\d+(?:\.\d+)?\s*°C/g]),
  ]) {
    for (const piece of pieces(rest, pattern)) {
      method.push(piece);
      rest = blank(rest, piece);
    }
  }
  const found = new Set<string>();
  for (const [pattern, unit] of units) {
    for (const piece of pieces(rest, pattern)) {
      found.add(unit);
      rest = blank(rest, piece);
    }
  }
  const values = [...rest.matchAll(result)];
  if (values.length === 0) return /\bN\/A\b|(^|\s)[/-](\s|$)/.test(rest) ? "skip" : null;
  const [unit, ...others] = [...found];
  if (unit === undefined || others.length || values.some((value) => value.groups?.bound)) return null;
  if (/\d\s*-\s*\d/.test(rest.slice(values[0]?.index))) return null;
  const directions = directionsOf(values.length, direction, options.columns, /\bnotched\b/i.test(row));
  if (directions === null) return null;
  return values.map((value, at) => {
    const scale = unit === "GPa" ? 1000 : 1;
    const pm = value.groups?.pm;
    return {
      property: directions.notched ? (at === 1 ? `${property}_notched` : property) : notchedName(property, row),
      direction: directions.each[at] ?? null,
      value: round(Number(value.groups?.value) * scale),
      plus_minus: pm === undefined ? null : round(Number(pm) * scale),
      unit: unit === "GPa" ? "MPa" : unit,
      standard: methodOf(row, method),
      conditioning: options.conditioning ?? null,
      source_quote: source,
    };
  });
}

/** The row without what trips the pieces up: footnote marks, odd spellings, decimal commas. */
export function plain(row: string): string {
  return normalize(row)
    .replaceAll("㎡", "m²")
    .replace(/[　-鿿]+/g, " ")
    .replace(/[’`´]/g, "'")
    .replace(/[˚º]\s*C|°\s+C|℃/g, "°C")
    .replace(/(\d)\*+/g, "$1")
    .replace(/\(\d\)/g, " ")
    .replace(/(\d),(\d{1,2})(?!\d)/g, "$1.$2")
    .replace(/(\d),(\d{3})(?!\d)/g, "$1$2");
}

function blank(row: string, span: { start: number; end: number }): string {
  return row.slice(0, span.start) + " ".repeat(span.end - span.start) + row.slice(span.end);
}

function pieces(row: string, pattern: RegExp): Piece[] {
  return [...row.matchAll(pattern)].map((match) => ({
    start: match.index ?? 0,
    end: (match.index ?? 0) + match[0].length,
    text: match[0],
  }));
}

function directionOf(row: string): "XY" | "Z" | null {
  if (/\(X-?Y\)|\bX-Y\b/.test(row)) return "XY";
  // Makers write the upright specimen as Z, X-Z or Z-X: loaded across its layers.
  if (/\((?:Z|X-?Z|Z-?X)\)|\b(?:X-Z|Z-X)\b/.test(row)) return "Z";
  return null;
}

/** Heat deflection at 0.45 MPa or 1.8 MPa, as the Open Filament Database names them. */
function loadOf(row: string): { property: string; piece: Piece } | null {
  const loads = pieces(row, /(\d+(?:\.\d+)?)\s*MPa|HDT\s*\/\s*[AB]\b|method\s*[AB]\b/gi);
  if (loads.length !== 1 || loads[0] === undefined) return null;
  const load = loads[0];
  const low = /^0\.4[56]|[/\s]B$/i.test(load.text);
  const high = /^1\.8|[/\s]A$/i.test(load.text);
  if (low === high) return null;
  return { property: low ? "heat_deflection_045" : "heat_deflection_18", piece: load };
}

/**
 * Each value's direction and whether the second is notched: one value takes the row's direction;
 * two values are a table's columns, or an impact row giving unnotched then notched.
 */
function directionsOf(
  count: number,
  direction: "XY" | "Z" | null,
  columns: ("XY" | "Z")[] | undefined,
  notched: boolean,
): { each: ("XY" | "Z" | null)[]; notched: boolean } | null {
  if (count === 1) return { each: [direction], notched: false };
  if (columns?.length === count && direction === null) return { each: columns, notched: false };
  if (count === 2 && notched) return { each: [direction, direction], notched: true };
  return null;
}

function notchedName(property: string, row: string): string {
  const impact = property === "impact_strength" || property === "izod_impact_strength";
  return impact && /(?<!un)notched/i.test(row) && !/unnotched/i.test(row) ? `${property}_notched` : property;
}

/** The test method as the row writes it: neighbouring pieces kept together, others joined. */
function methodOf(row: string, method: Piece[]): string | null {
  if (method.length === 0) return null;
  const sorted = [...method].sort((a, b) => a.start - b.start);
  const parts: string[] = [];
  let open: Piece | undefined;
  for (const piece of sorted) {
    if (open && /^[\s,;()]*$/.test(row.slice(open.end, piece.start))) {
      open = { start: open.start, end: piece.end, text: row.slice(open.start, piece.end) };
    } else {
      if (open) parts.push(open.text);
      open = piece;
    }
  }
  if (open) parts.push(open.text);
  return parts.map((part) => part.replace(/[\s,;(]+$/, "").replace(/^[\s,;)]+/, "")).join(", ");
}

const round = (value: number) => Math.round(value * 1e6) / 1e6;
