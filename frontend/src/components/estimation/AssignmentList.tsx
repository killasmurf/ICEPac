import React, { useMemo } from 'react';
import { Box, Button, IconButton, Tooltip, Typography } from '@mui/material';
import type { GridColDef } from '@mui/x-data-grid';
import EditIcon from '@mui/icons-material/Edit';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import DeleteIcon from '@mui/icons-material/Delete';
import type { Theme } from '@mui/material/styles';
import useMediaQuery from '@mui/material/useMediaQuery';
import AddIcon from '@mui/icons-material/Add';
import { Assignment } from '../../api/estimation';
import { formatCurrency, formatNumber } from '../../utils/format';
import { DataTable } from '../common/DataTable';
import { PertRangeBar } from '../common/PertRangeBar';
import TotalsStrip from './TotalsStrip';
import { pluralise } from '../../utils/number';

interface AssignmentListProps {
  assignments: Assignment[];
  onAdd: () => void;
  onEdit: (assignment: Assignment) => void;
  onDelete: (assignment: Assignment) => void;
  onDuplicate?: (assignment: Assignment) => void;
  /** Opens spreadsheet-style entry. */
  onAddMany?: () => void;
  onCopyFrom?: () => void;
  readonly?: boolean;
  /** Narrow host (the inline detail pane): hides the low-priority Supplier and Std Dev columns and tightens widths. */
  compact?: boolean;
}

const money = (value: number | null | undefined) => formatCurrency(value);

const PHONE_HIDDEN = ['supplier_code', 'quantity', 'best_estimate', 'likely_estimate', 'worst_estimate', 'std_deviation', 'range'];

const AssignmentList: React.FC<AssignmentListProps> = ({
  assignments,
  onAdd,
  onEdit,
  onDelete,
  onDuplicate,
  onAddMany,
  onCopyFrom,
  readonly = false,
  compact = false,
}) => {
  // Calculate totals
  const totals = assignments.reduce(
    (acc, a) => ({
      best: acc.best + a.best_estimate,
      likely: acc.likely + a.likely_estimate,
      worst: acc.worst + a.worst_estimate,
      pert: acc.pert + a.pert_estimate,
      variance: acc.variance + Math.pow(a.std_deviation, 2),
      duty: acc.duty + a.duty_amount,
    }),
    { best: 0, likely: 0, worst: 0, pert: 0, variance: 0, duty: 0 }
  );
  const combinedStdDev = Math.sqrt(totals.variance);

  const columns = useMemo<GridColDef<Assignment>[]>(() => {
    const amount = (field: keyof Assignment, headerName: string, extra: Partial<GridColDef<Assignment>> = {}): GridColDef<Assignment> => ({
      field,
      headerName,
      type: 'number',
      align: 'right',
      headerAlign: 'right',
      minWidth: compact ? 92 : 110,
      flex: 0.8,
      cellClassName: 'tabular-nums',
      valueFormatter: (value: number) => money(value),
      ...extra,
    });

    const cols: GridColDef<Assignment>[] = [
      { field: 'resource_code', headerName: 'Resource', minWidth: compact ? 96 : 120, flex: 1 },
      {
        field: 'supplier_code',
        headerName: 'Supplier',
        minWidth: 100,
        flex: 0.8,
        valueFormatter: (value: string | null) => value || '-',
      },
      {
        field: 'quantity',
        headerName: 'Quantity × rate',
        minWidth: 150,
        flex: 1,
        sortable: false,
        valueGetter: (_v, row) =>
          row.quantity !== null && row.unit_rate !== null
            ? `${formatNumber(row.quantity)}${row.unit ? ` ${row.unit}` : ''} × ${money(row.unit_rate)}`
            : '-',
      },
      amount('best_estimate', 'Best'),
      amount('likely_estimate', 'Likely'),
      amount('worst_estimate', 'Worst'),
      amount('pert_estimate', 'PERT', {
        renderCell: ({ row }) => (
          <Typography component="span" variant="body2" sx={{ fontWeight: 700 }}>
            {money(row.pert_estimate)}
          </Typography>
        ),
      }),
      amount('std_deviation', 'Std Dev'),
      {
        field: 'range',
        headerName: 'Range',
        minWidth: compact ? 140 : 190,
        flex: 1.2,
        sortable: false,
        filterable: false,
        disableColumnMenu: true,
        renderCell: ({ row }) => (
          <Box sx={{ width: '100%' }}>
            <PertRangeBar
              best={row.best_estimate}
              likely={row.likely_estimate}
              worst={row.worst_estimate}
              pert={row.pert_estimate}
            />
          </Box>
        ),
      },
    ];

    if (!readonly) {
      cols.push({
        field: 'actions',
        headerName: 'Actions',
        sortable: false,
        filterable: false,
        disableColumnMenu: true,
        align: 'center',
        headerAlign: 'center',
        minWidth: compact ? 116 : 130,
        renderCell: ({ row }) => (
          <Box sx={{ display: 'flex', gap: 0.5 }}>
            <Tooltip title="Edit">
              <IconButton size="small" aria-label={`Edit assignment ${row.resource_code}`} onClick={() => onEdit(row)}>
                <EditIcon fontSize="small" />
              </IconButton>
            </Tooltip>
            {onDuplicate && (
              <Tooltip title="Duplicate">
                <IconButton size="small" aria-label={`Duplicate assignment ${row.resource_code}`} onClick={() => onDuplicate(row)}>
                  <ContentCopyIcon fontSize="small" />
                </IconButton>
              </Tooltip>
            )}
            <Tooltip title="Delete">
              <IconButton
                size="small"
                color="error"
                aria-label={`Delete assignment ${row.resource_code}`}
                onClick={() => onDelete(row)}
              >
                <DeleteIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          </Box>
        ),
      });
    }
    return cols;
  }, [readonly, compact, onEdit, onDelete, onDuplicate]);

  const isPhone = useMediaQuery((theme: Theme) => theme.breakpoints.down('sm'));
  const columnVisibilityModel = useMemo(
    () => {
      // A phone keeps what identifies a row, its cost and its buttons in view; the totals below give the rest.
      if (isPhone) return Object.fromEntries(PHONE_HIDDEN.map((field) => [field, false]));
      return compact ? { supplier_code: false, std_deviation: false, quantity: false } : undefined;
    },
    [compact, isPhone],
  );

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 1, mb: 2 }}>
        <Typography variant="h6" component="h3">
          Resource Assignments
        </Typography>
        {!readonly && (
          <Box sx={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'flex-end', gap: 1 }}>
            {onCopyFrom && (
              <Button size="small" onClick={onCopyFrom}>
                Copy from…
              </Button>
            )}
            {onAddMany && (
              <Button size="small" onClick={onAddMany}>
                Add several
              </Button>
            )}
            <Button variant="contained" color="secondary" startIcon={<AddIcon />} onClick={onAdd} size="small">
              Add Assignment
            </Button>
          </Box>
        )}
      </Box>

      <DataTable<Assignment>
        rows={assignments}
        columns={columns}
        ariaLabel="Resource assignments"
        columnVisibilityModel={columnVisibilityModel}
        footer={
          assignments.length > 0 ? (
            <TotalsStrip
              label={`Totals (${pluralise(assignments.length, 'assignment')})`}
              ariaLabel="Assignment totals"
              items={[
                { label: 'Best', value: money(totals.best) },
                { label: 'Likely', value: money(totals.likely) },
                { label: 'Worst', value: money(totals.worst) },
                { label: 'PERT', value: money(totals.pert), emphasis: true },
                { label: 'Std Dev', value: money(combinedStdDev) },
                ...(totals.duty > 0 ? [{ label: 'Duty (not in these totals)', value: money(totals.duty) }] : []),
              ]}
            />
          ) : undefined
        }
        emptyTitle="No assignments yet"
        emptyDescription={readonly ? 'Nothing has been assigned to this item.' : 'Add a resource with a three-point estimate to start costing this item.'}
        emptyAction={
          readonly ? undefined : (
            <Button variant="outlined" startIcon={<AddIcon />} onClick={onAdd}>
              Add Assignment
            </Button>
          )
        }
      />
    </Box>
  );
};

export default AssignmentList;
