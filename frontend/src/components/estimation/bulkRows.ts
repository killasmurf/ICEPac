import type { AssignmentCreate } from '../../api/estimation';
import { parseAmount } from './estimationUtils';

export const BULK_COLUMNS = [
  { key: 'resource_code', label: 'Resource', required: true },
  { key: 'supplier_code', label: 'Supplier' },
  { key: 'cost_type_code', label: 'Cost type' },
  { key: 'region_code', label: 'Region' },
  { key: 'quantity', label: 'Quantity', numeric: true },
  { key: 'unit', label: 'Unit' },
  { key: 'unit_rate', label: 'Rate', numeric: true },
  { key: 'best_estimate', label: 'Best', numeric: true },
  { key: 'likely_estimate', label: 'Likely', numeric: true },
  { key: 'worst_estimate', label: 'Worst', numeric: true },
] as const;

export type BulkKey = (typeof BULK_COLUMNS)[number]['key'];
export type BulkRow = Record<BulkKey, string>;
/** Message per cell, keyed "row:column" with the row counted from 0. */
export type BulkErrors = Record<string, string>;

export const MAX_BULK_ROWS = 500;
export const emptyRow = (): BulkRow => Object.fromEntries(BULK_COLUMNS.map((c) => [c.key, ''])) as BulkRow;
export const isBlank = (row: BulkRow) => BULK_COLUMNS.every((c) => row[c.key].trim() === '');

/** "$1,200.50" and " 1 200 " as copied from a spreadsheet become plain numbers. */
export const cleanNumber = (text: string) => text.replace(/[$,\s]/g, '');

const isHeader = (cells: string[]) =>
  cells.filter((c) => BULK_COLUMNS.some((col) => col.label.toLowerCase() === c.trim().toLowerCase())).length >= 2;

/**
 * Put copied spreadsheet cells into the rows, starting at the cell that was pasted into. A heading row that uses
 * these column names is recognised: its order decides the columns and it is not added as data.
 */
export function pasteInto(rows: BulkRow[], startRow: number, startCol: number, text: string): BulkRow[] {
  let lines = text.replace(/\r/g, '').replace(/\n+$/, '').split('\n').map((l) => l.split('\t'));
  let keys: (BulkKey | undefined)[] = BULK_COLUMNS.slice(startCol).map((c) => c.key);
  if (lines.length > 0 && isHeader(lines[0])) {
    keys = lines[0].map((c) => BULK_COLUMNS.find((col) => col.label.toLowerCase() === c.trim().toLowerCase())?.key);
    lines = lines.slice(1);
  }
  const next = rows.map((r) => ({ ...r }));
  lines.forEach((cells, i) => {
    const at = startRow + i;
    if (at >= MAX_BULK_ROWS) return;
    while (next.length <= at) next.push(emptyRow());
    cells.forEach((cell, j) => {
      const key = keys[j];
      if (!key) return;
      const numeric = BULK_COLUMNS.some((c) => c.key === key && 'numeric' in c);
      next[at][key] = numeric ? cleanNumber(cell) : cell.trim();
    });
  });
  return next;
}

type Lookup = { code: string; text: string }[];
export type BulkLookups = Partial<Record<BulkKey, Lookup>>;

/** Accept a code in any case, or the description, and return the code. */
function toCode(value: string, lookup: Lookup | undefined): string {
  const typed = value.trim();
  const same = (a: string) => a.toLowerCase() === typed.toLowerCase();
  return lookup?.find((o) => same(o.code))?.code ?? lookup?.find((o) => same(o.text))?.code ?? typed;
}

/** Turn typed rows into request items. Quantity x rate fills the likely cost, and likely fills best and worst. */
export function toItems(rows: BulkRow[], lookups: BulkLookups): AssignmentCreate[] {
  return rows.map((row) => {
    const num = (key: BulkKey) => parseAmount(cleanNumber(row[key]));
    const quantity = num('quantity');
    const rate = num('unit_rate');
    const built = quantity !== null && rate !== null ? Math.round(quantity * rate * 100) / 100 : null;
    const likely = num('likely_estimate') ?? built ?? 0;
    return {
      resource_code: toCode(row.resource_code, lookups.resource_code),
      supplier_code: toCode(row.supplier_code, lookups.supplier_code) || undefined,
      cost_type_code: toCode(row.cost_type_code, lookups.cost_type_code) || undefined,
      region_code: toCode(row.region_code, lookups.region_code) || undefined,
      quantity,
      unit: row.unit.trim() || null,
      unit_rate: rate,
      best_estimate: num('best_estimate') ?? likely,
      likely_estimate: likely,
      worst_estimate: num('worst_estimate') ?? likely,
    };
  });
}

/** Checks that need no server: text in a number cell and a missing resource. */
export function localErrors(rows: BulkRow[]): BulkErrors {
  const errors: BulkErrors = {};
  rows.forEach((row, i) => {
    if (isBlank(row)) return;
    if (!row.resource_code.trim()) errors[`${i}:resource_code`] = 'Enter a resource';
    for (const col of BULK_COLUMNS) {
      if (!('numeric' in col)) continue;
      const text = cleanNumber(row[col.key]);
      if (text && (parseAmount(text) === null || Number(text) < 0)) errors[`${i}:${col.key}`] = 'Enter a number, 0 or more';
    }
  });
  return errors;
}
