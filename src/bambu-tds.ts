// Reads Bambu Lab's newer sheets, titled "TDS of Bambu …" (PETG Matte, PLA Pure). Their settings
// read as lines, like the older template's, but their results tables read column by column and
// share their lines with charts, so they are rebuilt from where their text sits (src/layout.ts).
// A note beside the mechanical table says how the test pieces were printed.

import { keep, setting, settingLabels } from "./bambu";
import { type Item, tableRows } from "./layout";
import type { Reading, Specimen } from "./record";
import { readRow } from "./rows";
import { keepPrinted } from "./specimens";
import { normalize, rowsOf } from "./text";

/** A results table's header: label, test method, value. */
const header = [/^Subjects$/, /^Testing Methods$/, /^Data$/];

/** The sheet as read from the PDF, or `null` when it is not this template. */
export function readBambuTds(text: string, items: Item[]): Reading | null {
  const lines = normalize(text)
    .split("\n")
    .map((line) => line.trim());
  const title = lines[0]?.match(/^TDS of Bambu (.+)$/)?.[1];
  if (title === undefined) return null;
  const reading: Reading = {
    title,
    version: lines[1]?.match(/^V\d+(\.\d+)?$/)?.[0] ?? null,
    density: null,
    nozzle: null,
    bed: null,
    chamber: null,
    drying: null,
    fan: null,
    print_speed: null,
    min_nozzle: null,
    specimen: specimenOf(lines),
    measurements: [],
    unparsed: [],
    excluded: [],
  };
  const from = lines.indexOf("Recommended Printing Settings");
  const to = lines.indexOf("Physical Properties");
  if (from >= 0 && to > from) for (const row of rowsOf(lines.slice(from + 1, to), settingLabels)) setting(reading, row);
  const seen = new Set<string>();
  for (const cells of tableRows(items, header)) {
    // Each piece of text is its own cell in the quote, so every one can be found in the sheet.
    const quote = cells.map((cell) => normalize(cell)).join(" | ");
    const taken = readRow(cells.map((cell) => normalize(cell)).join(" "));
    if (taken === "skip") continue;
    if (taken === null) {
      reading.unparsed.push(quote);
      continue;
    }
    for (const result of taken) keep(reading, { ...result, source_quote: quote }, seen);
  }
  keepPrinted(reading);
  return reading;
}

/**
 * The note on how the test pieces were made, when it says they were printed: from "Note The
 * consumables used" to its line giving the infill.
 */
function specimenOf(lines: string[]): Specimen | null {
  const at = lines.findIndex((line) => /^Note The consumables used/.test(line));
  if (at < 0) return null;
  const end = lines.findIndex((line, index) => index >= at && /rate at \d+%/.test(line));
  const note = lines.slice(at, end < 0 ? at + 1 : end + 1);
  if (!note.some((line) => /printing speed|nozzle temperature set/i.test(line))) return null;
  return { process: "printed", source_quote: note.join("; ") };
}
