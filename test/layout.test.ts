import { expect, test } from "bun:test";
import { type Item, tableRows } from "../src/layout";

const at = (y: number, x: number, text: string, h = 10): Item => ({ page: 1, x, y, h, text });
const header = [/^Subjects$/, /^Methods$/, /^Data$/];

test("a table's rows come from where their cells sit, not the order they are read in", () => {
  const items = [
    at(500, 100, "Subjects", 12),
    at(500, 200, "Methods", 12),
    at(500, 300, "Data", 12),
    // Labels, then methods, then values, as a text layer reads a column at a time.
    at(480, 100, "Glass Transition"),
    at(474, 100, "Temperature"),
    at(450, 100, "Vicat"),
    at(477, 200, "DSC"),
    at(450, 200, "ISO 306"),
    at(477, 300, "71 °C"),
    at(450, 300, "75 °C"),
    // A chart's axis number on the same line, starting at no column.
    at(477, 420, "0.2"),
    // The next table's title ends this one.
    at(400, 104, "Mechanical Properties", 16),
    at(380, 100, "Density"),
  ];
  expect(tableRows(items, header)).toEqual([
    ["Glass Transition", "Temperature", "DSC", "71 °C"],
    ["Vicat", "ISO 306", "75 °C"],
  ]);
});

test("no table without every column of its header", () => {
  expect(tableRows([at(500, 100, "Subjects"), at(500, 300, "Data")], header)).toEqual([]);
});
