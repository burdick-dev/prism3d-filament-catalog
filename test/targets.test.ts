import { describe, expect, test } from "bun:test";
import { fileTitle, forFilament, sameProduct, targets } from "../src/targets";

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
    // A sheet we found fills in where the database links none, and never replaces its link.
    const found = [
      { filament: "3", url: "https://example.com/silk.pdf", found_on: "https://example.com/silk" },
      { filament: "1", url: "https://example.com/ours.pdf", found_on: "https://example.com/abs" },
      { filament: "9", url: "https://example.com/gone.pdf", found_on: "https://example.com/gone" },
    ];
    expect(targets(snapshot, "Bambu Lab", found).map((target) => [target.name, target.url])).toEqual([
      ["ABS", "https://example.com/abs.pdf"],
      ["PLA Basic", "https://example.com/pla.pdf"],
      ["PLA Silk", "https://example.com/silk.pdf"],
    ]);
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

describe("a sheet for a filament", () => {
  const target = (name: string, url: string) => ({ filament: "f", brand: "Bambu Lab", name, material: "PLA", url });
  const gradient = "https://store.bblcdn.com/s7/Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf?v=1";
  const dual = "https://store.bblcdn.com/s7/Bambu_PLA_Silk_Dual_Color_Technical_Data_Sheet.pdf";

  test("is the maker's when its file is named for the filament, whatever its title", () => {
    expect(fileTitle(gradient)).toBe("Bambu PLA Basic Gradient Technical Data Sheet");
    expect(forFilament(target("PLA Basic Gradient", gradient), "PLA Basic")).toBe(true);
    expect(forFilament(target("PLA Silk Dual Color", dual), "PLA Silk")).toBe(true);
  });

  test("is held back when neither its title nor its file names the filament", () => {
    expect(forFilament(target("PLA Silk Multi-Color", dual), "PLA Silk")).toBe(false);
  });
});
