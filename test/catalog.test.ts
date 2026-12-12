import { expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { collectOfdb } from "../src/catalog/collect";
import { open, rows } from "../src/catalog/db";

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
