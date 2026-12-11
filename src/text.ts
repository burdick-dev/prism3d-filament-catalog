// Helpers for tables that a PDF's text layer has flattened to lines.

import type { Range } from "./record";

/** The lines under each "• Heading", by heading. */
export function sections(lines: string[]): Map<string, string[]> {
  const found = new Map<string, string[]>();
  let current: string[] | null = null;
  for (const line of lines) {
    const heading = line.match(/^•\s*(.+?)\s*$/);
    if (heading?.[1]) {
      current = [];
      found.set(heading[1], current);
    } else if (current) {
      current.push(line.trim());
    }
  }
  return found;
}

/**
 * The table's rows: a line matching one of `labels` starts a row, and every other line continues
 * the row above, because the PDF wraps a long cell onto its own line. Lines before the first
 * label are left out.
 */
export function rowsOf(lines: string[], labels: RegExp[]): string[] {
  const rows: string[] = [];
  for (const line of lines) {
    if (line === "") continue;
    if (labels.some((label) => label.test(line))) rows.push(line);
    else if (rows.length) rows[rows.length - 1] += ` ${line}`;
  }
  return rows;
}

const number = String.raw`(\d+(?:\.\d+)?)`;

/**
 * The first range in a row: "240 - 270 °C" is both ends, "< 300 mm/s" only the highest, and
 * "140 mm/s" one value for both. `null` when the row has no number, such as "Turn on".
 */
export function range(row: string): Range | null {
  const match = row.match(new RegExp(String.raw`(<|>|≤|≥)?\s*${number}(?:\s*[-~]\s*${number})?`));
  if (!match?.[2]) return null;
  const low = Number(match[2]);
  const high = match[3] === undefined ? null : Number(match[3]);
  switch (match[1]) {
    case "<":
    case "≤":
      return { min: null, max: low };
    case ">":
    case "≥":
      return { min: low, max: null };
    default:
      return { min: low, max: high ?? low };
  }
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
