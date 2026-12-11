// Only results measured on printed test pieces are kept. A result that depends on how its test
// piece was made, from a sheet that does not say the pieces were printed, is left out and listed.

import type { Reading } from "./record";
import { needsPrintedSpecimen } from "./vocabulary";

/** Moves every result that needs printed test pieces to `excluded`, unless the sheet says so. */
export function keepPrinted(reading: Pick<Reading, "specimen" | "measurements" | "excluded">): void {
  if (reading.specimen?.process === "printed") return;
  const kept = [];
  for (const result of reading.measurements) {
    if (!needsPrintedSpecimen(result.property)) kept.push(result);
    else if (!reading.excluded.includes(result.source_quote)) reading.excluded.push(result.source_quote);
  }
  reading.measurements = kept;
}
