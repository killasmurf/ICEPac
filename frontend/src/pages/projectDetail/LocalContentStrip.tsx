import React from 'react';
import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import Chip from '@mui/material/Chip';
import Typography from '@mui/material/Typography';
import type { ProjectEstimationSummary } from '../../api/estimation';
import { formatCurrency } from '../../utils/format';

const percent = (value: number | null | undefined) => (value == null ? '—' : `${value.toFixed(1)}%`);

const Figure: React.FC<{ label: string; value: string; hint?: string }> = ({ label, value, hint }) => (
  <Box sx={{ minWidth: 0 }}>
    <Typography variant="caption" color="text.secondary" component="div">
      {label}
    </Typography>
    <Typography variant="subtitle1" component="div" className="tabular-nums" sx={{ fontWeight: 700 }}>
      {value}
    </Typography>
    {hint && (
      <Typography variant="caption" color="text.secondary" component="div">
        {hint}
      </Typography>
    )}
  </Box>
);

/** Project-wide local content and duty. Hidden until a target is set or a percentage or duty is entered. */
export const LocalContentStrip: React.FC<{ estimation: ProjectEstimationSummary }> = ({ estimation }) => {
  const { aii_pct, import_content_pct, unclassified_pct, local_content_target_pct: target } = estimation;
  const shortfall = estimation.local_content_shortfall ?? 0;
  const duty = estimation.total_duty ?? 0;
  const notStated = unclassified_pct ?? 0;
  const stated = (aii_pct ?? 0) > 0 || (import_content_pct ?? 0) > 0;
  if (target == null && !stated) return null;

  const provisional = notStated > 0.05;
  const met = target != null && aii_pct != null && shortfall < 0.005;

  return (
    <Card component="section" aria-label="Local content" sx={{ mt: 2, p: 2 }}>
      <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 1, mb: 1.5 }}>
        <Typography variant="subtitle2" component="h2">
          Local content
        </Typography>
        {target != null && aii_pct != null && (
          <Chip
            size="small"
            color={met ? 'success' : 'warning'}
            variant="outlined"
            label={met ? `Meets ${target}% target` : `${formatCurrency(shortfall, { compact: true })} short of ${target}% target`}
          />
        )}
        {provisional && <Chip size="small" variant="outlined" label="Provisional" />}
      </Box>
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', md: 'repeat(4, minmax(0, 1fr))' } }}>
        <Figure label="Australian content (AII)" value={percent(aii_pct)} hint="Australian Industry Involvement" />
        <Figure label="Import content" value={percent(import_content_pct)} />
        <Figure label="Not stated" value={percent(unclassified_pct)} hint={provisional ? 'Enter these to confirm the result' : undefined} />
        <Figure
          label="Duty"
          value={formatCurrency(duty, { maximumFractionDigits: 0 })}
          hint={estimation.include_duty_in_totals ? 'Included in totals' : 'Recorded, not in totals'}
        />
      </Box>
    </Card>
  );
};

export default LocalContentStrip;
