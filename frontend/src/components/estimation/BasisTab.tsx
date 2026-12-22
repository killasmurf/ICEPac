import React, { useState } from 'react';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useMutation } from '@tanstack/react-query';
import type { WBSItem } from '../../api/projects';
import { updateWbsItem } from '../../api/wbs';
import { useToast } from '../feedback/ToastProvider';

const FIELDS = [
  { key: 'requirements', label: 'Requirements', hint: 'What this item must deliver.' },
  { key: 'assumptions', label: 'Assumptions', hint: 'What has to be true for this estimate to hold.' },
  { key: 'basis_sources', label: 'Sources', hint: 'Where the figures came from: quotes, documents, past jobs.' },
] as const;
type Key = (typeof FIELDS)[number]['key'];
type Values = Record<Key, string>;

const fromItem = (item: WBSItem): Values => ({
  requirements: item.requirements ?? '',
  assumptions: item.assumptions ?? '',
  basis_sources: item.basis_sources ?? '',
});

interface BasisTabProps {
  projectId: number;
  wbs: WBSItem;
  readonly: boolean;
  onSaved: () => void;
}

/** Basis of estimate for one WBS item. Give it `key={wbs.id}` so typed text never carries over to another item. */
export const BasisTab: React.FC<BasisTabProps> = ({ projectId, wbs, readonly, onSaved }) => {
  const toast = useToast();
  const [saved, setSaved] = useState<Values>(() => fromItem(wbs));
  const [values, setValues] = useState<Values>(saved);
  const dirty = FIELDS.some(({ key }) => values[key] !== saved[key]);

  const save = useMutation({
    mutationFn: (next: Values) =>
      updateWbsItem(projectId, wbs.id, {
        requirements: next.requirements.trim() || null,
        assumptions: next.assumptions.trim() || null,
        basis_sources: next.basis_sources.trim() || null,
      }),
    onSuccess: (_item, next) => {
      setSaved(next);
      toast.success('Basis of estimate saved');
      onSaved();
    },
  });

  if (readonly) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        {FIELDS.map(({ key, label }) => (
          <Box key={key}>
            <Typography variant="subtitle2" component="h3">
              {label}
            </Typography>
            <Typography variant="body2" color={saved[key] ? 'text.primary' : 'text.secondary'} sx={{ whiteSpace: 'pre-wrap' }}>
              {saved[key] || 'Not recorded'}
            </Typography>
          </Box>
        ))}
      </Box>
    );
  }

  return (
    <Box
      component="form"
      onSubmit={(e: React.FormEvent) => {
        e.preventDefault();
        if (dirty) save.mutate(values);
      }}
      sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}
    >
      {FIELDS.map(({ key, label, hint }) => (
        <TextField
          key={key}
          label={label}
          helperText={hint}
          value={values[key]}
          onChange={(e) => setValues({ ...values, [key]: e.target.value })}
          multiline
          minRows={3}
          fullWidth
        />
      ))}
      <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
        <Button color="inherit" disabled={!dirty || save.isPending} onClick={() => setValues(saved)}>
          Undo changes
        </Button>
        <Button type="submit" variant="contained" disabled={!dirty || save.isPending}>
          Save basis
        </Button>
      </Box>
    </Box>
  );
};

export default BasisTab;
