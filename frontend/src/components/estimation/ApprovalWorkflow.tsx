import React, { useState } from 'react';
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Chip,
  CircularProgress,
  Step,
  StepLabel,
  Stepper,
  TextField,
  Typography,
} from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import SendIcon from '@mui/icons-material/Send';
import CancelIcon from '@mui/icons-material/Cancel';
import RefreshIcon from '@mui/icons-material/Refresh';
import EditIcon from '@mui/icons-material/Edit';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  WBSApprovalResponse,
  ApprovalActionType,
  getEstimateRevisions,
  processApproval,
} from '../../api/estimation';
import type { WBSTreeResponse } from '../../api/projects';
import { applyOptimistic, optimisticTarget, rollbackOptimistic } from '../../api/optimistic';
import { useAuth } from '../../auth/AuthContext';
import { formatCurrency, formatDate } from '../../utils/format';
import { StatusChip } from '../common/StatusChip';
import { ConfirmDialog } from '../common/ConfirmDialog';
import { FormDialog } from '../common/FormDialog';
import { useToast } from '../feedback/ToastProvider';
import { withNodeApprovalStatus } from './estimationUtils';
import { invalidateEstimation, wbsDetailsKey, wbsTreeKey } from './queryKeys';

interface ApprovalWorkflowProps {
  projectId: number;
  wbsId: number;
  approvalStatus: WBSApprovalResponse;
  onStatusChange: (newStatus: WBSApprovalResponse) => void;
  /** Overrides the role check. When omitted, admins and managers (the roles the API allows) can approve. */
  canApprove?: boolean;
}

const SUCCESS_MESSAGE: Record<ApprovalActionType, string> = {
  submit: 'Submitted for approval',
  approve: 'Estimate approved',
  reject: 'Estimate rejected',
  reset: 'Reset to draft',
  revise: 'New revision started',
};

/** Roles the backend lets approve or reject (app/routes/estimation.py). */
const APPROVER_ROLES = ['admin', 'manager'];

/** Status each action leads to; used for the optimistic update (the server's answer replaces it). */
const NEXT_STATUS: Record<ApprovalActionType, string> = {
  submit: 'submitted',
  approve: 'approved',
  reject: 'rejected',
  reset: 'draft',
  revise: 'draft',
};

const STEPS = ['Draft', 'Submitted', 'Approved'];

/** Index of the active step; a finished flow passes the last index so every step shows complete. */
function activeStepFor(status: string): number {
  switch (status) {
    case 'submitted':
      return 1;
    case 'approved':
      return STEPS.length;
    case 'rejected':
      return 2;
    default:
      return 0;
  }
}

const ApprovalWorkflow: React.FC<ApprovalWorkflowProps> = ({
  projectId,
  wbsId,
  approvalStatus,
  onStatusChange,
  canApprove: canApproveOverride,
}) => {
  const { role } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [rejectDialogOpen, setRejectDialogOpen] = useState(false);
  const [rejectComment, setRejectComment] = useState('');
  const [reviseOpen, setReviseOpen] = useState(false);

  const canApprove = canApproveOverride ?? (role !== null && APPROVER_ROLES.includes(role));

  const canEdit = role !== 'viewer';

  const revisions = useQuery({
    queryKey: [...wbsDetailsKey(projectId, wbsId), 'revisions', approvalStatus.estimate_revision, approvalStatus.approval_status],
    queryFn: () => getEstimateRevisions(projectId, wbsId),
    enabled: approvalStatus.estimate_revision > 0,
  });

  const mutation = useMutation({
    mutationFn: (vars: { action: ApprovalActionType; comment?: string }) =>
      processApproval(projectId, wbsId, { action: vars.action, comment: vars.comment }),
    // Optimistic: show the new status at once; roll back on error (the global handler raises the error toast).
    onMutate: (vars) =>
      applyOptimistic(
        queryClient,
        [
          optimisticTarget<{ approval: WBSApprovalResponse }, typeof vars>(wbsDetailsKey(projectId, wbsId), (old, v) => ({
            ...old,
            approval: { ...old.approval, approval_status: NEXT_STATUS[v.action] },
          })),
          optimisticTarget<WBSTreeResponse, typeof vars>(wbsTreeKey(projectId), (old, v) => withNodeApprovalStatus(old, wbsId, NEXT_STATUS[v.action])),
        ],
        vars,
      ),
    onError: (_error, _vars, snapshot) => rollbackOptimistic(queryClient, snapshot),
    onSuccess: (result, vars) => {
      toast.success(SUCCESS_MESSAGE[vars.action]);
      setRejectDialogOpen(false);
      setReviseOpen(false);
      setRejectComment('');
      onStatusChange(result);
    },
    onSettled: () => invalidateEstimation(queryClient, projectId, wbsId),
  });

  const loading = mutation.isPending;
  const act = (action: ApprovalActionType, comment?: string) => mutation.mutate({ action, comment });

  const status = approvalStatus.approval_status;
  const rejected = status === 'rejected';
  const spinner = <CircularProgress size={16} color="inherit" />;

  return (
    <Box>
      {/* Status */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 3, flexWrap: 'wrap' }}>
        <Typography variant="subtitle2" component="span">
          Status:
        </Typography>
        <StatusChip kind="approval" value={status} size="medium" />
        {approvalStatus.estimate_revision > 0 && (
          <Chip label={`Rev ${approvalStatus.estimate_revision}`} size="small" variant="outlined" />
        )}
        {status === 'approved' && approvalStatus.self_approved && (
          <Chip label="Self-approved" size="small" variant="outlined" color="warning" />
        )}
      </Box>

      <Stepper
        activeStep={activeStepFor(status)}
        alternativeLabel
        aria-label="Approval progress"
        sx={{ mb: 3 }}
      >
        {STEPS.map((label, index) => {
          const isRejectedStep = rejected && index === 2;
          return (
            <Step key={label}>
              <StepLabel
                error={isRejectedStep}
                optional={
                  isRejectedStep ? (
                    <Typography variant="caption" color="error">
                      Needs changes
                    </Typography>
                  ) : undefined
                }
              >
                {isRejectedStep ? 'Rejected' : label}
              </StepLabel>
            </Step>
          );
        })}
      </Stepper>

      {approvalStatus.rejection_comment && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          <AlertTitle>Sent back</AlertTitle>
          {approvalStatus.rejection_comment}
        </Alert>
      )}

      {/* Approver Info */}
      {approvalStatus.approver && (
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          {status === 'approved' ? 'Approved by' : 'Last approved by'}: {approvalStatus.approver}
          {approvalStatus.approver_date && <> on {formatDate(approvalStatus.approver_date)}</>}
        </Typography>
      )}

      {/* Actions, by status and role */}
      <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
        {status === 'draft' && canEdit && (
          <Button
            variant="contained"
            startIcon={loading ? spinner : <SendIcon />}
            onClick={() => act('submit')}
            disabled={loading}
          >
            Submit for Approval
          </Button>
        )}

        {status === 'submitted' && canApprove && (
          <>
            <Button
              variant="contained"
              color="success"
              startIcon={loading ? spinner : <CheckCircleIcon />}
              onClick={() => act('approve')}
              disabled={loading}
            >
              Approve
            </Button>
            <Button
              variant="outlined"
              color="error"
              startIcon={<CancelIcon />}
              onClick={() => setRejectDialogOpen(true)}
              disabled={loading}
            >
              Reject
            </Button>
          </>
        )}

        {status === 'submitted' && !canApprove && (
          <Alert severity="info" sx={{ flex: 1 }}>
            Awaiting approval from project manager
          </Alert>
        )}

        {rejected && canEdit && (
          <Button
            variant="outlined"
            startIcon={loading ? spinner : <RefreshIcon />}
            onClick={() => act('reset')}
            disabled={loading}
          >
            Reset to Draft
          </Button>
        )}

        {status === 'approved' && (
          <Alert severity="success" sx={{ flex: 1 }}>
            This estimate has been approved and is locked
          </Alert>
        )}

        {status === 'approved' && canEdit && (
          <Button variant="outlined" startIcon={<EditIcon />} onClick={() => setReviseOpen(true)} disabled={loading}>
            Start new revision
          </Button>
        )}
      </Box>

      {(revisions.data?.length ?? 0) > 0 && (
        <Box component="section" aria-label="Approved revisions" sx={{ mt: 3 }}>
          <Typography variant="subtitle2" component="h3" sx={{ mb: 1 }}>
            Approved revisions
          </Typography>
          <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0 }}>
            {revisions.data?.map((r) => (
              <Box
                component="li"
                key={r.id}
                sx={{ display: 'flex', flexWrap: 'wrap', gap: 1.5, py: 1, borderTop: 1, borderColor: 'divider' }}
              >
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  Rev {r.revision}
                </Typography>
                <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>
                  {[r.approver, r.approved_at && formatDate(r.approved_at), r.self_approved && 'self-approved'].filter(Boolean).join(' · ')}
                </Typography>
                <Typography variant="body2" className="tabular-nums" sx={{ fontWeight: 600 }}>
                  {formatCurrency(r.total_pert)}
                </Typography>
              </Box>
            ))}
          </Box>
        </Box>
      )}

      <ConfirmDialog
        open={reviseOpen}
        title="Start a new revision?"
        message={`This reopens the item for editing and it will need approval again. Revision ${approvalStatus.estimate_revision} is kept as approved.`}
        confirmLabel="Start revision"
        loading={loading}
        onConfirm={() => act('revise')}
        onClose={() => setReviseOpen(false)}
      />

      <FormDialog
        open={rejectDialogOpen}
        title="Reject Estimate"
        submitLabel="Reject"
        submitDisabled={!rejectComment.trim()}
        loading={loading}
        onClose={() => setRejectDialogOpen(false)}
        onSubmit={() => act('reject', rejectComment)}
      >
        <TextField
          fullWidth
          multiline
          rows={3}
          label="Rejection Comment"
          value={rejectComment}
          onChange={(e) => setRejectComment(e.target.value)}
          placeholder="Explain why this estimate is being rejected..."
          helperText="Required. The estimator sees this on the item."
          autoFocus
        />
      </FormDialog>
    </Box>
  );
};

export default ApprovalWorkflow;
