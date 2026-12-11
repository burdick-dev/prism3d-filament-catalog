import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { readBambu } from "../src/bambu";
import { check, holdBack } from "../src/checks";
import type { DatasheetRecord, Measurement } from "../src/record";
import { sha256, textOf } from "../src/sheets";

const sheet = readFileSync(new URL("./fixtures/bambu-v3.txt", import.meta.url), "utf8");

/** The ABS sheet as the scraper records it. */
function abs(): DatasheetRecord {
  const reading = readBambu(sheet);
  if (reading === null) throw new Error("fixture");
  const { title, version, ...values } = reading;
  return {
    filament: "bambu-abs",
    brand: "Bambu Lab",
    name: "ABS",
    sheet: { url: "https://example.com/abs.pdf", title, version, sha256: "ab".repeat(32), retrieved: "2026-12-11" },
    ...values,
  };
}

const tensileXY = (record: DatasheetRecord) =>
  record.measurements.find(
    (result) => result.property === "tensile_strength" && result.direction === "XY",
  ) as Measurement;

const reasons = (record: DatasheetRecord, text: string | null = sheet) =>
  check(record, text).map((problem) => problem.reason);

describe("the checks", () => {
  test("pass every value a reader took from a real sheet", () => {
    expect(check(abs(), sheet)).toEqual([]);
  });

  test("fail a quote that is not in the sheet", () => {
    const record = abs();
    Object.assign(tensileXY(record), {
      value: 99,
      plus_minus: null,
      source_quote: "Tensile Strength (X-Y) ISO 527 99 MPa",
    });
    expect(reasons(record)).toEqual(["the quote is not in the sheet"]);
    expect(reasons(record, null)).toEqual([]);
  });

  test("fail a value, a ±, a unit or a direction its quote does not hold", () => {
    const record = abs();
    const result = tensileXY(record);
    expect(result.source_quote).toBe("Tensile Strength (X-Y) ISO 527, GB/T 1040 33 ± 3 MPa");
    Object.assign(result, { value: 34, plus_minus: 4, unit: "°C", direction: "Z" });
    expect(reasons(record)).toEqual([
      "the quote does not hold 34",
      "the quote does not hold ± 4",
      "the quote does not give the unit °C",
      "the quote does not say Z",
      "tensile_strength should be in MPa, not °C",
    ]);
  });

  test("read a value written in GPa as the MPa the record holds", () => {
    const record = abs();
    const quote = "Young's Modulus (X-Y) ISO 527 2.01 GPa";
    Object.assign(tensileXY(record), {
      property: "tensile_modulus",
      value: 2010,
      plus_minus: null,
      source_quote: quote,
    });
    expect(reasons(record, `${sheet}\n${quote}`)).toEqual([]);
  });

  test("read a value below zero as below zero", () => {
    const record = abs();
    const quote = "Glass Transition Temperature Tg ISO 11357 °C -31";
    const melt = record.measurements.find((result) => result.property === "melting_temperature") as Measurement;
    Object.assign(melt, { property: "glass_transition", value: -31, standard: "ISO 11357", source_quote: quote });
    expect(reasons(record, `${sheet}\n${quote}`)).toEqual([]);
    Object.assign(melt, { value: 31 });
    expect(reasons(record, `${sheet}\n${quote}`)).toEqual(["the quote does not hold 31"]);
  });

  test("fail a value outside what the property can be", () => {
    const record = abs();
    const quote = "Melt Index 210 °C, 2.16 kg 210 g/10 min";
    const melt = record.measurements.find((result) => result.property === "melt_flow_rate") as Measurement;
    Object.assign(melt, { value: 210, plus_minus: null, source_quote: quote });
    expect(reasons(record, `${sheet}\n${quote}`)).toEqual(["210 g/10 min is outside 0.1 to 200"]);
  });

  test("fail a ± larger than its value", () => {
    const record = abs();
    const quote = "Young's Modulus (Z) ISO 527, GB/T 1040 1230 ± 1430 MPa";
    Object.assign(tensileXY(record), {
      property: "tensile_modulus",
      direction: "Z",
      value: 1230,
      plus_minus: 1430,
      source_quote: quote,
    });
    expect(reasons(record, `${sheet}\n${quote}`)).toEqual(["± 1430 is larger than the value"]);
  });

  test("fail a setting outside what it can be, or a range upside down", () => {
    const record = abs();
    record.nozzle = { min: 270, max: 240 };
    record.density = 10.5;
    expect(reasons(record)).toEqual(["10.5 is outside 0.7 to 5", "its lowest, 270, is above its highest, 240"]);
  });

  test("fail a result the Open Filament Database gives otherwise", () => {
    const ofdb = { mechanical: [{ property: "tensile_strength", direction: "XY", value: 35, unit: "MPa" }] };
    expect(check(abs(), sheet, ofdb).map((problem) => problem.reason)).toEqual([
      "the Open Filament Database gives 35 MPa",
    ]);
    ofdb.mechanical[0] = { ...ofdb.mechanical[0], value: 33 } as (typeof ofdb.mechanical)[0];
    expect(check(abs(), sheet, ofdb)).toEqual([]);
  });

  test("fail a sheet whose sha256 is an empty file's", () => {
    const record = abs();
    record.sheet.sha256 = sha256(new Uint8Array());
    expect(reasons(record)).toEqual(["its sha256 is an empty file's, so the sheet read is not pinned"]);
  });
});

describe("holding back", () => {
  test("moves a failed result to unparsed with why, and keeps the rest", () => {
    const record = abs();
    tensileXY(record).value = 34;
    const held = holdBack(record, check(record, sheet));
    expect(tensileXY(held)).toBeUndefined();
    expect(held.measurements).toHaveLength(record.measurements.length - 1);
    expect(held.unparsed).toContain(
      "(held back: the quote does not hold 34) Tensile Strength (X-Y) ISO 527, GB/T 1040 33 ± 3 MPa",
    );
    expect(tensileXY(record).value).toBe(34);
  });

  test("clears a failed setting", () => {
    const record = abs();
    record.fan = { min: 0, max: 180 };
    expect(holdBack(record, check(record, sheet)).fan).toBeNull();
  });

  test("excludes results that needed printed pieces when the specimen's quote fails", () => {
    const record = abs();
    if (record.specimen) record.specimen.source_quote = "Specimen Printing Conditions; Injection molded";
    const held = holdBack(record, check(record, sheet));
    expect(held.specimen).toBeNull();
    expect(held.measurements.map((result) => result.property).sort()).toEqual([
      "melt_flow_rate",
      "melting_temperature",
      "water_absorption",
    ]);
    expect(held.excluded).toContain(tensileXY(record).source_quote);
  });
});

describe("a sheet's sha256", () => {
  test("is of its bytes even after its text is read", async () => {
    const bytes = new TextEncoder().encode(minimalPdf);
    const before = sha256(bytes);
    expect(await textOf(bytes)).toContain("Hello");
    expect(sha256(bytes)).toBe(before);
    expect(bytes.length).toBe(minimalPdf.length);
  });
});

/** A one-page PDF saying "Hello". */
const minimalPdf = (() => {
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
    "<< /Length 41 >>\nstream\nBT /F1 12 Tf 20 100 Td (Hello) Tj ET\nendstream",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let body = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((object, at) => {
    offsets.push(body.length);
    body += `${at + 1} 0 obj\n${object}\nendobj\n`;
  });
  const xref = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets) body += `${String(offset).padStart(10, "0")} 00000 n \n`;
  return `${body}trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
})();
