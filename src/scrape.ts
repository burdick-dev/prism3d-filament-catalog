// Reads one brand's technical data sheets into catalog.db, as one Dolt commit.
//
//   bun src/scrape.ts <ofdb all.json> [brand]
//
// The sheets come from the links in the Open Filament Database snapshot given, and, for filaments
// it links none for, from targets/<brand>.json. They are fetched
// one at a time, with a pause between them. Every value passes the checks in src/checks.ts before
// it is written; one that fails is held back under `unparsed`, with why.

import { existsSync, readFileSync } from "node:fs";
import { readBambu } from "./bambu";
import { readBambuTds } from "./bambu-tds";
import { commit, holdRun, open, putRecord, requireClean } from "./catalog/db";
import { check, holdBack, type OfdbFilament } from "./checks";
import { readFiberlogy } from "./fiberlogy";
import { type Item, itemsOf } from "./layout";
import type { DatasheetRecord, Reading } from "./record";
import { fetchSheet, sha256, textOf } from "./sheets";
import { type Found, forFilament, type Snapshot, type Target, targets } from "./targets";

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
  const release = holdRun();
  try {
    await scrapeHeld(snapshot, brand, read);
  } finally {
    release();
  }
}

async function scrapeHeld(snapshot: Snapshot, brand: string, read: Reader) {
  const db = open();
  requireClean(db);
  const foundPath = `targets/${slug(brand)}.json`;
  const found: Found[] = existsSync(foundPath) ? JSON.parse(readFileSync(foundPath, "utf8")) : [];
  for (const target of targets(snapshot, brand, found)) {
    const ofdb = snapshot.filaments.find((filament) => filament.id === target.filament);
    const result = await scrape(target, read, ofdb).catch((error: Error) => `failed: ${error.message}`);
    if (typeof result === "string") console.log(`${target.name}: ${result}`);
    else {
      try {
        putRecord(db, result);
        const notes = result.unparsed.map((row) => `\n    check: ${row}`).join("");
        console.log(`${target.name}: ${result.measurements.length} results${notes}`);
      } catch (error) {
        console.log(`${target.name}: refused: ${(error as Error).message}`);
      }
    }
    await Bun.sleep(pauseMs);
  }
  const hash = commit(db, `Read ${brand}'s data sheets on ${new Date().toISOString().slice(0, 10)}`);
  db.close();
  console.log(hash ? `committed ${hash}` : "nothing changed");
}

type Reader = (text: string, items: Item[]) => Reading | null;

/** One sheet, or why it was not taken. */
async function scrape(target: Target, read: Reader, ofdb: OfdbFilament | undefined): Promise<DatasheetRecord | string> {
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
