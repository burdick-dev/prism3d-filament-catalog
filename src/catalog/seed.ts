// Adds the data sheets' records to the reference dataset. Run once to move data/*.json in.
//
//   bun src/catalog/seed.ts

import { readdirSync, readFileSync } from "node:fs";
import type { DatasheetRecord } from "../record";
import { commit, open } from "./db";

const db = open();
db.exec("begin");
const read = db.prepare("insert or replace into sheet_reads values (?, ?, ?, ?)");
for (const name of readdirSync("data").filter((n) => n.endsWith(".json"))) {
  for (const r of JSON.parse(readFileSync(`data/${name}`, "utf8")) as DatasheetRecord[]) {
    read.run(r.filament, r.sheet.sha256, r.sheet.url, JSON.stringify(r));
  }
}
db.exec("commit");
console.log(commit(db, "Add the data sheets' records") ?? "nothing changed");
db.close();
