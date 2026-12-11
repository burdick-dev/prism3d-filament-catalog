// Gathers every brand's records into the one file Prism3D reads.
//
//   bun src/gather.ts <out.json> [version]
//
// The version defaults to today, YYYY.MM.DD.

import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { DatasheetRecord } from "./record";

export type Published = { version: string; license: string; records: DatasheetRecord[] };

/** Every record under `dir`, file by file in name order, so a build is repeatable. */
export function gather(dir: string, version: string): Published {
  const records = readdirSync(dir)
    .filter((name) => name.endsWith(".json"))
    .sort()
    .flatMap((name) => JSON.parse(readFileSync(join(dir, name), "utf8")) as DatasheetRecord[]);
  const seen = new Set<string>();
  for (const record of records) {
    if (seen.has(record.filament)) throw new Error(`${record.filament} has two records`);
    seen.add(record.filament);
  }
  return { version, license: "MIT", records };
}

if (import.meta.main) {
  const [out, version = new Date().toISOString().slice(0, 10).replaceAll("-", ".")] = process.argv.slice(2);
  if (!out) {
    console.error("usage: bun src/gather.ts <out.json> [version]");
    process.exit(2);
  }
  writeFileSync(out, `${JSON.stringify(gather("data", version))}\n`);
}
