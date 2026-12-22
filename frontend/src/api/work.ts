import client from './client';

export interface WorkItem {
  wbs_id: number;
  project_id: number;
  project_name: string;
  wbs_code: string | null;
  wbs_title: string;
  approval_status: string;
  submitted_by: string | null;
  rejection_comment: string | null;
  total_pert: number;
  updated_at: string;
}

export interface WorkQueue {
  items: WorkItem[];
  /** Can be more than items.length: long queues are cut off. */
  total: number;
}

export interface MyWork {
  to_approve: WorkQueue;
  returned: WorkQueue;
  no_estimate: WorkQueue;
}

export const myWorkKey = ['my-work'] as const;

export async function getMyWork(): Promise<MyWork> {
  return (await client.get<MyWork>('/my-work')).data;
}

export interface BulkApprovalResult {
  results: { wbs_id: number; ok: boolean; error: string | null }[];
  succeeded: number;
  failed: number;
}

export async function bulkApproval(data: { action: 'approve' | 'reject'; wbs_ids: number[]; comment?: string }): Promise<BulkApprovalResult> {
  return (await client.post<BulkApprovalResult>('/approvals/bulk', data)).data;
}

export interface Snapshot {
  id: number;
  name: string;
  /** manual | approval | import */
  reason: string;
  created_by: string | null;
  total_pert: number;
  created_at: string;
}

export interface SnapshotSide {
  name: string;
  total_pert: number;
  confidence_80_low: number;
  confidence_80_high: number;
  risk_exposure: number;
}

export interface SnapshotChange {
  wbs_id: number;
  wbs_code: string | null;
  wbs_title: string;
  kind: 'added' | 'removed' | 'changed';
  before: number;
  after: number;
  change: number;
}

export interface SnapshotComparison {
  before: SnapshotSide;
  after: SnapshotSide;
  change: number;
  items: SnapshotChange[];
}

export async function getSnapshots(projectId: number): Promise<Snapshot[]> {
  return (await client.get<{ items: Snapshot[] }>(`/projects/${projectId}/snapshots`)).data.items;
}

export async function createSnapshot(projectId: number, name: string): Promise<Snapshot> {
  return (await client.post<Snapshot>(`/projects/${projectId}/snapshots`, { name })).data;
}

/** `before` and `after` are snapshot ids, or "current" for the live estimate. */
export async function compareSnapshots(projectId: number, before: string, after: string): Promise<SnapshotComparison> {
  return (await client.get<SnapshotComparison>(`/projects/${projectId}/snapshots/compare`, { params: { before, after } })).data;
}
