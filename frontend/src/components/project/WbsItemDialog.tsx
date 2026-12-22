import React, { useMemo, useState } from 'react';
import Autocomplete from '@mui/material/Autocomplete';
import TextField from '@mui/material/TextField';
import { useMutation } from '@tanstack/react-query';
import type { WBSItem, WBSTreeNode } from '../../api/projects';
import { createWbsItem, updateWbsItem } from '../../api/wbs';
import { FormDialog } from '../common/FormDialog';
import { useToast } from '../feedback/ToastProvider';

export type WbsDialogTarget = { mode: 'create'; parentId: number | null } | { mode: 'edit'; item: WBSTreeNode };

interface ParentOption {
  id: number | null;
  label: string;
}
const TOP_LEVEL: ParentOption = { id: null, label: 'Top level' };

/** Every item that can be the parent; an item being edited cannot go inside itself. */
function parentOptions(nodes: WBSTreeNode[], excludeId: number | null): ParentOption[] {
  const out: ParentOption[] = [TOP_LEVEL];
  const walk = (list: WBSTreeNode[]) => {
    for (const n of list) {
      if (n.id === excludeId) continue;
      out.push({ id: n.id, label: n.wbs_code ? `${n.wbs_code} ${n.wbs_title}` : n.wbs_title });
      walk(n.children ?? []);
    }
  };
  walk(nodes);
  return out;
}

interface WbsItemDialogProps {
  projectId: number;
  tree: WBSTreeNode[];
  target: WbsDialogTarget;
  onClose: () => void;
  onSaved: (item: WBSItem) => void;
}

/** Add a WBS item, or rename, renumber and move an existing one. Mount it only while open. */
export const WbsItemDialog: React.FC<WbsItemDialogProps> = ({ projectId, tree, target, onClose, onSaved }) => {
  const toast = useToast();
  const editing = target.mode === 'edit' ? target.item : null;
  const [title, setTitle] = useState(editing?.wbs_title ?? '');
  const [code, setCode] = useState(editing?.wbs_code ?? '');
  const [touched, setTouched] = useState(false);
  const options = useMemo(() => parentOptions(tree, editing?.id ?? null), [tree, editing]);
  const startParent = target.mode === 'edit' ? target.item.parent_id : target.parentId;
  const [parentId, setParentId] = useState<number | null>(startParent);

  const save = useMutation({
    mutationFn: () => {
      const wbs_title = title.trim();
      const typedCode = code.trim() || undefined;
      if (!editing) return createWbsItem(projectId, { wbs_title, parent_id: parentId, wbs_code: typedCode });
      const moved = parentId !== editing.parent_id;
      const recoded = typedCode !== (editing.wbs_code ?? undefined);
      return updateWbsItem(projectId, editing.id, {
        wbs_title,
        ...(moved && { parent_id: parentId }),
        // A move renumbers the item unless a code was typed.
        ...(recoded && typedCode && { wbs_code: typedCode }),
      });
    },
    onSuccess: (item) => {
      toast.success(editing ? 'Item updated' : 'Item added');
      onSaved(item);
      onClose();
    },
  });

  const titleError = touched && !title.trim();
  return (
    <FormDialog
      open
      title={editing ? 'Edit WBS item' : 'Add WBS item'}
      submitLabel={editing ? 'Save' : 'Add'}
      loading={save.isPending}
      onClose={onClose}
      onSubmit={() => {
        setTouched(true);
        if (title.trim()) save.mutate();
      }}
    >
      <TextField
        label="Title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        error={titleError}
        helperText={
          titleError
            ? 'Enter a title.'
            : editing?.task_unique_id != null
              ? 'This item came from a schedule. The next import will restore its title, code and place.'
              : undefined
        }
        autoFocus
        fullWidth
      />
      <Autocomplete
        options={options}
        value={options.find((o) => o.id === parentId) ?? TOP_LEVEL}
        onChange={(_e, option) => setParentId(option.id)}
        getOptionKey={(o) => o.id ?? 'top'}
        isOptionEqualToValue={(a, b) => a.id === b.id}
        disableClearable
        renderInput={(params) => <TextField {...params} label="Inside" />}
      />
      <TextField
        label="Code"
        value={code}
        onChange={(e) => setCode(e.target.value)}
        helperText={editing ? 'Moving the item renumbers it unless you type a code.' : 'Leave blank to use the next number.'}
        fullWidth
      />
    </FormDialog>
  );
};

export default WbsItemDialog;
