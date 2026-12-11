import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { check } from "../src/checks";
import { readFiberlogy } from "../src/fiberlogy";
import type { DatasheetRecord, Reading } from "../src/record";

const fixture = (name: string) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), "utf8");
const abs = readFiberlogy(fixture("fiberlogy-abs.txt")) as Reading;
const pp = readFiberlogy(fixture("fiberlogy-pp.txt")) as Reading;
const values = (reading: Reading) =>
  Object.fromEntries(reading.measurements.map((result) => [result.property, result.value]));

const asRecord = ({ title, version, ...values }: Reading): DatasheetRecord => ({
  filament: "f",
  brand: "Fiberlogy",
  name: title,
  sheet: { url: "https://example.com/a.pdf", title, version, sha256: "ab".repeat(32), retrieved: "2026-12-11" },
  ...values,
});

describe("a Fiberlogy data sheet with a 3D printed page", () => {
  test("names its product and when it was last updated", () => {
    expect(abs.title).toBe("Fiberlogy ABS");
    expect(abs.version).toBe("October 5, 2026");
  });

  test("gives the print settings from the first page, not the sample's", () => {
    expect(abs.nozzle).toEqual({ min: 250, max: 265 });
    expect(abs.bed).toEqual({ min: 90, max: 110 });
    expect(abs.density).toBe(1.05);
  });

  test("keeps the printed page's results and quotes how its pieces were printed", () => {
    expect(values(abs)).toEqual({
      tensile_strength_yield: 27.8,
      tensile_strength: 21.8,
      tensile_modulus: 2305,
      elongation_at_yield: 2.1,
      elongation_at_break: 6.6,
      flexural_strength: 52.6,
      flexural_modulus: 1914,
      izod_impact_strength_notched: 17.6,
    });
    expect(abs.specimen?.source_quote).toStartWith("3D printed; Sample Printing Specifications; Printer: BambuLab X1;");
    expect(abs.specimen?.source_quote).toContain("Infill: 100% (Rectilinear)");
  });

  test("excludes the first page's results, which do not say how their pieces were made", () => {
    expect(abs.excluded).toContain("Tensile Strength @ Yield ISO 527 MPa 45");
    expect(abs.excluded).toContain("Vicat Softening Temperature ISO 306 °C 97");
    expect(abs.excluded).toHaveLength(8);
    expect(abs.unparsed).toEqual([]);
  });

  test("passes the checks against its own text", () => {
    expect(check(asRecord(abs), fixture("fiberlogy-abs.txt"))).toEqual([]);
  });
});

describe("a Fiberlogy data sheet with no 3D printed page", () => {
  test("keeps only properties of the plastic itself", () => {
    expect(pp.specimen).toBeNull();
    expect(pp.density).toBe(1.05);
    expect(values(pp)).toEqual({ glass_transition: -31 });
    expect(pp.excluded).toContain("Vicat Softening Temperature ISO 306 A 120 °C 110");
    expect(pp.excluded).toContain("Elongation @ Break ISO 527 % >100");
    expect(check(asRecord(pp), fixture("fiberlogy-pp.txt"))).toEqual([]);
  });

  test("reads a bed with no temperature as none", () => {
    expect(pp.nozzle).toEqual({ min: 220, max: 250 });
    expect(pp.bed).toBeNull();
  });

  test("joins a setting's digits the PDF split", () => {
    const split = fixture("fiberlogy-pp.txt").replace(
      "Print Temperature: 220°C - 250°C",
      "Print Temperature: 230 °C - 26 0 °C",
    );
    expect(readFiberlogy(split)?.nozzle).toEqual({ min: 230, max: 260 });
  });
});

test("another maker's sheet is not Fiberlogy's", () => {
  expect(readFiberlogy(fixture("bambu-v3.txt"))).toBeNull();
});
