// Compares a change to the reference dataset with the one it is based on, and fails when the
// change loses what the catalog must keep.
//
//   bun src/catalog/guard.ts <base.db> [summary.md]
//
// The change must descend from the base's Dolt commit, no color, filament or brand may
// disappear, and no filament may lose its data sheet record. Writes a summary of what changed.

import { appendFileSync } from "node:fs";
import { DatabaseSync } from "@dolthub/doltlite";
import { PATH, rows } from "./db";

const [basePath, summary] = process.argv.slice(2);
if (!basePath) {
  console.error("usage: bun src/catalog/guard.ts <base.db> [summary.md]");
  process.exit(2);
}
const baseDb = new DatabaseSync(basePath);
const base = String(rows(baseDb, "select commit_hash from dolt_log limit 1")[0]?.commit_hash);
const db = new DatabaseSync(PATH);
const q = (sql: string, ...args: string[]) => rows(db, sql, ...args);

const failures: string[] = [];
if (q("select 1 from dolt_log where commit_hash = ?", base).length === 0) {
  console.error(`the change does not descend from the base's Dolt commit ${base}`);
  process.exit(1);
}
const lines = [
  `Changes since ${base.slice(0, 12)}:`,
  "",
  "| Table | Added | Modified | Removed |",
  "|---|---|---|---|",
];
for (const s of q("select * from dolt_diff_stat(?, 'HEAD')", base)) {
  lines.push(`| ${s.table_name} | ${s.rows_added} | ${s.rows_modified} | ${s.rows_deleted} |`);
  if (["brands", "filaments", "colors"].includes(String(s.table_name)) && Number(s.rows_deleted) > 0) {
    failures.push(`${s.rows_deleted} rows removed from ${s.table_name}`);
  }
}
// A sheet read again replaces its row, so a removed row is a loss only when its filament has none left.
const held = new Set(rows(db, "select filament_id from sheet_reads").map((r) => String(r.filament_id)));
const lost = rows(baseDb, "select filament_id from sheet_reads")
  .map((r) => String(r.filament_id))
  .filter((id) => !held.has(id));
if (lost.length > 0) failures.push(`data sheet records removed for ${lost.join(", ")}`);
lines.push("", failures.length ? failures.map((f) => `- ❌ ${f}`).join("\n") : "All guards pass.");
const text = `${lines.join("\n")}\n`;
console.log(text);
if (summary) appendFileSync(summary, text);
process.exit(failures.length ? 1 : 0);
