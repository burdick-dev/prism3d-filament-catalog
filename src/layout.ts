// Tables rebuilt from where their text sits on the page, for sheets whose text layer reads a
// table column by column, or runs a chart's axis numbers into its rows.
//
// A table is found by its header row, such as "Subjects | Testing Methods | Data". Its cells are
// the pieces of text that start where a header's column starts; text anywhere else on the page,
// such as a chart or a note beside the table, is not part of it. A label the sheet wraps onto two
// lines is one row, and each other cell belongs to the row whose label it sits beside.

import { getDocumentProxy } from "unpdf";

/** One piece of text: its page, where it starts (PDF points, y up), and its height. */
export type Item = { page: number; x: number; y: number; h: number; text: string };

/** Every piece of text in a PDF, page by page. */
export async function itemsOf(bytes: Uint8Array): Promise<Item[]> {
  const pdf = await getDocumentProxy(bytes.slice());
  const items: Item[] = [];
  for (let page = 1; page <= pdf.numPages; page++) {
    const content = await (await pdf.getPage(page)).getTextContent();
    for (const item of content.items) {
      if (!("str" in item) || item.str.trim() === "") continue;
      const [, , , , x, y] = item.transform as number[];
      items.push({ page, x: x ?? 0, y: y ?? 0, h: item.height, text: item.str.trim() });
    }
  }
  return items;
}

/** How far a cell may start from its column's start, in points. */
const columnSlack = 20;

/**
 * The rows of every table whose header is `header`, one pattern per column, left to right. Each
 * row is its cells, label first, each piece of text a cell of its own, in reading order.
 */
export function tableRows(items: Item[], header: RegExp[]): string[][] {
  const rows: string[][] = [];
  for (const first of items.filter((item) => header[0]?.test(item.text))) {
    const columns = header.map((pattern) =>
      items.find((item) => item.page === first.page && Math.abs(item.y - first.y) < 2 && pattern.test(item.text)),
    );
    if (columns.some((column) => column === undefined)) continue;
    const starts = (columns as Item[]).map((column) => column.x).sort((a, b) => a - b);
    rows.push(...rowsUnder(items, first, starts));
  }
  return rows;
}

/** The rows below one header, down to the next title or header in the label column. */
function rowsUnder(items: Item[], header: Item, starts: number[]): string[][] {
  const columnOf = (item: Item) => starts.findIndex((start) => Math.abs(item.x - start) <= columnSlack);
  const below = items
    .filter((item) => item.page === header.page && item.y < header.y - 1 && columnOf(item) >= 0)
    .sort((a, b) => b.y - a.y || a.x - b.x);
  // A title or another header is taller than a row's text, and ends the table.
  const end = below.find((item) => columnOf(item) === 0 && item.h >= header.h * 1.1);
  const body = below.filter((item) => end === undefined || item.y > end.y + 1);
  const next = body.find((item) => item.text === header.text);
  const cells = body.filter((item) => next === undefined || item.y > next.y + 1);

  // Labels: a line close under the one above is the same label wrapped.
  const blocks: Item[][] = [];
  for (const label of cells.filter((item) => columnOf(item) === 0)) {
    const last = blocks.at(-1)?.at(-1);
    if (last !== undefined && last.y - label.y <= label.h) blocks.at(-1)?.push(label);
    else blocks.push([label]);
  }
  const middle = (block: Item[]) => ((block[0]?.y ?? 0) + (block.at(-1)?.y ?? 0)) / 2;
  const rows = blocks.map((block) => ({ middle: middle(block), cells: [block.map((label) => label.text)] }));
  for (const item of cells.filter((cell) => columnOf(cell) > 0)) {
    const nearest = rows.reduce<(typeof rows)[number] | undefined>(
      (best, row) =>
        best === undefined || Math.abs(row.middle - item.y) < Math.abs(best.middle - item.y) ? row : best,
      undefined,
    );
    if (nearest === undefined || Math.abs(nearest.middle - item.y) > item.h * 1.5) continue;
    const column = columnOf(item);
    nearest.cells[column] = [...(nearest.cells[column] ?? []), item.text];
  }
  return rows.map((row) => row.cells.flatMap((cell) => cell ?? []));
}
