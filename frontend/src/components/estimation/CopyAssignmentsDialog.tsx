import React, { useState } from 'react';
import Autocomplete from '@mui/material/Autocomplete';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useMutation, useQuery } from '@tanstack/react-query';
import { copyAssignments } from '../../api/estimation';
import { getProjects, getWBSList } from '../../api/projects';
import { pluralise } from '../../utils/number';
import { FormDialog } from '../common/FormDialog';
import { useToast } from '../feedback/ToastProvider';

interface CopyAssignmentsDialogProps {
  projectId: number;
  wbsId: number;
  onClose: () => void;
  onSaved: () => void;
}

/** Copy every assignment from another WBS item, in this project or another. Mount it only while open. */
export const CopyAssignmentsDialog: React.FC<CopyAssignmentsDialogProps> = ({ projectId, wbsId, onClose, onSaved }) => {
  const toast = useToast();
  const [sourceProject, setSourceProject] = useState(projectId);
  const [sourceWbs, setSourceWbs] = useState<number | null>(null);
  const projects = useQuery({ queryKey: ['projects', 'list', { skip: 0, limit: 100 }], queryFn: () => getProjects(0, 100) });
  const items = useQuery({ queryKey: ['projects', sourceProject, 'wbs-list'], queryFn: () => getWBSList(sourceProject, 0, 5000) });

  const projectOptions = projects.data?.items ?? [];
  const wbsOptions = (items.data?.items ?? []).filter((w) => w.id !== wbsId);

  const copy = useMutation({
    mutationFn: (source: number) => copyAssignments(projectId, wbsId, source),
    onSuccess: (created) => {
      toast.success(`${pluralise(created.length, 'assignment')} copied`);
      onSaved();
      onClose();
    },
  });

  return (
    <FormDialog
      open
      title="Copy assignments from another item"
      submitLabel="Copy"
      submitDisabled={sourceWbs === null}
      loading={copy.isPending}
      onClose={onClose}
      onSubmit={() => sourceWbs !== null && copy.mutate(sourceWbs)}
    >
      <Typography variant="body2" color="text.secondary">
        Every assignment of the item you choose is added here. Nothing already here changes.
      </Typography>
      <Autocomplete
        options={projectOptions}
        loading={projects.isPending}
        value={projectOptions.find((p) => p.id === sourceProject) ?? null}
        onChange={(_e, p) => {
          if (!p) return;
          setSourceProject(p.id);
          setSourceWbs(null);
        }}
        getOptionLabel={(p) => p.project_name}
        getOptionKey={(p) => p.id}
        isOptionEqualToValue={(a, b) => a.id === b.id}
        renderInput={(params) => <TextField {...params} label="Project" />}
      />
      <Autocomplete
        options={wbsOptions}
        loading={items.isPending}
        value={wbsOptions.find((w) => w.id === sourceWbs) ?? null}
        onChange={(_e, w) => setSourceWbs(w?.id ?? null)}
        getOptionLabel={(w) => (w.wbs_code ? `${w.wbs_code} ${w.wbs_title}` : w.wbs_title)}
        getOptionKey={(w) => w.id}
        isOptionEqualToValue={(a, b) => a.id === b.id}
        renderInput={(params) => <TextField {...params} label="WBS item" />}
      />
    </FormDialog>
  );
};

export default CopyAssignmentsDialog;
