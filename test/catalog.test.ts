import { Database } from "bun:sqlite";
import { expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { collectOfdb } from "../src/catalog/collect";
import { commit, holdRun, open, putRecord, records, rows } from "../src/catalog/db";
import { plainCopy } from "../src/catalog/publish";
import { gather } from "../src/gather";
import type { DatasheetRecord } from "../src/record";

const brands = [{ id: "acme", name: "Acme" }];
const filaments = [{ id: "acme-pla", brand_id: "acme", name: "PLA", material: "PLA" }];
const variants = Array.from({ length: 100 }, (_, i) => ({ id: `c${i}`, filament_id: "acme-pla", name: `Color ${i}` }));
const fresh = () => join(mkdtempSync(join(tmpdir(), "catalog-")), "catalog.db");

test("a color OFDB stops listing stays, marked with the day it went missing", () => {
  const path = fresh();
  collectOfdb({ brands, filaments, variants }, "2026-12-11", path);
  collectOfdb({ brands, filaments, variants: variants.slice(1) }, "2026-12-12", path);
  const db = open(path);
  expect(rows(db, "select missing_from_ofdb_since m from colors where id = 'c0'")).toEqual([{ m: "2026-12-12" }]);
  expect(rows(db, "select count(*) n from colors")).toEqual([{ n: 100 }]);
});

test("a snapshot with no colors is refused, and nothing is committed", () => {
  const path = fresh();
  const first = collectOfdb({ brands, filaments, variants }, "2026-12-11", path);
  expect(() => collectOfdb({ brands, filaments, variants: [] }, "2026-12-12", path)).toThrow(/refusing/);
  const db = open(path);
  expect(rows(db, "select commit_hash from dolt_log limit 1")).toEqual([{ commit_hash: first }]);
  expect(rows(db, "select count(*) n from colors where missing_from_ofdb_since is not null")).toEqual([{ n: 0 }]);
});

test("a snapshot that drops many colors at once is refused", () => {
  const path = fresh();
  const many = Array.from({ length: 3000 }, (_, i) => ({ id: `c${i}`, filament_id: "acme-pla" }));
  collectOfdb({ brands, filaments, variants: many }, "2026-12-11", path);
  expect(() => collectOfdb({ brands, filaments, variants: many.slice(100) }, "2026-12-12", path)).toThrow(/drops 100/);
});

const record = (filament: string, name: string, density: number, sha256 = "0"): DatasheetRecord => ({
  filament,
  brand: "Bambu Lab",
  name,
  sheet: { url: "https://example.com/a.pdf", title: name, version: "V3.0", sha256, retrieved: "2026-12-11" },
  density,
  nozzle: null,
  bed: null,
  chamber: null,
  drying: null,
  fan: null,
  print_speed: null,
  min_nozzle: null,
  specimen: null,
  measurements: [],
  unparsed: [],
  excluded: [],
});

test("a sheet read again replaces its filament's record, and the others stay", () => {
  const path = fresh();
  const db = open(path);
  putRecord(db, record("1", "PLA", 1.2));
  putRecord(db, record("2", "ABS", 1.0));
  putRecord(db, record("2", "ABS", 1.05, "1"));
  expect(records(db).map((r) => [r.name, r.density])).toEqual([
    ["ABS", 1.05],
    ["PLA", 1.2],
  ]);
  db.close();
});

test("a replacement that fails keeps the record it would have replaced", () => {
  const db = open(fresh());
  putRecord(db, record("1", "PLA", 1.2));
  db.exec(
    "create trigger refuse before insert on sheet_reads when new.sha256 = 'bad' begin select raise(abort, 'refused'); end",
  );
  expect(() => putRecord(db, record("1", "PLA", 1.3, "bad"))).toThrow(/refused/);
  expect(records(db).map((r) => r.density)).toEqual([1.2]);
  db.close();
});

test("two records for one filament are refused", () => {
  const db = open(fresh());
  putRecord(db, record("1", "PLA", 1.2));
  db.prepare("insert into sheet_reads values ('1', '1', 'https://example.com/a.pdf', ?)").run(
    JSON.stringify(record("1", "PLA", 1.3, "1")),
  );
  expect(() => records(db)).toThrow(/more than one record for filament 1/);
  db.close();
});

test("a catalog with uncommitted changes is not gathered or collected into", () => {
  const path = fresh();
  collectOfdb({ brands, filaments, variants }, "2026-12-11", path);
  const db = open(path);
  putRecord(db, record("1", "PLA", 1.2));
  db.close();
  expect(() => gather("2026.12.12", path)).toThrow(/uncommitted changes/);
  expect(() => collectOfdb({ brands, filaments, variants }, "2026-12-12", path)).toThrow(/uncommitted changes/);
});

test("a sheet for a filament another brand holds is refused, and that brand's record stays", () => {
  const db = open(fresh());
  putRecord(db, record("1", "PLA", 1.2));
  expect(() => putRecord(db, { ...record("1", "PLA", 1.3, "1"), brand: "Fiberlogy" })).toThrow(/Bambu Lab's/);
  expect(records(db).map((r) => [r.brand, r.density])).toEqual([["Bambu Lab", 1.2]]);
  db.close();
});

test("a second run on the same catalog is refused while the first holds it", () => {
  const path = fresh();
  const release = holdRun(path);
  expect(() => collectOfdb({ brands, filaments, variants }, "2026-12-11", path)).toThrow(/another run holds/);
  release();
  expect(collectOfdb({ brands, filaments, variants }, "2026-12-11", path)).toBeString();
});

test("gathering from a path with no catalog fails rather than gathering nothing", () => {
  expect(() => gather("2026.12.12", fresh())).toThrow(/no catalog at/);
});

test("gathering puts every record in one file with its version and license", () => {
  const path = fresh();
  const db = open(path);
  putRecord(db, record("2", "B", 1));
  putRecord(db, record("1", "A", 1));
  commit(db, "read");
  db.close();
  const published = gather("2026.12.11", path);
  expect(published.version).toBe("2026.12.11");
  expect(published.license).toBe("MIT");
  expect(published.records.map((r) => r.filament)).toEqual(["1", "2"]);
});

test("the published SQLite copy has every table and row, and opens without DoltLite", () => {
  const path = fresh();
  collectOfdb({ brands, filaments, variants }, "2026-12-11", path);
  const db = open(path);
  putRecord(db, record("acme-pla", "PLA", 1.24));
  const copy = join(path, "..", "catalog.sqlite");
  plainCopy(db, copy);
  db.close();
  const plain = new Database(copy, { readonly: true });
  expect(plain.query("select count(*) n from colors").get()).toEqual({ n: 100 });
  expect(plain.query("select filament_id from sheet_reads").all()).toEqual([{ filament_id: "acme-pla" }]);
  expect(plain.query("select count(*) n from sqlite_master where name like 'dolt%'").get()).toEqual({ n: 0 });
});
