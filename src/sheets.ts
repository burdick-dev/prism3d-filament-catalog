// Fetching a sheet and reading its text. A fetched sheet is kept under .cache/sheets by its
// sha256, so checking the published records again does not fetch what is already here.

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extractText, getDocumentProxy } from "unpdf";

export const userAgent = "filament-datasheets (+https://github.com/burdick-dev/filament-datasheets)";
const cache = ".cache/sheets";

export const sha256 = (bytes: Uint8Array) => new Bun.CryptoHasher("sha256").update(bytes).digest("hex");

/** Whether the sheet with this sha256 is already in the cache. */
export const cached = (known: string) => existsSync(`${cache}/${known}.pdf`);

/** A sheet's bytes, from the cache when `known` names a copy there. A string says why not. */
export async function fetchSheet(url: string, known?: string): Promise<Uint8Array | string> {
  if (known && cached(known)) return new Uint8Array(readFileSync(`${cache}/${known}.pdf`));
  const response = await fetch(url, { headers: { "user-agent": userAgent } }).catch((error: Error) => error);
  if (response instanceof Error) return response.message;
  if (!response.ok) return `HTTP ${response.status}`;
  const bytes = new Uint8Array(await response.arrayBuffer());
  mkdirSync(cache, { recursive: true });
  writeFileSync(`${cache}/${sha256(bytes)}.pdf`, bytes);
  return bytes;
}

/** A PDF's text, every page in order. */
export async function textOf(bytes: Uint8Array): Promise<string> {
  const pdf = await getDocumentProxy(bytes.slice());
  return (await extractText(pdf, { mergePages: true })).text;
}
