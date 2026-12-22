import React, { useState } from 'react';
import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import InputBase from '@mui/material/InputBase';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableContainer from '@mui/material/TableContainer';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import { useMutation } from '@tanstack/react-query';
import { createAssignmentsBulk } from '../../api/estimation';
import { pluralise } from '../../utils/number';
import { FormDialog } from '../common/FormDialog';
import { emitToast, errorMessage } from '../feedback/toastBus';
import { useToast } from '../feedback/ToastProvider';
import { BULK_COLUMNS, emptyRow, isBlank, localErrors, pasteInto, toItems, type BulkErrors, type BulkLookups, type BulkRow } from './bulkRows';

interface BulkAssignmentDialogProps {
  projectId: number;
  wbsId: number;
  lookups: BulkLookups;
  onClose: () => void;
  onSaved: () => void;
}

const START_ROWS = 5;

interface ServerDetail {
  errors?: { row: number; field: string; message: string }[];
}

/** Spreadsheet-style entry of many assignments. Paste from Excel into any cell. Mount it only while open. */
export const BulkAssignmentDialog: React.FC<BulkAssignmentDialogProps> = ({ projectId, wbsId, lookups, onClose, onSaved }) => {
  const toast = useToast();
  const [rows, setRows] = useState<BulkRow[]>(() => Array.from({ length: START_ROWS }, emptyRow));
  const [errors, setErrors] = useState<BulkErrors>({});
  const filled = rows.map((row, index) => ({ row, index })).filter(({ row }) => !isBlank(row));

  const save = useMutation({
    meta: { silent: true },
    mutationFn: () => createAssignmentsBulk(projectId, wbsId, toItems(filled.map((f) => f.row), lookups)),
    onSuccess: (created) => {
      toast.success(`${pluralise(created.length, 'assignment')} added`);
      onSaved();
      onClose();
    },
    onError: (error) => {
      const detail = (error as { response?: { data?: { detail?: ServerDetail } } }).response?.data?.detail;
      if (!detail?.errors) {
        emitToast('error', errorMessage(error));
        return;
      }
      // The server numbers the rows it was sent; blank rows on screen were not sent.
      setErrors(Object.fromEntries(detail.errors.map((e) => [`${filled[e.row - 1]?.index ?? 0}:${e.field}`, e.message])));
    },
  });

  const change = (next: BulkRow[]) => {
    setRows(next);
    setErrors({});
  };
  const submit = () => {
    const found = localErrors(rows);
    setErrors(found);
    if (Object.keys(found).length === 0) save.mutate();
  };

  const messages = Object.entries(errors).map(([key, message]) => {
    const [row, field] = key.split(':');
    const label = BULK_COLUMNS.find((c) => c.key === field)?.label ?? field;
    return { key, text: `Row ${Number(row) + 1}, ${label}: ${message}` };
  });

  return (
    <FormDialog
      open
      title="Add several assignments"
      submitLabel={filled.length > 0 ? `Add ${pluralise(filled.length, 'assignment')}` : 'Add assignments'}
      submitDisabled={filled.length === 0}
      loading={save.isPending}
      maxWidth="lg"
      onClose={onClose}
      onSubmit={submit}
    >
      <Typography variant="body2" color="text.secondary">
        Copy rows from Excel and paste them into any cell. Enter quantity and rate, or the likely cost. If best and worst are blank they match
        the likely cost.
      </Typography>
      {messages.length > 0 && (
        <Alert severity="error" role="alert">
          Nothing was saved. Fix these cells first.
          <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
            {messages.slice(0, 10).map((m) => (
              <li key={m.key}>{m.text}</li>
            ))}
            {messages.length > 10 && <li>and {messages.length - 10} more</li>}
          </Box>
        </Alert>
      )}
      <TableContainer sx={{ border: 1, borderColor: 'divider', borderRadius: 1, maxHeight: 420 }}>
        <Table size="small" stickyHeader aria-label="New assignments" sx={{ minWidth: 960 }}>
          <TableHead>
            <TableRow>
              <TableCell sx={{ width: 44 }}>Row</TableCell>
              {BULK_COLUMNS.map((c) => (
                <TableCell key={c.key} align={'numeric' in c ? 'right' : 'left'}>
                  {c.label}
                </TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {rows.map((row, r) => (
              <TableRow key={r}>
                <TableCell sx={{ color: 'text.secondary' }}>{r + 1}</TableCell>
                {BULK_COLUMNS.map((c, col) => {
                  const error = errors[`${r}:${c.key}`];
                  return (
                    <TableCell key={c.key} sx={{ p: 0, borderLeft: 1, borderLeftColor: 'divider', ...(error && { outline: 2, outlineColor: 'error.main', outlineOffset: -2 }) }}>
                      <InputBase
                        value={row[c.key]}
                        fullWidth
                        onChange={(e) => change(rows.map((x, i) => (i === r ? { ...x, [c.key]: e.target.value } : x)))}
                        onPaste={(e) => {
                          const text = e.clipboardData.getData('text/plain');
                          if (!/[\t\n]/.test(text)) return; // one value: normal paste
                          e.preventDefault();
                          change(pasteInto(rows, r, col, text));
                        }}
                        inputProps={{
                          'aria-label': `${c.label}, row ${r + 1}`,
                          'aria-invalid': Boolean(error),
                          title: error,
                          inputMode: 'numeric' in c ? 'decimal' : undefined,
                        }}
                        sx={{ px: 1, fontSize: 'body2.fontSize', '& input': { textAlign: 'numeric' in c ? 'right' : 'left' } }}
                      />
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
      <Box>
        <Button size="small" onClick={() => setRows([...rows, ...Array.from({ length: START_ROWS }, emptyRow)])}>
          Add 5 rows
        </Button>
      </Box>
    </FormDialog>
  );
};

export default BulkAssignmentDialog;
