import React, { useState } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Card from '@mui/material/Card';
import Checkbox from '@mui/material/Checkbox';
import Link from '@mui/material/Link';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { bulkApproval, getMyWork, myWorkKey, type WorkItem, type WorkQueue } from '../api/work';
import { useAuth } from '../auth/AuthContext';
import { CardSkeleton } from '../components/common/CardSkeleton';
import ErrorState from '../components/common/ErrorState';
import { FormDialog } from '../components/common/FormDialog';
import { PageHeader } from '../components/common/PageHeader';
import { useToast } from '../components/feedback/ToastProvider';
import { formatCurrency } from '../utils/format';
import { pluralise } from '../utils/number';

const itemName = (i: WorkItem) => (i.wbs_code ? `${i.wbs_code} ${i.wbs_title}` : i.wbs_title);

interface QueueProps {
  id: string;
  title: string;
  queue: WorkQueue;
  empty: string;
  toolbar?: React.ReactNode;
  selection?: { ids: number[]; toggle: (id: number) => void };
}

const Queue: React.FC<QueueProps> = ({ id, title, queue, empty, toolbar, selection }) => (
  <Card component="section" aria-labelledby={id} sx={{ p: 2 }}>
    <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 1, mb: 1 }}>
      <Typography id={id} variant="h6" component="h2">
        {title} ({queue.total})
      </Typography>
      {queue.total > 0 && toolbar}
    </Box>
    {queue.items.length === 0 ? (
      <Typography color="text.secondary">{empty}</Typography>
    ) : (
      <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0 }}>
        {queue.items.map((item) => (
          <Box component="li" key={item.wbs_id} sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, py: 1, borderTop: 1, borderColor: 'divider' }}>
            {selection && (
              <Checkbox
                size="small"
                checked={selection.ids.includes(item.wbs_id)}
                onChange={() => selection.toggle(item.wbs_id)}
                slotProps={{ input: { 'aria-label': `Select ${itemName(item)}` } }}
                sx={{ mt: -0.5 }}
              />
            )}
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Link component={RouterLink} to={`/projects/${item.project_id}?wbs=${item.wbs_id}`} sx={{ fontWeight: 600, overflowWrap: 'anywhere' }}>
                {itemName(item)}
              </Link>
              <Typography variant="body2" color="text.secondary">
                {item.project_name}
                {item.approval_status === 'submitted' && item.submitted_by && ` · submitted by ${item.submitted_by}`}
              </Typography>
              {item.rejection_comment && (
                <Typography variant="body2" sx={{ mt: 0.5, overflowWrap: 'anywhere' }}>
                  Reason: {item.rejection_comment}
                </Typography>
              )}
            </Box>
            {item.total_pert > 0 && (
              <Typography variant="body2" className="tabular-nums" sx={{ fontWeight: 600 }}>
                {formatCurrency(item.total_pert, { maximumFractionDigits: 0 })}
              </Typography>
            )}
          </Box>
        ))}
        {queue.total > queue.items.length && (
          <Typography component="li" variant="body2" color="text.secondary" sx={{ pt: 1 }}>
            Showing the first {queue.items.length}.
          </Typography>
        )}
      </Box>
    )}
  </Card>
);

const MyWork: React.FC = () => {
  const { role } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canApprove = role === 'admin' || role === 'manager';
  const work = useQuery({ queryKey: myWorkKey, queryFn: getMyWork, staleTime: 0 });
  const [chosen, setChosen] = useState<number[]>([]);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState('');
  const [problems, setProblems] = useState<string[]>([]);

  const waiting = work.data?.to_approve.items ?? [];
  // Someone else may have dealt with an item since it was ticked.
  const ids = chosen.filter((id) => waiting.some((w) => w.wbs_id === id));
  const allTicked = waiting.length > 0 && ids.length === waiting.length;

  const decide = useMutation({
    mutationFn: (action: 'approve' | 'reject') => bulkApproval({ action, wbs_ids: ids, comment: action === 'reject' ? reason.trim() : undefined }),
    onSuccess: (result, action) => {
      const names = new Map(waiting.map((w) => [w.wbs_id, itemName(w)]));
      setProblems(result.results.filter((r) => !r.ok).map((r) => `${names.get(r.wbs_id) ?? r.wbs_id}: ${r.error}`));
      if (result.succeeded > 0) toast.success(`${pluralise(result.succeeded, 'item')} ${action === 'approve' ? 'approved' : 'rejected'}`);
      setChosen([]);
      setRejecting(false);
      setReason('');
      void queryClient.invalidateQueries({ queryKey: myWorkKey });
      void queryClient.invalidateQueries({ queryKey: ['projects'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
    },
  });

  const toolbar = (
    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
      <Button size="small" onClick={() => setChosen(allTicked ? [] : waiting.map((w) => w.wbs_id))}>
        {allTicked ? 'Clear' : 'Select all'}
      </Button>
      <Button size="small" variant="outlined" color="error" disabled={ids.length === 0 || decide.isPending} onClick={() => setRejecting(true)}>
        Reject
      </Button>
      <Button size="small" variant="contained" disabled={ids.length === 0 || decide.isPending} onClick={() => decide.mutate('approve')}>
        {ids.length > 0 ? `Approve ${ids.length}` : 'Approve'}
      </Button>
    </Box>
  );

  return (
    <>
      <PageHeader title="My Work" subtitle="Everything waiting for you, across all active projects." />
      {work.isPending ? (
        <CardSkeleton lines={6} />
      ) : work.isError ? (
        <ErrorState
          title="Could not load your work"
          description="Check your connection and try again."
          action={
            <Button variant="outlined" onClick={() => void work.refetch()}>
              Retry
            </Button>
          }
        />
      ) : (
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
          {problems.length > 0 && (
            <Alert severity="warning" onClose={() => setProblems([])}>
              Some items were not changed.
              <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
                {problems.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </Box>
            </Alert>
          )}
          {canApprove && (
            <Queue
              id="queue-approve"
              title="To approve"
              queue={work.data.to_approve}
              empty="Nothing is waiting for approval."
              toolbar={toolbar}
              selection={{ ids, toggle: (id) => setChosen(ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]) }}
            />
          )}
          <Queue id="queue-returned" title="Returned to me" queue={work.data.returned} empty="No estimates have been sent back to you." />
          <Queue id="queue-empty" title="No estimate yet" queue={work.data.no_estimate} empty="Every item has an estimate." />
        </Box>
      )}
      <FormDialog
        open={rejecting}
        title={`Reject ${pluralise(ids.length, 'item')}`}
        submitLabel="Reject"
        submitDisabled={!reason.trim()}
        loading={decide.isPending}
        onClose={() => setRejecting(false)}
        onSubmit={() => decide.mutate('reject')}
      >
        <TextField
          label="Reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          helperText="The estimator sees this on each item."
          multiline
          minRows={3}
          autoFocus
          fullWidth
        />
      </FormDialog>
    </>
  );
};

export default MyWork;
