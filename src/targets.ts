// Which sheets to read, whether a sheet is the filament it is linked from, and how a run's records
// join the ones already kept. Nothing here touches the network.

import type { OfdbFilament } from "./checks";
import type { DatasheetRecord } from "./record";

/** The parts of an Open Filament Database snapshot (`all.json`) the scraper reads. */
export type Snapshot = {
  brands: { id: string; name: string }[];
  filaments: ({
    id: string;
    name: string;
    brand_id: string;
    material?: string | null;
    data_sheet_url?: string | null;
  } & OfdbFilament)[];
};

export type Target = {
  filament: string;
  brand: string;
  name: string;
  /** The filament's material in the database, such as `PLA`, when it says. */
  material: string | null;
  url: string;
};

/**
 * A sheet we found for a filament the Open Filament Database links none for, and the maker's page
 * it is linked from, so the link can be sent upstream. Kept in targets/<brand>.json.
 */
export type Found = { filament: string; url: string; found_on: string };

/**
 * Every filament of `brand` with a sheet, by name: the one the Open Filament Database links, or,
 * where it links none, one in `found`. The database's link wins once it has one.
 */
export function targets(snapshot: Snapshot, brand: string, found: Found[] = []): Target[] {
  const brandIds = new Set(snapshot.brands.filter((known) => known.name === brand).map((known) => known.id));
  const ours = new Map(found.map((entry) => [entry.filament, entry.url]));
  return snapshot.filaments
    .filter((filament) => brandIds.has(filament.brand_id))
    .flatMap((filament) => {
      const url = filament.data_sheet_url || ours.get(filament.id);
      if (!url) return [];
      return [{ filament: filament.id, brand, name: filament.name, material: filament.material ?? null, url }];
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** Materials a sheet's title may name. A title naming another one is a different filament. */
const materials = new Set(
  "pla petg pet abs asa hips pc pa pa6 pa12 paht ppa pps tpu tpe pctg cpe pvb pva pp pei peek bvoh".split(" "),
);

const squash = (text: string) => text.toLowerCase().replace(/[^a-z0-9+]+/g, "");

const words = (text: string, brand: string) => {
  const own = new Set([...brand.toLowerCase().split(/[^a-z0-9+]+/), "refill"]);
  return new Set(
    text
      .toLowerCase()
      .split(/[^a-z0-9+]+/)
      .filter((word) => word !== "" && !own.has(word)),
  );
};

/**
 * Whether a sheet titled `title` is for the filament named `name`. Every word of the name must be
 * in the title, as a word or, where the PDF split it ("PE T G+CF"), with spaces and punctuation
 * left out. The filament's own `material` may be missing from the title, as in Fiberlogy's
 * "FiberSilk" for "PLA FiberSilk", unless the title names another material. "Refill" is packaging,
 * not a product. The Open Filament Database sometimes links a sibling's sheet, such as PLA Basic's
 * for PLA Basic Gradient; those are held back.
 */
export function sameProduct(name: string, title: string, brand: string, material: string | null = null): boolean {
  const titled = words(title, brand);
  const flat = squash([...titled].join(" "));
  const own = material === null ? null : squash(material);
  const otherMaterial = [...titled].some((word) => materials.has(word) && word !== own);
  return [...words(name, brand)].every(
    (word) => titled.has(word) || flat.includes(squash(word)) || (squash(word) === own && !otherMaterial),
  );
}

/** A sheet's file name as words: ".../Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf?v=1" → "Bambu PLA Basic Gradient Technical Data Sheet". */
export function fileTitle(url: string): string {
  const file = decodeURIComponent(new URL(url).pathname.split("/").at(-1) ?? "");
  return file.replace(/\.pdf$/i, "").replace(/[_-]+/g, " ");
}

/**
 * Whether the sheet a target links, titled `title`, is for that target's filament: its title
 * names it, or the maker's own file name does. A maker sometimes serves one sheet for several
 * products under each one's name, as Bambu serves PLA Basic's sheet as
 * "Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf"; the file's name is the maker saying so.
 */
export function forFilament(target: Target, title: string): boolean {
  return (
    sameProduct(target.name, title, target.brand, target.material) ||
    sameProduct(target.name, fileTitle(target.url), target.brand, target.material)
  );
}

/**
 * The records kept after a run: this run's records replace earlier ones for the same filament,
 * and an earlier record this run could not read again is kept, so a site being down never loses
 * data. Ordered by name, then filament, so the file's diff shows only what changed.
 */
export function join(kept: DatasheetRecord[], read: DatasheetRecord[]): DatasheetRecord[] {
  const byFilament = new Map(kept.map((record) => [record.filament, record]));
  for (const record of read) byFilament.set(record.filament, record);
  return [...byFilament.values()].sort((a, b) => a.name.localeCompare(b.name) || a.filament.localeCompare(b.filament));
}
