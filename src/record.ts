// The record each data sheet becomes. Prism3D reads these from the published `datasheets.json`;
// schema/record.schema.json describes the same shape.

/** The lowest and highest of a setting. Either end can be missing, as in "< 300 mm/s". */
export type Range = { min: number | null; max: number | null };

/** One test result, in the Open Filament Database's own vocabulary so it can go upstream. */
export type Measurement = {
  /** Such as `tensile_strength` or `heat_deflection_18`. */
  property: string;
  /** `XY` or `Z` for a printed part; `null` when the sheet does not say. */
  direction: "XY" | "Z" | null;
  value: number;
  plus_minus: number | null;
  /** Such as `MPa`, `°C`, `kJ/m2`, `%` or `g/10 min`. */
  unit: string;
  /** The test method as the sheet names it, such as `ISO 527, GB/T 1040`. */
  standard: string | null;
  /** How the specimens were kept before testing, such as `dry`, when the sheet says. */
  conditioning: string | null;
  /** The sheet's row this came from, as extracted, for review. */
  source_quote: string;
};

/** The sheet a record was read from. */
export type Sheet = {
  url: string;
  /** The product the sheet names, such as `PLA Basic`. */
  title: string;
  /** The sheet's own version, such as `V3.0`, when it has one. */
  version: string | null;
  /** Of the file as downloaded, so a later run can tell whether it changed. */
  sha256: string;
  /** `YYYY-MM-DD`. */
  retrieved: string;
};

/**
 * How the sheet's test pieces were made, with the sheet's own words for it. Only results measured
 * on printed pieces are kept; results from injection-molded bars are not.
 */
export type Specimen = { process: "printed"; source_quote: string };

/** Everything one maker's data sheet says about one filament. */
export type DatasheetRecord = {
  /** The Open Filament Database filament this sheet is for. */
  filament: string;
  brand: string;
  name: string;
  sheet: Sheet;
  /** g/cm³. */
  density: number | null;
  /** °C. */
  nozzle: Range | null;
  bed: Range | null;
  chamber: Range | null;
  drying: { temperature: number | null; hours: number | null } | null;
  /** Part-cooling fan, percent. */
  fan: Range | null;
  /** mm/s. */
  print_speed: Range | null;
  /** The smallest nozzle the sheet lists, millimeters. */
  min_nozzle: number | null;
  /** `null` when the sheet does not say its test pieces were printed. */
  specimen: Specimen | null;
  measurements: Measurement[];
  /** Rows that look like results but were not taken, such as "> 650%", or values held back by the checks, with why. */
  unparsed: string[];
  /**
   * Rows left out on purpose: results that depend on how the test piece was made, from a sheet or
   * table that does not say it was printed.
   */
  excluded: string[];
};

/** What an adapter reads from a sheet's text; the scraper adds where it came from. */
export type Reading = Omit<DatasheetRecord, "filament" | "brand" | "name" | "sheet"> & {
  title: string;
  version: string | null;
};
