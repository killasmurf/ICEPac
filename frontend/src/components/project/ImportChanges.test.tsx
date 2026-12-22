import { describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import { renderWithProviders } from '../../test/renderWithProviders';
import ImportChanges from './ImportChanges';

const base = { added: 1, updated: 12, removed: 2, kept_not_in_schedule: 0, renamed: 0, kept_items: [], renamed_items: [] };

describe('ImportChanges', () => {
  it('gives the counts and no warnings when nothing needs checking', () => {
    renderWithProviders(<ImportChanges summary={{ ...base, renamed: 1, renamed_items: [{ wbs_code: '1', from: 'A', to: 'B', has_estimate: false }] }} />);
    expect(screen.getByText(/1 added, 12 updated, 2 removed/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('names kept items and renamed tasks that carry an estimate', () => {
    renderWithProviders(
      <ImportChanges
        summary={{
          ...base,
          kept_not_in_schedule: 3,
          kept_items: [{ id: 4, wbs_code: '2.1', wbs_title: 'Piling' }],
          renamed: 1,
          renamed_items: [{ wbs_code: '1.2', from: 'Design', to: 'Detailed design', has_estimate: true }],
        }}
      />,
    );
    expect(screen.getByText('3 estimated items no longer in the schedule')).toBeInTheDocument();
    expect(screen.getByText('2.1 Piling')).toBeInTheDocument();
    expect(screen.getByText('and 2 more')).toBeInTheDocument();
    expect(screen.getByText('1.2 Detailed design (was “Design”)')).toBeInTheDocument();
  });
});
