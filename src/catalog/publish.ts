// Writes the published catalog from the reference dataset: JSONL of JSON-LD records.
//
//   bun src/catalog/publish.ts <out-dir> <version>
//
//   manifest.json       the version and each file's sha256
//   index.jsonl         one line per color, enough to match a spool
//   brands/<id>.jsonl   each brand's filaments, with their data sheets

import { createHash } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { open, rows } from "./db";

const CONTEXT = "https://github.com/burdick-dev/filament-datasheets/context.jsonld";

const [out, version] = process.argv.slice(2);
if (!out || !version) {
  console.error("usage: bun src/catalog/publish.ts <out-dir> <version>");
  process.exit(2);
}
const db = open();
const files: Record<string, string> = {};
const write = (name: string, lines: unknown[]) => {
  const text = lines.map((l) => JSON.stringify(l)).join("\n") + (lines.length ? "\n" : "");
  mkdirSync(join(out, name, ".."), { recursive: true });
  writeFileSync(join(out, name), text);
  files[name] = createHash("sha256").update(text).digest("hex");
};

const index = rows(
  db,
  `select c.id, c.name, c.hex, c.missing_from_ofdb_since, f.id filament, f.name filament_name, f.material, b.id brand, b.name brand_name
     from colors c join filaments f on f.id = c.filament_id join brands b on b.id = f.brand_id order by c.id`,
).map((r) => ({
  "@context": CONTEXT,
  "@id": `color:${r.id}`,
  "@type": "FilamentColor",
  brand: r.brand_name,
  material: r.material,
  filament: `filament:${r.filament}`,
  filamentName: r.filament_name,
  name: r.name,
  hex: r.hex,
}));
write("index.jsonl", index);

const sheets = new Map<string, unknown[]>();
for (const r of rows(db, "select filament_id, record from sheet_reads")) {
  sheets.set(String(r.filament_id), [...(sheets.get(String(r.filament_id)) ?? []), JSON.parse(String(r.record))]);
}
for (const b of rows(db, "select id from brands order by id")) {
  const lines = rows(db, "select id, name, material from filaments where brand_id = ? order by id", String(b.id)).map(
    (f) => ({
      "@context": CONTEXT,
      "@id": `filament:${f.id}`,
      "@type": "Filament",
      name: f.name,
      material: f.material,
      dataSheets: sheets.get(String(f.id)) ?? [],
    }),
  );
  write(`brands/${b.id}.jsonl`, lines);
}
writeFileSync(join(out, "manifest.json"), `${JSON.stringify({ version, license: "MIT", files }, null, 2)}\n`);
console.log(`${Object.keys(files).length} files`);
