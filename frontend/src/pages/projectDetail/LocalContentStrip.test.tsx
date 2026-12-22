import { describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import type { ProjectEstimationSummary } from '../../api/estimation';
import { renderWithProviders } from '../../test/renderWithProviders';
import LocalContentStrip from './LocalContentStrip';

const show = (over: Partial<ProjectEstimationSummary>) =>
  renderWithProviders(<LocalContentStrip estimation={{ total_duty: 0, ...over } as ProjectEstimationSummary} />);

describe('LocalContentStrip', () => {
  it('is hidden when the project has no target and nothing entered', () => {
    show({ aii_pct: 0, import_content_pct: 0, unclassified_pct: 100 });
    expect(screen.queryByRole('region', { name: 'Local content' })).not.toBeInTheDocument();
  });

  it('shows the shortfall, the unstated share and where duty sits', () => {
    show({
      aii_pct: 80, import_content_pct: 15, unclassified_pct: 5, local_content_target_pct: 85, local_content_shortfall: 20000,
      total_duty: 4000, include_duty_in_totals: false,
    });
    expect(screen.getByText('80.0%')).toBeInTheDocument();
    expect(screen.getByText(/^\$20(\.0)?K short of 85% target$/)).toBeInTheDocument();
    expect(screen.getByText('Provisional')).toBeInTheDocument();
    expect(screen.getByText('$4,000')).toBeInTheDocument();
    expect(screen.getByText('Recorded, not in totals')).toBeInTheDocument();
  });

  it('says when the target is met', () => {
    show({ aii_pct: 90, import_content_pct: 10, unclassified_pct: 0, local_content_target_pct: 85, local_content_shortfall: 0, include_duty_in_totals: true });
    expect(screen.getByText('Meets 85% target')).toBeInTheDocument();
    expect(screen.queryByText('Provisional')).not.toBeInTheDocument();
    expect(screen.getByText('Included in totals')).toBeInTheDocument();
  });
});
