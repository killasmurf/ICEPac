import React from 'react';
import Alert from '@mui/material/Alert';
import AlertTitle from '@mui/material/AlertTitle';
import Box from '@mui/material/Box';
import Typography from '@mui/material/Typography';
import type { ImportSummary } from '../../api/projects';
import { formatNumber } from '../../utils/format';
import { pluralise } from '../../utils/number';

const label = (code: string | null, title: string) => (code ? `${code} ${title}` : title);

const Names: React.FC<{ names: string[]; total: number }> = ({ names, total }) => (
  <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
    {names.map((name, i) => (
      <li key={`${i}-${name}`}>{name}</li>
    ))}
    {total > names.length && <li>and {formatNumber(total - names.length)} more</li>}
  </Box>
);

/** What an import changed, with the items someone needs to check. */
export const ImportChanges: React.FC<{ summary: ImportSummary }> = ({ summary }) => {
  const renamedEstimates = summary.renamed_items.filter((r) => r.has_estimate);
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <Typography variant="body2" color="text.secondary">
        {formatNumber(summary.added)} added, {formatNumber(summary.updated)} updated, {formatNumber(summary.removed)} removed. Existing
        estimates, risks and approvals were kept.
      </Typography>
      {summary.kept_not_in_schedule > 0 && (
        <Alert severity="warning">
          <AlertTitle>{pluralise(summary.kept_not_in_schedule, 'estimated item')} no longer in the schedule</AlertTitle>
          These were kept and still count towards the total. Remove their assignments if the work is gone.
          <Names names={summary.kept_items.map((i) => label(i.wbs_code, i.wbs_title))} total={summary.kept_not_in_schedule} />
        </Alert>
      )}
      {renamedEstimates.length > 0 && (
        <Alert severity="info">
          <AlertTitle>Check renamed tasks that have an estimate</AlertTitle>
          The estimate stayed with the task. Confirm it is still the same work.
          <Names
            names={renamedEstimates.map((r) => `${label(r.wbs_code, r.to)} (was “${r.from}”)`)}
            total={renamedEstimates.length}
          />
        </Alert>
      )}
    </Box>
  );
};

export default ImportChanges;
