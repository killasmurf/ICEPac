import React, { useMemo, useState } from 'react';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import type { GridColDef } from '@mui/x-data-grid';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { compareSnapshots, createSnapshot, getSnapshots, type SnapshotChange } from '../../api/work';
import DataTable, { useResponsiveColumns } from '../../components/common/DataTable';
import { EmptyState } from '../../components/common/EmptyState';
import ErrorState from '../../components/common/ErrorState';
import { FormDialog } from '../../components/common/FormDialog';
import { StatCard } from '../../components/common/StatCard';
import { TableSkeleton } from '../../components/common/TableSkeleton';
import { useToast } from '../../components/feedback/ToastProvider';
import { formatCurrency, formatDateTime } from '../../utils/format';

const CURRENT = 'current';
const KIND: Record<SnapshotChange['kind'], string> = { added: 'Added', removed: 'Removed', changed: 'Changed' };
const signed = (v: number, options?: Parameters<typeof formatCurrency>[1]) => `${v > 0 ? '+' : ''}${formatCurrency(v, options)}`;
const LOW_PRIORITY = ['kind', 'before', 'after'];

const money = (field: 'before' | 'after' | 'change', headerName: string): GridColDef<SnapshotChange & { id: number }> => ({
  field,
  headerName,
  type: 'number',
  align: 'right',
  headerAlign: 'right',
  minWidth: 130,
  flex: 1,
  cellClassName: 'tabular-nums',
  valueFormatter: (v: number) => (field === 'change' ? signed(v) : formatCurrency(v)),
});

const COLUMNS: GridColDef<SnapshotChange & { id: number }>[] = [
  {
    field: 'wbs_title',
    headerName: 'WBS item',
    minWidth: 180,
    flex: 2,
    valueGetter: (_v, row) => (row.wbs_code ? `${row.wbs_code} ${row.wbs_title}` : row.wbs_title),
  },
  { field: 'kind', headerName: 'What happened', minWidth: 120, flex: 0.8, valueFormatter: (v: SnapshotChange['kind']) => KIND[v] },
  money('before', 'Before'),
  money('after', 'After'),
  money('change', 'Change'),
];

/** Saved copies of the estimate, and what changed between any two of them. */
const SnapshotsTab: React.FC<{ projectId: number; canEdit: boolean }> = ({ projectId, canEdit }) => {
  const toast = useToast();
  const queryClient = useQueryClient();
  const columnVisibility = useResponsiveColumns(LOW_PRIORITY);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState('');
  const [beforeChoice, setBefore] = useState<string | null>(null);
  const [after, setAfter] = useState(CURRENT);

  const listKey = ['projects', projectId, 'snapshots'];
  const list = useQuery({ queryKey: listKey, queryFn: () => getSnapshots(projectId) });
  const snapshots = list.data ?? [];
  const before = beforeChoice ?? (snapshots[0] ? String(snapshots[0].id) : null);

  const comparison = useQuery({
    queryKey: ['projects', projectId, 'snapshot-compare', before, after],
    queryFn: () => compareSnapshots(projectId, before as string, after),
    enabled: before !== null && before !== after,
    staleTime: 0,
  });
  const rows = useMemo(() => (comparison.data?.items ?? []).map((i) => ({ ...i, id: i.wbs_id })), [comparison.data]);

  const save = useMutation({
    mutationFn: () => createSnapshot(projectId, name.trim()),
    onSuccess: () => {
      toast.success('Snapshot saved');
      setNaming(false);
      setName('');
      void queryClient.invalidateQueries({ queryKey: listKey });
    },
  });

  const saveButton = canEdit ? (
    <Button variant="contained" color="secondary" onClick={() => setNaming(true)}>
      Save snapshot
    </Button>
  ) : undefined;
  const picker = (label: string, value: string, onChange: (v: string) => void, current: boolean) => (
    <TextField select label={label} value={value} onChange={(e) => onChange(e.target.value)} sx={{ minWidth: 0, flex: '1 1 240px' }}>
      {current && <MenuItem value={CURRENT}>Current estimate</MenuItem>}
      {snapshots.map((s) => (
        <MenuItem key={s.id} value={String(s.id)}>
          {s.name} · {formatDateTime(s.created_at)}
        </MenuItem>
      ))}
    </TextField>
  );

  let body: React.ReactNode;
  if (list.isPending) body = <TableSkeleton rows={4} columns={4} />;
  else if (list.isError) {
    body = <ErrorState title="Could not load snapshots" action={<Button variant="outlined" onClick={() => void list.refetch()}>Retry</Button>} />;
  } else if (before === null) {
    body = (
      <EmptyState
        title="No snapshots yet"
        description="A snapshot is saved when an item is approved and before a schedule is imported. Save one yourself at any point worth comparing."
        action={saveButton}
      />
    );
  } else {
    const c = comparison.data;
    body = (
      <>
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 2 }}>
          {picker('From', before, setBefore, false)}
          {picker('To', after, setAfter, true)}
        </Box>
        {before === after ? (
          <Typography color="text.secondary">Choose two different versions to compare.</Typography>
        ) : comparison.isError ? (
          <ErrorState title="Could not compare" action={<Button variant="outlined" onClick={() => void comparison.refetch()}>Retry</Button>} />
        ) : !c ? (
          <TableSkeleton rows={4} columns={4} />
        ) : (
          <>
            <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: 'repeat(3, minmax(0, 1fr))' } }}>
              {[
                { label: 'From', side: c.before },
                { label: 'To', side: c.after },
              ].map(({ label, side }) => (
                <StatCard
                  key={label}
                  label={label}
                  value={formatCurrency(side.total_pert, { maximumFractionDigits: 0 })}
                  hint={`80% range ${formatCurrency(side.confidence_80_low, { compact: true })} – ${formatCurrency(side.confidence_80_high, { compact: true })}`}
                />
              ))}
              <StatCard
                label="Change"
                value={signed(c.change, { maximumFractionDigits: 0 })}
                hint={c.before.total_pert ? `${((100 * c.change) / c.before.total_pert).toFixed(1)}% of the earlier total` : undefined}
              />
            </Box>
            <DataTable
              rows={rows}
              columns={COLUMNS}
              columnVisibilityModel={columnVisibility}
              ariaLabel="What changed"
              emptyTitle="Nothing changed between these two"
            />
          </>
        )}
      </>
    );
  }

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <Box sx={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 1 }}>
        <Typography variant="h6" component="h2">
          What changed
        </Typography>
        {before !== null && saveButton}
      </Box>
      {body}
      <FormDialog
        open={naming}
        title="Save snapshot"
        loading={save.isPending}
        submitDisabled={!name.trim()}
        onClose={() => setNaming(false)}
        onSubmit={() => save.mutate()}
      >
        <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} helperText="For example: Tender submission" autoFocus fullWidth />
      </FormDialog>
    </Box>
  );
};

export default SnapshotsTab;
