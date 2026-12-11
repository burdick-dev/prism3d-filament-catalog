// Which sheets to read, whether a sheet is the filament it is linked from, and how a run's records
// join the ones already kept. Nothing here touches the network.

import type { OfdbFilament } from "./checks";
import type { DatasheetRecord } from "./record";

/** The parts of an Open Filament Database snapshot (`all.json`) the scraper reads. */
export type Snapshot = {
  brands: { id: string; name: string }[];
  filaments: ({ id: string; name: string; brand_id: string; data_sheet_url?: string | null } & OfdbFilament)[];
};

export type Target = { filament: string; brand: string; name: string; url: string };

/** Every filament of `brand` that links a data sheet, by name. */
export function targets(snapshot: Snapshot, brand: string): Target[] {
  const brandIds = new Set(snapshot.brands.filter((known) => known.name === brand).map((known) => known.id));
  return snapshot.filaments
    .filter((filament) => brandIds.has(filament.brand_id) && filament.data_sheet_url)
    .map((filament) => ({
      filament: filament.id,
      brand,
      name: filament.name,
      url: filament.data_sheet_url as string,
    }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

const words = (text: string, brand: string) => {
  const own = new Set(brand.toLowerCase().split(/[^a-z0-9+]+/));
  return new Set(
    text
      .toLowerCase()
      .split(/[^a-z0-9+]+/)
      .filter((word) => word !== "" && !own.has(word)),
  );
};

/**
 * Whether a sheet titled `title` is for the filament named `name`: every word of the name is in
 * the title. The Open Filament Database sometimes links a sibling's sheet, such as PLA Basic's
 * for PLA Basic Gradient; those are held back.
 */
export function sameProduct(name: string, title: string, brand: string): boolean {
  const titled = words(title, brand);
  return [...words(name, brand)].every((word) => titled.has(word));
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
