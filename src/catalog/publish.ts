// Writes the published catalog from the reference dataset.
//
//   bun src/catalog/publish.ts <out-dir> <version>
//
//   catalog.sqlite.gz      a plain SQLite copy of the catalog, without Dolt history; Prism3D reads this
//   index.jsonl.gz         one JSON-LD line per color, enough to match a spool
//   brands/<id>.jsonl.gz   each brand's filaments as JSON-LD lines, with their data sheets
//   manifest.json          the version and each file's sha256, as published

import { Database } from "bun:sqlite";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";
import type { DatabaseSync } from "@dolthub/doltlite";
import { openExisting, requireClean, rows } from "./db";

const CONTEXT = "https://github.com/burdick-dev/prism3d-filament-catalog/context.jsonld";

/** Copies every table of the catalog into a plain SQLite file at `path`. */
export function plainCopy(db: DatabaseSync, path: string): void {
  rmSync(path, { force: true });
  const copy = new Database(path);
  copy.exec("begin");
  for (const table of rows(db, "select name, sql from sqlite_master where type = 'table' order by name")) {
    const name = String(table.name);
    copy.exec(String(table.sql));
    const all = rows(db, `select * from "${name}"`);
    if (all.length === 0) continue;
    const columns = Object.keys(all[0] ?? {});
    const insert = copy.prepare(
      `insert into "${name}" (${columns.map((c) => `"${c}"`).join(", ")}) values (${columns.map(() => "?").join(", ")})`,
    );
    for (const row of all) insert.run(...(columns.map((c) => row[c]) as (string | number | null)[]));
  }
  copy.exec("commit");
  copy.exec("vacuum");
  copy.close();
}

if (import.meta.main) publish();

function publish(): void {
  const [out, version] = process.argv.slice(2);
  if (!out || !version) {
    console.error("usage: bun src/catalog/publish.ts <out-dir> <version>");
    process.exit(2);
  }
  const db = openExisting();
  requireClean(db);
  const files: Record<string, string> = {};
  const put = (name: string, bytes: Uint8Array) => {
    const gz = gzipSync(bytes, { level: 9 });
    mkdirSync(join(out, name, ".."), { recursive: true });
    writeFileSync(join(out, `${name}.gz`), gz);
    files[`${name}.gz`] = createHash("sha256").update(gz).digest("hex");
  };
  const write = (name: string, lines: unknown[]) =>
    put(name, Buffer.from(lines.map((l) => JSON.stringify(l)).join("\n") + (lines.length ? "\n" : "")));

  const sqlite = join(out, "catalog.sqlite");
  mkdirSync(out, { recursive: true });
  plainCopy(db, sqlite);
  put("catalog.sqlite", readFileSync(sqlite));
  rmSync(sqlite);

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
}
