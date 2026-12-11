// Reads one brand's technical data sheets into data/<brand>.json.
//
//   bun src/scrape.ts <ofdb all.json> [brand]
//
// The sheets come from the links in the Open Filament Database snapshot given. They are fetched
// one at a time, with a pause between them. Run it by hand and review the diff before committing:
// every record is checked by a person before it is published.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { extractText, getDocumentProxy } from "unpdf";
import { readBambu } from "./bambu";
import type { DatasheetRecord, Reading } from "./record";
import { join, type Snapshot, sameProduct, type Target, targets } from "./targets";

/** The reader for each brand's sheets. */
const adapters: Record<string, (text: string) => Reading | null> = {
  "Bambu Lab": readBambu,
};

const pauseMs = 2000;
const userAgent = "filament-datasheets (+https://github.com/burdick-dev/filament-datasheets)";

export const slug = (brand: string) => brand.toLowerCase().replace(/[^a-z0-9]+/g, "-");

async function main(snapshotPath: string, brand: string) {
  const read = adapters[brand];
  if (!read) throw new Error(`no reader for ${brand}; known: ${Object.keys(adapters).join(", ")}`);
  const snapshot = JSON.parse(readFileSync(snapshotPath, "utf8")) as Snapshot;
  const out = `data/${slug(brand)}.json`;
  const kept: DatasheetRecord[] = existsSync(out) ? JSON.parse(readFileSync(out, "utf8")) : [];
  const records: DatasheetRecord[] = [];
  for (const target of targets(snapshot, brand)) {
    const result = await scrape(target, read).catch((error: Error) => `failed: ${error.message}`);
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
async function scrape(target: Target, read: (text: string) => Reading | null): Promise<DatasheetRecord | string> {
  const response = await fetch(target.url, { headers: { "user-agent": userAgent } });
  if (!response.ok) return `HTTP ${response.status}`;
  const bytes = new Uint8Array(await response.arrayBuffer());
  const pdf = await getDocumentProxy(bytes);
  const { text } = await extractText(pdf, { mergePages: true });
  const reading = read(text);
  if (reading === null) return "not a template this reader knows; held back";
  if (!sameProduct(target.name, reading.title, target.brand)) {
    return `the sheet is for "${reading.title}"; held back`;
  }
  const { title, version, ...values } = reading;
  return {
    filament: target.filament,
    brand: target.brand,
    name: target.name,
    sheet: {
      url: target.url,
      title,
      version,
      sha256: new Bun.CryptoHasher("sha256").update(bytes).digest("hex"),
      retrieved: new Date().toISOString().slice(0, 10),
    },
    ...values,
  };
}

if (import.meta.main) {
  const [snapshotPath, brand = "Bambu Lab"] = process.argv.slice(2);
  if (!snapshotPath) {
    console.error("usage: bun src/scrape.ts <ofdb all.json> [brand]");
    process.exit(2);
  }
  await main(snapshotPath, brand);
}
