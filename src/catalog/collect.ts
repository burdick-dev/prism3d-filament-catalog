// Collects one source into the reference dataset: the Open Filament Database snapshot.
//
//   bun src/catalog/collect.ts <ofdb.json> [today]
//
// An entry OFDB no longer lists is kept and marked with the day it went missing.

import { readFileSync } from "node:fs";
import { commit, open, rows } from "./db";

type Ofdb = {
  brands: { id: string; name?: string }[];
  filaments: { id: string; brand_id?: string; name?: string; material?: string }[];
  variants: { id: string; filament_id?: string; name?: string; color_hex?: unknown }[];
};

export function collectOfdb(ofdb: Ofdb, today: string, path?: string): string | null {
  const db = open(path);
  db.exec("begin");
  const brand = db.prepare(
    "insert into brands values (?, ?) on conflict (id) do update set name = excluded.name where name <> excluded.name",
  );
  for (const b of ofdb.brands) brand.run(b.id, b.name ?? b.id);
  const filament = db.prepare(
    `insert into filaments values (?, ?, ?, ?) on conflict (id) do update set
       brand_id = excluded.brand_id, name = excluded.name, material = excluded.material
     where (brand_id, name, material) is not (excluded.brand_id, excluded.name, excluded.material)`,
  );
  for (const f of ofdb.filaments) filament.run(f.id, f.brand_id ?? "", f.name ?? "", f.material ?? null);
  const color = db.prepare(
    `insert into colors values (?, ?, ?, ?, null) on conflict (id) do update set
       filament_id = excluded.filament_id, name = excluded.name, hex = excluded.hex, missing_from_ofdb_since = null
     where (filament_id, name, hex, missing_from_ofdb_since) is not (excluded.filament_id, excluded.name, excluded.hex, null)`,
  );
  const listed = new Set<string>();
  for (const v of ofdb.variants) {
    listed.add(v.id);
    const hex = typeof v.color_hex === "string" ? v.color_hex : JSON.stringify(v.color_hex ?? null);
    color.run(v.id, v.filament_id ?? "", v.name ?? null, hex);
  }
  const missing = db.prepare("update colors set missing_from_ofdb_since = ? where id = ?");
  for (const row of rows(db, "select id from colors where missing_from_ofdb_since is null")) {
    const id = String(row.id);
    if (!listed.has(id)) missing.run(today, id);
  }
  db.prepare(
    "insert into checks values ('ofdb', ?) on conflict (source) do update set checked_at = excluded.checked_at",
  ).run(today);
  db.exec("commit");
  const hash = commit(db, `Collect the Open Filament Database on ${today}`);
  db.close();
  return hash;
}

if (import.meta.main) {
  const [file, today = new Date().toISOString().slice(0, 10)] = process.argv.slice(2);
  if (!file) {
    console.error("usage: bun src/catalog/collect.ts <ofdb.json> [today]");
    process.exit(2);
  }
  const hash = collectOfdb(JSON.parse(readFileSync(file, "utf8")), today);
  console.log(hash ? `committed ${hash}` : "nothing changed");
}
