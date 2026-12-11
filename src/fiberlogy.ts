// Reads Fiberlogy's technical data sheets. The first page gives the print settings and the
// general results, which do not say how their test pieces were made. Newer sheets add a page
// headed "3D printed", with results from printed pieces and the "Sample Printing Specifications"
// they were printed with. Only that page's results that depend on a test piece are kept; the
// first page's are excluded, and its properties of the plastic itself, such as density, are kept.
//
// Some sheets are images with no text layer; those are not this reader's.

import type { Measurement, Reading, Specimen } from "./record";
import { readRow } from "./rows";
import { normalize, range } from "./text";
import { needsPrintedSpecimen, termOf } from "./vocabulary";

/** Lines that are part of no row: table headings, the page header and the printed page's title. */
const furniture = /^(Method Unit Typical Value|T\s?ECHNICAL DATA SHEET|FIBERLOGY\b|3D printed$|Fiberlab S\.A\.)/;
/** Lines that end a table. */
const tableEnd = /^(The information set forth|Sample Printing Specifications|Last update)/;

/** The sheet's text as read from the PDF, or `null` when it is not Fiberlogy's template. */
export function readFiberlogy(text: string): Reading | null {
  const lines = normalize(text)
    .split("\n")
    .map((line) => line.trim());
  const trade = lines.find((line) => /^TRADE NAME:\s*Fiberlogy\b/i.test(line));
  if (trade === undefined || !lines.some((line) => /Properties\s+Test/.test(line))) return null;
  const printedAt = lines.indexOf("3D printed");
  const general = printedAt < 0 ? lines : lines.slice(0, printedAt);
  const printed = printedAt < 0 ? [] : lines.slice(printedAt);
  const specimen = specimenOf(printed);
  const reading: Reading = {
    title: trade.replace(/^TRADE NAME:\s*/i, ""),
    version: lines.find((line) => /^Last update:/.test(line))?.replace(/^Last update:\s*/, "") ?? null,
    density: null,
    nozzle: setting(general, /^Print Temperature:/),
    bed: setting(general, /^Bed Temperature:/),
    chamber: null,
    drying: null,
    fan: null,
    print_speed: null,
    min_nozzle: null,
    specimen,
    measurements: [],
    unparsed: [],
    excluded: [],
  };
  const seen = new Set<string>();
  for (const row of rowsOf(general)) {
    const taken = readRow(row);
    if (taken === "skip") continue;
    const property = termOf(row)?.term.property ?? "";
    // A result that depends on its test piece is not kept from this page, read or not.
    if (needsPrintedSpecimen(property)) {
      reading.excluded.push(row);
      continue;
    }
    if (taken === null) reading.unparsed.push(row);
    else for (const result of taken) keep(reading, result, seen);
  }
  for (const row of specimen === null ? [] : rowsOf(printed)) {
    const taken = readRow(row);
    if (taken === "skip") continue;
    if (taken === null) reading.unparsed.push(row);
    else for (const result of taken) keep(reading, result, seen);
  }
  return reading;
}

/**
 * A setting such as "Print Temperature: 230 °C - 26 0 °C", read without its units. The PDF
 * sometimes splits a number's digits with a space; a setting's numbers are always apart by a unit
 * or a dash, so digits apart by only a space are one number.
 */
function setting(lines: string[], label: RegExp) {
  const line = lines.find((candidate) => label.test(candidate));
  if (line === undefined) return null;
  return range(
    line
      .replace(label, "")
      .replaceAll("°C", "")
      .replace(/(\d) (?=\d)/g, "$1"),
  );
}

/** The printed page's "Sample Printing Specifications", which say its pieces were printed. */
function specimenOf(printed: string[]): Specimen | null {
  const at = printed.findIndex((line) => line === "Sample Printing Specifications");
  if (printed.length === 0 || at < 0) return null;
  const until = printed.findIndex((line, index) => index > at && /^Last update/.test(line));
  const table = printed.slice(at, until < 0 ? at + 8 : until).filter((line) => line !== "");
  return { process: "printed", source_quote: ["3D printed", ...table].join("; ") };
}

/**
 * The rows of every results table in `lines`: a line naming a result starts a row, and any other
 * line continues it, as the PDF wraps a cell such as "ISO 306 / A 120 °C 110".
 */
function rowsOf(lines: string[]): string[] {
  const rows: string[] = [];
  let inTable = false;
  for (const line of lines) {
    if (/Properties\s+Test/.test(line)) inTable = true;
    else if (tableEnd.test(line)) inTable = false;
    else if (inTable && line !== "" && !furniture.test(line)) {
      if (termOf(line) !== undefined || rows.length === 0) rows.push(line);
      else rows[rows.length - 1] += ` ${line}`;
    }
  }
  return rows;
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
