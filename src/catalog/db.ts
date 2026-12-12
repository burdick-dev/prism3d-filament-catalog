// The catalog's reference dataset: a DoltLite file, committed in the repository. Every change to
// it is a Dolt commit, so its history answers what we knew and when.

import { DatabaseSync } from "@dolthub/doltlite";
import type { DatasheetRecord } from "../record";

export const PATH = "catalog.db";

const SCHEMA = `
create table if not exists brands (id text primary key, name text not null);
create table if not exists filaments (
  id text primary key, brand_id text not null, name text not null, material text);
create table if not exists colors (
  id text primary key, filament_id text not null, name text, hex text,
  -- The day a source stopped listing this color. It stays in the catalog.
  missing_from_ofdb_since text);
create table if not exists sheet_reads (
  filament_id text not null, sha256 text not null, url text not null, record text not null,
  primary key (filament_id, sha256));
-- When each source was last checked, so a run can tell what is stale.
create table if not exists checks (source text primary key, checked_at text not null);
`;

export function open(path = PATH): DatabaseSync {
  const db = new DatabaseSync(path);
  db.exec(SCHEMA);
  db.exec("select dolt_config('user.name', 'filament-catalog')");
  db.exec("select dolt_config('user.email', 'filament-catalog@users.noreply.github.com')");
  return db;
}

/** Commits everything changed, and returns the commit, or null when nothing changed. */
export function commit(db: DatabaseSync, message: string): string | null {
  if (db.doltStatus().length === 0) return null;
  db.exec("select dolt_add('-A')");
  const hash = db.doltCommit(message);
  db.exec("vacuum");
  return hash;
}

type Row = Record<string, unknown>;

/** The rows a query returns, as objects keyed by column. */
export function rows(db: DatabaseSync, sql: string, ...args: (string | number | null)[]): Row[] {
  return db.prepare(sql).all(...args) as Row[];
}

/** Every data sheet record, one per filament, ordered by name. */
export function records(db: DatabaseSync): DatasheetRecord[] {
  return rows(db, "select record from sheet_reads")
    .map((row) => JSON.parse(String(row.record)) as DatasheetRecord)
    .sort((a, b) => a.name.localeCompare(b.name) || a.filament.localeCompare(b.filament));
}

/** Puts a filament's record from a sheet just read in place of any it had. */
export function putRecord(db: DatabaseSync, record: DatasheetRecord): void {
  db.prepare("delete from sheet_reads where filament_id = ?").run(record.filament);
  db.prepare("insert into sheet_reads values (?, ?, ?, ?)").run(
    record.filament,
    record.sheet.sha256,
    record.sheet.url,
    JSON.stringify(record),
  );
}
