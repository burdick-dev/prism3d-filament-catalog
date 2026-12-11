// Rows as different makers' data sheets write them, read by the one shared reader.

import { describe, expect, test } from "bun:test";
import type { Measurement } from "../src/record";
import { readRow } from "../src/rows";

/** The one measurement a row gives. */
function one(row: string, columns?: ("XY" | "Z")[]): Measurement {
  const taken = readRow(row, { columns });
  if (!Array.isArray(taken) || taken.length !== 1 || !taken[0]) throw new Error(`${row} → ${JSON.stringify(taken)}`);
  return taken[0];
}

const brief = (m: Measurement) => [m.property, m.direction, m.value, m.plus_minus, m.unit];

describe("whatever order a row's columns come in", () => {
  test("label, method, unit, value", () => {
    expect(brief(one("Tensile Strength, Break ISO 527 MPa 58"))).toEqual(["tensile_strength", null, 58, null, "MPa"]);
    expect(one("Tensile Strength, Break ISO 527 MPa 58").standard).toBe("ISO 527");
  });

  test("label, method, value, unit", () => {
    expect(brief(one("Tensile strength (X-Y) ISO 527, GB/T 1040 25.1 ± 0.5 (MPa)"))).toEqual([
      "tensile_strength",
      "XY",
      25.1,
      0.5,
      "MPa",
    ]);
  });

  test("label with its unit, value, method", () => {
    expect(brief(one("Density [g/cm3] 1.07 ISO 1183"))).toEqual(["density", null, 1.07, null, "g/cm³"]);
  });

  test("direction first, then a label in two languages", () => {
    const row = "拉伸强度(X-Y) Tensile Strength ISO 527/2 50 mm/min MPa 31.4±4";
    expect(brief(one(row))).toEqual(["tensile_strength", "XY", 31.4, 4, "MPa"]);
    expect(one(row).standard).toBe("ISO 527/2 50 mm/min");
  });
});

describe("numbers that are not the result", () => {
  test("a test condition's temperature, rate, load or energy is part of the method", () => {
    expect(brief(one("Density ISO 1183 23℃ g/cm3 1.02"))).toEqual(["density", null, 1.02, null, "g/cm³"]);
    expect(brief(one("Vicat Softening Temp. ISO 306 5kg, 50℃/h ℃ 86"))).toEqual([
      "vicat_softening",
      null,
      86,
      null,
      "°C",
    ]);
    expect(brief(one("Charpy Impact strenght 2.75J GB/T 1843 kJ/m2 15.2"))).toEqual([
      "impact_strength",
      null,
      15.2,
      null,
      "kJ/m2",
    ]);
    expect(one("Melt Index 260 °C, 2.16 kg 34.2 ± 3.8 g/10 min").standard).toBe("260 °C, 2.16 kg");
    expect(one("Melt Mass-flow Rate ISO 1133 220℃/10 kg g/10 min 20±10").value).toBe(20);
    expect(one("Density ISO 1183, GB/T 1033 1.15 (g/cm3 at 21.4˚C)").value).toBe(1.15);
    expect(one("Notched impact strength ASTM D256 kj/m² 140 @ 23°C").value).toBe(140);
  });

  test("footnote marks and decimal commas", () => {
    expect(one("VICAT A (VST) ASTM D1525 °C 96*").value).toBe(96);
    expect(brief(one("Tensile strength ASTM D638 MPa 62,2 ±3"))).toEqual(["tensile_strength", null, 62.2, 3, "MPa"]);
    expect(one("Tensile Strength @ Yield ISO 527 MPa 27,8").value).toBe(27.8);
  });

  test("units as makers spell them", () => {
    expect(one("Charpy Impact Strength (Notched) @ 23 ℃ ISO 179 kJ/m 2 18").unit).toBe("kJ/m2");
    expect(one("Notched Charpy impact strength (X-Y) ISO 179, GB/T 1043 2.6 ± 0.4 (kJ/㎡)").unit).toBe("kJ/m2");
    expect(one("Specific Density ISO 1183 g/cm 3 1.05").unit).toBe("g/cm³");
    expect(one("Density ISO 1183 g/cc 1.09").unit).toBe("g/cm³");
  });

  test("GPa is written as MPa", () => {
    expect(brief(one("Tensile Modulus [GPa] 1.6 ± 0.1 ISO 527-1"))).toEqual([
      "tensile_modulus",
      null,
      1600,
      100,
      "MPa",
    ]);
  });
});

describe("what a result is called", () => {
  test("yield and break are different results", () => {
    expect(one("Tensile Strength @ Yield ISO 527 MPa 45").property).toBe("tensile_strength_yield");
    expect(one("Tensile Yield Strength for Filament [MPa] 40 ± 1 ISO 527").property).toBe("tensile_strength_yield");
    expect(one("Elongation @ Yield ISO 527 % 2.5").property).toBe("elongation_at_yield");
    expect(one("Nominal elongation at break ASTM D638 % 20").property).toBe("elongation_at_break");
  });

  test("names and misspellings for the same result", () => {
    expect(one("Elastic modulus X-Y 50mm/min GB/T 1040.1-2006 MPa 1203.9").property).toBe("tensile_modulus");
    expect(one("Young's Modulus (Z) ISO 527, GB/T 1040 1960 ± 110 MPA").property).toBe("tensile_modulus");
    expect(one("Flexular Modulus ISO 178 MPa 2300").property).toBe("flexural_modulus");
    expect(one("Flexural modulus (E-Modulus) ASTM D790 MPa 3500 ±200").property).toBe("flexural_modulus");
    expect(one("Bending strength 2mm/min GB/T 9341 MPa 50.1").property).toBe("flexural_strength");
  });

  test("notched, unnotched and Izod impact are different results", () => {
    expect(one("Notched Charpy impact strength (X-Y) ISO 179, GB/T 1043 2.6 ± 0.4 (kJ/㎡)").property).toBe(
      "impact_strength_notched",
    );
    expect(one("Unnotched impact strength ASTM D256 kj/m² 29 @ -30°C").property).toBe("impact_strength");
    expect(one("Izod Impact Strength (Notched) @ 23 ℃ ISO 180 kJ/m 2 17,6").property).toBe(
      "izod_impact_strength_notched",
    );
  });

  test("heat deflection is named by its load, wherever the load is written", () => {
    expect(one("Heat Distortion Temperature @ 1.8 MPa ISO 75 °C 100*").property).toBe("heat_deflection_18");
    expect(one("Heat Deflection Temperature (0.45 MPa) [°C] 93 ISO 75").property).toBe("heat_deflection_045");
    expect(one("(X-Y) Heat Distortion (HDT) ISO 75 0.45 MPa ℃ 95±5").property).toBe("heat_deflection_045");
    expect(one("HDT/B ASTM D648 °C 96").property).toBe("heat_deflection_045");
  });

  test("the upright specimen is Z, however the maker writes it", () => {
    expect(one("Tensile strength X-Z 50mm/min GB/T 1843 MPa 22.7").direction).toBe("Z");
  });
});

describe("rows with more than one value", () => {
  test("a table with a column per direction", () => {
    const taken = readRow("Tensile Yield Strength [MPa] 42 ± 1 45 ± 2 ISO 527-1", { columns: ["XY", "Z"] });
    expect(Array.isArray(taken) && taken.map(brief)).toEqual([
      ["tensile_strength_yield", "XY", 42, 1, "MPa"],
      ["tensile_strength_yield", "Z", 45, 2, "MPa"],
    ]);
  });

  test("an impact row giving unnotched, then notched", () => {
    const taken = readRow("Impact Strength (X-Y) ISO 179, GB/T 1043 19.2 ± 3.7 kJ/m²; 6.3 ± 1.5 (notched)");
    expect(Array.isArray(taken) && taken.map(brief)).toEqual([
      ["impact_strength", "XY", 19.2, 3.7, "kJ/m2"],
      ["impact_strength_notched", "XY", 6.3, 1.5, "kJ/m2"],
    ]);
  });
});

describe("rows left for a person", () => {
  test.each([
    [
      "two values with no columns to give them",
      "Impact Strength (Z) ISO 179, GB/T 1043 25.9 ± 3.3 kJ/m² 18.6 ± 2.3 kJ/m² (Silver)",
    ],
    ["a bound", "Breaking Elongation Rate (Z) ISO 527, GB/T 1040 > 350%"],
    ["a range", "Melting temperature ISO 3146-C °C 180-200"],
    ["a unit it does not know", "Melt Index 210 °C, 2.16 kg 39.4 ± 3.2 g/min"],
    ["no unit", "Bending Modulus (Z) ISO 178, GB/T 9341 2150 ± 110"],
    ["two loads", "Heat distortion temperature(° C) ASTM D648 1.8MPa 0.45MPa ℃ 73"],
  ])("%s", (_, row) => {
    expect(readRow(row)).toBeNull();
  });
});

describe("rows that are not kept", () => {
  test.each([
    ["an empty result", "Melting temperature DSC, 10°C/min N/A"],
    ["an empty result written as a slash", "(X-Y) Young's Modulus ISO 527/2 1 mm/min MPa /"],
    ["a result the catalog does not keep", "Deflection at Flexural Strength [mm] 9.0 ± 0.1 9.0 ± 1.0 ISO 178"],
    ["hardness", "Hardness Rockwell ASTM D785 R-Skala 105"],
    ["not a result", "Odor Odorless"],
  ])("%s", (_, row) => {
    expect(readRow(row)).toBe("skip");
  });
});
