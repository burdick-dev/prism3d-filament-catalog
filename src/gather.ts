// Gathers the data sheets' records from catalog.db into the one file Prism3D reads.
//
//   bun src/gather.ts <out.json> [version]
//
// The version defaults to today, YYYY.MM.DD.

import { writeFileSync } from "node:fs";
import { openExisting, records, requireClean } from "./catalog/db";
import type { DatasheetRecord } from "./record";

export type Published = { version: string; license: string; records: DatasheetRecord[] };

/** Every record in the catalog at `path`, ordered by name, so a build is repeatable. */
export function gather(version: string, path?: string): Published {
  const db = openExisting(path);
  requireClean(db);
  const all = records(db);
  db.close();
  return { version, license: "MIT", records: all };
}

if (import.meta.main) {
  const [out, version = new Date().toISOString().slice(0, 10).replaceAll("-", ".")] = process.argv.slice(2);
  if (!out) {
    console.error("usage: bun src/gather.ts <out.json> [version]");
    process.exit(2);
  }
  writeFileSync(out, `${JSON.stringify(gather(version))}\n`);
}
