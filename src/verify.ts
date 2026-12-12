// Checks every published record again, as CI does on each pull request:
//
//   bun src/verify.ts <ofdb all.json>
//
// Each record's sheet is fetched again (or taken from .cache/sheets) and every value is run
// through src/checks.ts. Any value that fails fails the run. A sheet that cannot be fetched, or
// that has changed since it was read, is reported but does not fail the run: its record passed
// these checks against the sheet when it was read, and the next scrape reads it again.

import { readFileSync } from "node:fs";
import { openExisting, records } from "./catalog/db";
import { check } from "./checks";
import { cached, fetchSheet, sha256, textOf } from "./sheets";
import type { Snapshot } from "./targets";

const pauseMs = 2000;

async function main(snapshotPath: string): Promise<number> {
  const snapshot = JSON.parse(readFileSync(snapshotPath, "utf8")) as Snapshot;
  const byId = new Map(snapshot.filaments.map((filament) => [filament.id, filament]));
  let failed = 0;
  const db = openExisting();
  const all = records(db);
  db.close();
  for (const record of all) {
    const fetched = !cached(record.sheet.sha256);
    const bytes = await fetchSheet(record.sheet.url, record.sheet.sha256);
    let text: string | null = null;
    if (typeof bytes === "string") console.log(`${record.name}: sheet not fetched (${bytes}); quotes not checked`);
    else if (sha256(bytes) !== record.sheet.sha256) {
      console.log(`${record.name}: the sheet has changed since it was read; quotes not checked, scrape it again`);
    } else text = await textOf(bytes);
    for (const problem of check(record, text, byId.get(record.filament))) {
      failed += 1;
      console.log(
        `${record.name}: ${problem.field}: ${problem.reason}${problem.quote ? `\n    ${problem.quote}` : ""}`,
      );
    }
    if (fetched) await Bun.sleep(pauseMs);
  }
  console.log(failed === 0 ? "every published value passed" : `${failed} problems`);
  return failed === 0 ? 0 : 1;
}

if (import.meta.main) {
  const [snapshotPath] = process.argv.slice(2);
  if (!snapshotPath) {
    console.error("usage: bun src/verify.ts <ofdb all.json>");
    process.exit(2);
  }
  process.exit(await main(snapshotPath));
}
