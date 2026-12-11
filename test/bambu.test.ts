import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { readBambu } from "../src/bambu";

const sheet = readFileSync(new URL("./fixtures/bambu-v3.txt", import.meta.url), "utf8");
const reading = readBambu(sheet);
const result = (property: string, direction: string | null = null) =>
  reading?.measurements.find((m) => m.property === property && m.direction === direction);

describe("a Bambu Lab data sheet", () => {
  test("names its product and template", () => {
    expect(reading?.title).toBe("ABS");
    expect(reading?.version).toBe("V3.0");
  });

  test("gives the recommended settings, not the specimen's", () => {
    expect(reading?.nozzle).toEqual({ min: 240, max: 270 });
    expect(reading?.bed).toEqual({ min: 80, max: 100 });
    expect(reading?.fan).toEqual({ min: 0, max: 80 });
    expect(reading?.print_speed).toEqual({ min: null, max: 300 });
    expect(reading?.drying).toEqual({ temperature: 80, hours: 8 });
    expect(reading?.min_nozzle).toBe(0.2);
  });

  test("reads a range written with an en dash", () => {
    expect(reading?.chamber).toEqual({ min: 45, max: 60 });
  });

  test("takes density as the filament's, not as a result", () => {
    expect(reading?.density).toBe(1.05);
    expect(result("density")).toBeUndefined();
  });

  test("takes the result, not the numbers in its test method", () => {
    expect(result("melt_flow_rate")).toMatchObject({ value: 34.2, plus_minus: 3.8, unit: "g/10 min" });
    expect(result("melt_flow_rate")?.standard).toBe("260 °C, 2.16 kg");
    expect(result("melting_temperature")).toMatchObject({ value: 200, unit: "°C" });
    expect(result("water_absorption")).toMatchObject({ value: 0.65, unit: "%" });
  });

  test("names heat deflection by its load, as the Open Filament Database does", () => {
    expect(result("heat_deflection_18")).toMatchObject({ value: 84, standard: "ISO 75 1.8 MPa" });
    expect(result("heat_deflection_045")).toMatchObject({ value: 87, standard: "ISO 75 0.45 MPa" });
  });

  test("reads the sheets' misspellings and symbols", () => {
    expect(result("vicat_softening")).toMatchObject({ value: 94, unit: "°C" });
    expect(result("tensile_modulus", "Z")).toMatchObject({ value: 1960, plus_minus: 110, unit: "MPa" });
    expect(result("tensile_strength", "Z")).toMatchObject({ value: 28, plus_minus: 2, unit: "MPa" });
  });

  test("leaves out results the sheet leaves empty", () => {
    expect(result("glass_transition")).toBeUndefined();
    expect(result("crystallization_temperature")).toBeUndefined();
  });

  test("gives each mechanical result its direction and the table's conditioning", () => {
    expect(result("tensile_modulus", "XY")).toMatchObject({
      value: 2200,
      plus_minus: 190,
      standard: "ISO 527, GB/T 1040",
      conditioning: "dry",
    });
    expect(result("vicat_softening")?.conditioning).toBeNull();
  });

  test("splits a wrapped impact row into unnotched and notched", () => {
    expect(result("impact_strength", "XY")).toMatchObject({ value: 39.3, plus_minus: 3.6, unit: "kJ/m2" });
    expect(result("impact_strength_notched", "XY")).toMatchObject({ value: 21.5, plus_minus: 2.2 });
  });

  test("keeps the source row of every result for review", () => {
    expect(result("tensile_strength", "XY")?.source_quote).toBe("Tensile Strength (X-Y) ISO 527, GB/T 1040 33 ± 3 MPa");
  });

  test("hands a bound or a repeated row to a person instead of guessing", () => {
    expect(result("elongation_at_break", "Z")).toBeUndefined();
    expect(reading?.unparsed).toEqual([
      "Breaking Elongation Rate (Z) ISO 527, GB/T 1040 > 350%",
      "(repeated) Impact Strength (X-Y) ISO 179, GB/T 1043 7.4 ± 1.2 kJ/m²",
    ]);
  });

  test("says its test pieces were printed, in the sheet's own words", () => {
    expect(reading?.specimen).toEqual({
      process: "printed",
      source_quote: "Specimen Printing Conditions; Nozzle Temperature 260 °C; Bed Temperature 80 °C",
    });
    expect(reading?.excluded).toEqual([]);
  });

  test("leaves out results that need printed test pieces when the sheet does not say they were", () => {
    const unsaid = readBambu(sheet.replace(/• Specimen Test[\s\S]*?(?=• Disclaimer)/, ""));
    expect(unsaid?.specimen).toBeNull();
    const kept = unsaid?.measurements.map((m) => m.property);
    expect(kept).toEqual(["melt_flow_rate", "melting_temperature", "water_absorption"]);
    expect(unsaid?.density).toBe(1.05);
    expect(unsaid?.excluded).toContain("Tensile Strength (X-Y) ISO 527, GB/T 1040 33 ± 3 MPa");
    expect(unsaid?.excluded).toContain("Heat Deflection Temperature ISO 75 1.8 MPa 84 °C");
  });

  test("is not read when it is another template", () => {
    expect(readBambu("PLA pure\nTDS\nProperties\nDensity 1.24 g/cm³")).toBeNull();
  });

  test("ends a row before a V1.0 sheet's specimen note", () => {
    const v1 = sheet.replace(
      "Breaking Elongation Rate (X-Y) ISO 527, GB/T 1040 10.5 ± 1.0 %",
      "$&\nAll the specimens ( 80*10*4 mm ) were printed at the following settings: Nozzle Temperature = 230 °C",
    );
    const elongation = readBambu(v1)?.measurements.find(
      (m) => m.property === "elongation_at_break" && m.direction === "XY",
    );
    expect(elongation).toMatchObject({ value: 10.5, plus_minus: 1 });
    expect(elongation?.source_quote).toBe("Breaking Elongation Rate (X-Y) ISO 527, GB/T 1040 10.5 ± 1.0 %");
  });
});
