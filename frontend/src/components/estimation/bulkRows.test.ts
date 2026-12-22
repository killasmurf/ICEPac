import { describe, expect, it } from 'vitest';
import { cleanNumber, emptyRow, isBlank, localErrors, pasteInto, toItems } from './bulkRows';

const row = (values: object) => ({ ...emptyRow(), ...values });

describe('bulk assignment rows', () => {
  it('pastes tab-separated cells from the cell that was pasted into, adding rows as needed', () => {
    const next = pasteInto([emptyRow()], 0, 4, '2\tday\t$1,200.50\r\n3\tm\t10\r\n');
    expect(next).toHaveLength(2);
    expect(next[0]).toMatchObject({ resource_code: '', quantity: '2', unit: 'day', unit_rate: '1200.50' });
    expect(next[1]).toMatchObject({ quantity: '3', unit: 'm', unit_rate: '10' });
  });

  it('follows a pasted heading row, whatever its order, and ignores unknown columns', () => {
    const next = pasteInto([emptyRow()], 0, 0, 'Likely\tNotes\tResource\n500\tabc\tENG');
    expect(next).toHaveLength(1);
    expect(next[0]).toMatchObject({ resource_code: 'ENG', likely_estimate: '500' });
  });

  it('keeps blank rows inside the pasted block so rows stay lined up', () => {
    const next = pasteInto([emptyRow()], 0, 0, 'A\n\nB');
    expect(next.map((r) => r.resource_code)).toEqual(['A', '', 'B']);
    expect(isBlank(next[1])).toBe(true);
  });

  it('fills likely from quantity x rate, and best and worst from likely', () => {
    const lookups = { resource_code: [{ code: 'ENG', text: 'Engineer' }] };
    expect(toItems([row({ resource_code: 'engineer', quantity: '3', unit_rate: '10.10' })], lookups)[0]).toMatchObject({
      resource_code: 'ENG', best_estimate: 30.3, likely_estimate: 30.3, worst_estimate: 30.3, supplier_code: undefined,
    });
    expect(toItems([row({ resource_code: 'eng', quantity: '3', unit_rate: '10', likely_estimate: '50', worst_estimate: '80' })], lookups)[0]).toMatchObject({
      resource_code: 'ENG', best_estimate: 50, likely_estimate: 50, worst_estimate: 80,
    });
  });

  it('reports a missing resource and text or negatives in number cells, but not blank rows', () => {
    expect(localErrors([emptyRow(), row({ quantity: 'two' }), row({ resource_code: 'ENG', best_estimate: '-1' })])).toEqual({
      '1:resource_code': 'Enter a resource',
      '1:quantity': 'Enter a number, 0 or more',
      '2:best_estimate': 'Enter a number, 0 or more',
    });
  });

  it('strips currency marks and separators', () => {
    expect(cleanNumber(' $1 200,000.5 ')).toBe('1200000.5');
  });
});
