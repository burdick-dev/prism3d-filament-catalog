// Reads one brand's technical data sheets into data/<brand>.json.
//
//   bun src/scrape.ts <ofdb all.json> [brand]
//
// The sheets come from the links in the Open Filament Database snapshot given, and, for filaments
// it links none for, from targets/<brand>.json. They are fetched
// one at a time, with a pause between them. Every value passes the checks in src/checks.ts before
// it is written; one that fails is held back under `unparsed`, with why.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { readBambu } from "./bambu";
import { readBambuTds } from "./bambu-tds";
import { check, holdBack, type OfdbFilament } from "./checks";
import { readFiberlogy } from "./fiberlogy";
import { type Item, itemsOf } from "./layout";
import type { DatasheetRecord, Reading } from "./record";
import { fetchSheet, sha256, textOf } from "./sheets";
import { type Found, forFilament, join, type Snapshot, type Target, targets } from "./targets";

/** The reader for each brand's sheets. */
const adapters: Record<string, (text: string, items: Item[]) => Reading | null> = {
  "Bambu Lab": (text, items) => readBambu(text) ?? readBambuTds(text, items),
  Fiberlogy: readFiberlogy,
};

const pauseMs = 2000;

export const slug = (brand: string) => brand.toLowerCase().replace(/[^a-z0-9]+/g, "-");

async function main(snapshotPath: string, brand: string) {
  const read = adapters[brand];
  if (!read) throw new Error(`no reader for ${brand}; known: ${Object.keys(adapters).join(", ")}`);
  const snapshot = JSON.parse(readFileSync(snapshotPath, "utf8")) as Snapshot;
  const out = `data/${slug(brand)}.json`;
  const kept: DatasheetRecord[] = existsSync(out) ? JSON.parse(readFileSync(out, "utf8")) : [];
  const records: DatasheetRecord[] = [];
  const foundPath = `targets/${slug(brand)}.json`;
  const found: Found[] = existsSync(foundPath) ? JSON.parse(readFileSync(foundPath, "utf8")) : [];
  for (const target of targets(snapshot, brand, found)) {
    const ofdb = snapshot.filaments.find((filament) => filament.id === target.filament);
    const result = await scrape(target, read, ofdb).catch((error: Error) => `failed: ${error.message}`);
    if (typeof result === "string") console.log(`${target.name}: ${result}`);
    else {
      records.push(result);
      const notes = result.unparsed.map((row) => `\n    check: ${row}`).join("");
      console.log(`${target.name}: ${result.measurements.length} results${notes}`);
    }
    await Bun.sleep(pauseMs);
  }
  writeFileSync(out, `${JSON.stringify(join(kept, records), null, 2)}\n`);
  console.log(`wrote ${out}`);
}

/** One sheet, or why it was not taken. */
async function scrape(
  target: Target,
  read: (text: string, items: Item[]) => Reading | null,
  ofdb: OfdbFilament | undefined,
): Promise<DatasheetRecord | string> {
  const bytes = await fetchSheet(target.url);
  if (typeof bytes === "string") return bytes;
  const text = await textOf(bytes);
  const reading = read(text, await itemsOf(bytes));
  if (reading === null) return "not a template this reader knows; held back";
  if (!forFilament(target, reading.title)) {
    return `the sheet is for "${reading.title}"; held back`;
  }
  const { title, version, ...values } = reading;
  const record: DatasheetRecord = {
    filament: target.filament,
    brand: target.brand,
    name: target.name,
    sheet: { url: target.url, title, version, sha256: sha256(bytes), retrieved: new Date().toISOString().slice(0, 10) },
    ...values,
  };
  return holdBack(record, check(record, text, ofdb));
}

if (import.meta.main) {
  const [snapshotPath, brand = "Bambu Lab"] = process.argv.slice(2);
  if (!snapshotPath) {
    console.error("usage: bun src/scrape.ts <ofdb all.json> [brand]");
    process.exit(2);
  }
  await main(snapshotPath, brand);
}
