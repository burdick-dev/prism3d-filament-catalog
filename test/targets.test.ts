import { describe, expect, test } from "bun:test";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join as joinPath } from "node:path";
import { gather } from "../src/gather";
import type { DatasheetRecord } from "../src/record";
import { join, sameProduct, targets } from "../src/targets";

const record = (filament: string, name: string, density: number): DatasheetRecord => ({
  filament,
  brand: "Bambu Lab",
  name,
  sheet: { url: "https://example.com/a.pdf", title: name, version: "V3.0", sha256: "0", retrieved: "2026-12-11" },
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

describe("targets", () => {
  test("are the brand's filaments that link a sheet, by name", () => {
    const snapshot = {
      brands: [
        { id: "b", name: "Bambu Lab" },
        { id: "o", name: "Other" },
      ],
      filaments: [
        { id: "2", name: "PLA Basic", brand_id: "b", data_sheet_url: "https://example.com/pla.pdf" },
        { id: "1", name: "ABS", brand_id: "b", data_sheet_url: "https://example.com/abs.pdf" },
        { id: "3", name: "PLA Silk", brand_id: "b", data_sheet_url: null },
        { id: "4", name: "PLA", brand_id: "o", data_sheet_url: "https://example.com/other.pdf" },
      ],
    };
    expect(targets(snapshot, "Bambu Lab").map((target) => target.name)).toEqual(["ABS", "PLA Basic"]);
  });
});

describe("a sheet's product", () => {
  test("matches when the title has every word of the filament's name", () => {
    expect(sameProduct("PLA Silk+", "PLA Silk+", "Bambu Lab")).toBe(true);
    expect(sameProduct("Support for PLA/PETG", "Support for PLA/PETG", "Bambu Lab")).toBe(true);
  });

  test("does not match a sibling's sheet", () => {
    expect(sameProduct("PLA Basic Gradient", "PLA Basic", "Bambu Lab")).toBe(false);
    expect(sameProduct("PLA Silk Multi-Color", "PLA Silk", "Bambu Lab")).toBe(false);
  });

  test("allows a title without the filament's own material, unless it names another", () => {
    expect(sameProduct("PLA FiberSilk", "Fiberlogy FiberSilk", "Fiberlogy", "PLA")).toBe(true);
    expect(sameProduct("PLA FiberSilk", "Fiberlogy FiberSilk", "Fiberlogy")).toBe(false);
    expect(sameProduct("PETG HF", "PLA HF", "Bambu Lab", "PETG")).toBe(false);
  });

  test("reads a title whose words the PDF split, and ignores refills", () => {
    expect(sameProduct("PETG CF", "Fiberlogy PE T G+CF", "Fiberlogy", "PETG")).toBe(true);
    expect(sameProduct("Matt PET G Matte PETG", "Fiberlogy MATTE PET - G", "Fiberlogy", "PETG")).toBe(true);
    expect(sameProduct("Refill ABS", "Fiberlogy ABS", "Fiberlogy", "ABS")).toBe(true);
  });
});

describe("joining a run", () => {
  test("replaces a filament's record, keeps one not read again, and orders by name", () => {
    const kept = [record("1", "PLA", 1.2), record("2", "ABS", 1.0)];
    const read = [record("2", "ABS", 1.05)];
    expect(join(kept, read).map((r) => [r.name, r.density])).toEqual([
      ["ABS", 1.05],
      ["PLA", 1.2],
    ]);
  });
});

describe("gathering", () => {
  const folder = (files: Record<string, DatasheetRecord[]>) => {
    const dir = mkdtempSync(joinPath(tmpdir(), "datasheets-"));
    for (const [name, records] of Object.entries(files)) writeFileSync(joinPath(dir, name), JSON.stringify(records));
    return dir;
  };

  test("puts every brand's records in one file with its version and license", () => {
    const dir = folder({ "b.json": [record("2", "B", 1)], "a.json": [record("1", "A", 1)] });
    const published = gather(dir, "2026.12.11");
    expect(published.version).toBe("2026.12.11");
    expect(published.license).toBe("MIT");
    expect(published.records.map((r) => r.filament)).toEqual(["1", "2"]);
  });

  test("refuses two records for one filament", () => {
    const dir = folder({ "a.json": [record("1", "A", 1)], "b.json": [record("1", "A", 1)] });
    expect(() => gather(dir, "v")).toThrow("1 has two records");
  });
});
