import React from 'react';
import Chip from '@mui/material/Chip';
import Tooltip from '@mui/material/Tooltip';

/** Marks an item that a re-imported schedule no longer contains. It stays because it holds an estimate. */
export const NotInScheduleChip: React.FC = () => (
  <Tooltip title="This task is not in the latest imported schedule. It was kept because it has an estimate, and its cost still counts.">
    <Chip label="Not in schedule" size="small" color="warning" variant="outlined" />
  </Tooltip>
);

export default NotInScheduleChip;
