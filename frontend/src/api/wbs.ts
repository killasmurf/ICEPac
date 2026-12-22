import client from './client';
import type { WBSItem } from './projects';

export interface WBSInput {
  wbs_title?: string;
  /** Left out on create: the server gives the next number under the parent. */
  wbs_code?: string | null;
  /** null moves the item to the top level. */
  parent_id?: number | null;
  requirements?: string | null;
  assumptions?: string | null;
  basis_sources?: string | null;
}

const base = (projectId: number) => `/projects/${projectId}/wbs`;

export async function createWbsItem(projectId: number, data: WBSInput & { wbs_title: string }): Promise<WBSItem> {
  return (await client.post<WBSItem>(base(projectId), data)).data;
}

export async function updateWbsItem(projectId: number, wbsId: number, data: WBSInput): Promise<WBSItem> {
  return (await client.put<WBSItem>(`${base(projectId)}/${wbsId}`, data)).data;
}

export async function reorderWbsItem(projectId: number, wbsId: number, direction: 'up' | 'down'): Promise<WBSItem> {
  return (await client.post<WBSItem>(`${base(projectId)}/${wbsId}/reorder`, { direction })).data;
}

/** Deletes the item, everything under it and their draft estimates. */
export async function deleteWbsItem(projectId: number, wbsId: number): Promise<void> {
  await client.delete(`${base(projectId)}/${wbsId}`);
}
