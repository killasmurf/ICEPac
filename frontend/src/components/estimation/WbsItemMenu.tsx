import React, { useState } from 'react';
import Divider from '@mui/material/Divider';
import IconButton from '@mui/material/IconButton';
import Menu from '@mui/material/Menu';
import MenuItem from '@mui/material/MenuItem';
import Tooltip from '@mui/material/Tooltip';
import MoreVertIcon from '@mui/icons-material/MoreVert';

export interface WbsItemActions {
  onAddChild: () => void;
  onEdit: () => void;
  onMove: (direction: 'up' | 'down') => void;
  onDelete: () => void;
}

/** Actions on the WBS item itself. Submitted and approved items can only gain sub-items or change position. */
export const WbsItemMenu: React.FC<WbsItemActions & { locked: boolean }> = ({ locked, onAddChild, onEdit, onMove, onDelete }) => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const run = (action: () => void) => () => {
    setAnchor(null);
    action();
  };
  return (
    <>
      <Tooltip title="Item actions">
        <IconButton aria-label="Item actions" aria-haspopup="menu" onClick={(e) => setAnchor(e.currentTarget)}>
          <MoreVertIcon />
        </IconButton>
      </Tooltip>
      <Menu anchorEl={anchor} open={anchor !== null} onClose={() => setAnchor(null)}>
        <MenuItem onClick={run(onAddChild)}>Add sub-item</MenuItem>
        <MenuItem onClick={run(onEdit)} disabled={locked}>
          Edit or move to another item
        </MenuItem>
        <MenuItem onClick={run(() => onMove('up'))}>Move up</MenuItem>
        <MenuItem onClick={run(() => onMove('down'))}>Move down</MenuItem>
        <Divider />
        <MenuItem onClick={run(onDelete)} disabled={locked}>
          Delete
        </MenuItem>
      </Menu>
    </>
  );
};

export default WbsItemMenu;
