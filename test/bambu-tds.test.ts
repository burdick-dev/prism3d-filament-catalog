import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { readBambuTds } from "../src/bambu-tds";
import { check } from "../src/checks";
import type { Item } from "../src/layout";
import type { DatasheetRecord, Reading } from "../src/record";

const text = readFileSync(new URL("./fixtures/bambu-tds-petg-matte.txt", import.meta.url), "utf8");
const items = JSON.parse(
  readFileSync(new URL("./fixtures/bambu-tds-petg-matte.items.json", import.meta.url), "utf8"),
) as Item[];
const reading = readBambuTds(text, items) as Reading;
const result = (property: string, direction: string | null = null) =>
  reading.measurements.find((m) => m.property === property && m.direction === direction);

describe("a newer Bambu Lab data sheet (TDS of Bambu PETG Matte)", () => {
  test("names its product and version", () => {
    expect(reading.title).toBe("PETG Matte");
    expect(reading.version).toBe("V1.0");
  });

  test("gives the recommended settings", () => {
    expect(reading.nozzle).toEqual({ min: 230, max: 260 });
    expect(reading.bed).toEqual({ min: 65, max: 75 });
    expect(reading.chamber).toEqual({ min: 35, max: 50 });
    expect(reading.drying).toEqual({ temperature: 65, hours: 8 });
    expect(reading.density).toBe(1.37);
  });

  test("rebuilds rows its text layer reads column by column", () => {
    // "Bending Modulus (Z)" to "Impact Strength (Z)" are five labels, then five methods, then five values.
    expect(result("flexural_modulus", "Z")).toMatchObject({ value: 1750, plus_minus: 46, unit: "MPa" });
    expect(result("flexural_strength", "XY")).toMatchObject({ value: 65, plus_minus: 2.5 });
    expect(result("impact_strength", "Z")).toMatchObject({ value: 10, plus_minus: 1.5, unit: "kJ/m2" });
    expect(result("impact_strength", "Z")?.source_quote).toBe(
      "Impact Strength (Z) | ISO 179, GB/T 1043 | 10.0 ± 1.5 kJ/m²",
    );
  });

  test("joins a wrapped label and leaves out the chart beside the table", () => {
    // The deformation chart's "0.2" shares the glass transition row's line.
    expect(result("glass_transition")).toMatchObject({ value: 71, unit: "°C" });
    expect(result("glass_transition")?.source_quote).toBe("Glass Transition | Temperature | DSC, 10 °C/min | 71 °C");
    expect(result("water_absorption")).toMatchObject({ value: 0.29, unit: "%" });
    expect(result("heat_deflection_045")).toMatchObject({ value: 72.3 });
    expect(result("crystallization_temperature")).toBeUndefined();
    expect(reading.measurements).toHaveLength(19);
    expect(reading.unparsed).toEqual([]);
  });

  test("quotes the note saying its test pieces were printed", () => {
    expect(reading.specimen?.source_quote).toStartWith("Note The consumables used for testing are PETG");
    expect(reading.specimen?.source_quote).toContain("printing speed at 221 mm/s, and the ll rate at 100%");
    expect(reading.excluded).toEqual([]);
  });

  test("passes the checks against its own text", () => {
    const { title, version, ...values } = reading;
    const record: DatasheetRecord = {
      filament: "f",
      brand: "Bambu Lab",
      name: title,
      sheet: { url: "https://example.com/a.pdf", title, version, sha256: "ab".repeat(32), retrieved: "2026-12-11" },
      ...values,
    };
    expect(check(record, text)).toEqual([]);
    const moved = structuredClone(record);
    const impact = moved.measurements.find((m) => m.property === "impact_strength" && m.direction === "Z");
    if (impact) impact.source_quote = "Impact Strength (Z) | ISO 179, GB/T 1043 | 11.0 ± 1.5 kJ/m²";
    expect(check(moved, text).map((problem) => problem.reason)).toContain("the quote is not in the sheet");
  });

  test("is not the older template, nor another maker's", () => {
    expect(readBambuTds(readFileSync(new URL("./fixtures/bambu-v3.txt", import.meta.url), "utf8"), [])).toBeNull();
  });
});
