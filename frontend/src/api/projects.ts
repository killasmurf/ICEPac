import client from './client';

// ============================================================
// Project types
// ============================================================

export interface Project {
  id: number;
  project_name: string;
  project_manager: string | null;
  description: string | null;
  archived: boolean;
  status: string | null;
  source_file: string | null;
  source_format: string | null;
  start_date: string | null;
  finish_date: string | null;
  baseline_start: string | null;
  baseline_finish: string | null;
  task_count: number;
  resource_count: number;
  owner_id: number | null;
  /** Duty is always recorded; true also adds it to item and project totals. */
  include_duty_in_totals?: boolean;
  /** Australian Industry Involvement the bid must reach, 0 to 100. */
  local_content_target_pct?: number | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectListResponse {
  items: Project[];
  total: number;
  skip: number;
  limit: number;
}

export interface ProjectCreateInput {
  project_name: string;
  project_manager?: string;
  description?: string;
}

export interface ProjectUpdateInput {
  project_name?: string;
  project_manager?: string | null;
  description?: string | null;
  archived?: boolean;
  include_duty_in_totals?: boolean;
  local_content_target_pct?: number | null;
}

// ============================================================
// Import types
// ============================================================

export interface ImportJob {
  id: number;
  project_id: number;
  user_id: number;
  filename: string;
  s3_key: string | null;
  file_size: number | null;
  status: string;
  progress: number;
  celery_task_id: string | null;
  task_count: number;
  resource_count: number;
  assignment_count: number;
  /** What a re-import changed; absent on imports made before it was recorded. */
  summary?: ImportSummary | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ImportSummary {
  added: number;
  updated: number;
  removed: number;
  /** Items no longer in the schedule that still hold an estimate. */
  kept_not_in_schedule: number;
  renamed: number;
  kept_items: { id: number; wbs_code: string | null; wbs_title: string }[];
  renamed_items: { wbs_code: string | null; from: string; to: string; has_estimate: boolean }[];
}

export interface ImportJobListResponse {
  items: ImportJob[];
  total: number;
}

export interface ImportStartResponse {
  job_id: number;
  status: string;
  message: string;
}

// ============================================================
// WBS types
// ============================================================

export interface WBSItem {
  id: number;
  project_id: number;
  task_unique_id: number | null;
  wbs_code: string | null;
  wbs_title: string;
  outline_level: number;
  parent_id: number | null;
  schedule_start: string | null;
  schedule_finish: string | null;
  baseline_start: string | null;
  baseline_finish: string | null;
  late_start: string | null;
  late_finish: string | null;
  actual_start: string | null;
  actual_finish: string | null;
  duration: number | null;
  duration_units: string | null;
  percent_complete: number;
  cost: number | null;
  baseline_cost: number | null;
  is_milestone: boolean;
  is_summary: boolean;
  is_critical: boolean;
  resource_names: string | null;
  notes: string | null;
  // Estimation (BOE) fields
  requirements: string | null;
  assumptions: string | null;
  basis_sources?: string | null;
  // Approval workflow (Phase 4)
  approver: string | null;
  approver_date: string | null;
  estimate_revision: number;
  approval_status: string;
  removed_from_schedule?: boolean;
  created_at: string;
  updated_at: string;
}

export interface WBSTreeNode extends WBSItem {
  children: WBSTreeNode[];
}

export interface WBSListResponse {
  items: WBSItem[];
  total: number;
  skip: number;
  limit: number;
}

export interface WBSTreeResponse {
  items: WBSTreeNode[];
  total: number;
}

// ============================================================
// Project API functions
// ============================================================

export type ProjectSortField = 'name' | 'created_at' | 'updated_at' | 'status' | 'manager';
export type ProjectSortOrder = 'asc' | 'desc';

export interface ProjectListOptions {
  /** true lists archived projects only; omitted or false lists active projects. */
  archived?: boolean;
  /** One of the project status values, for example "active" or "draft". */
  status?: string;
  sort?: ProjectSortField;
  order?: ProjectSortOrder;
}

export async function getProjects(
  skip = 0,
  limit = 100,
  search?: string,
  options: ProjectListOptions = {},
): Promise<ProjectListResponse> {
  const params: Record<string, string | number | boolean> = { skip, limit };
  if (search) params.search = search;
  if (options.archived) params.archived = true;
  if (options.status) params.status = options.status;
  if (options.sort) params.sort = options.sort;
  if (options.order) params.order = options.order;
  const response = await client.get('/projects', { params });
  return response.data;
}

export async function getProject(id: number): Promise<Project> {
  const response = await client.get(`/projects/${id}`);
  return response.data;
}

export async function createProject(data: ProjectCreateInput): Promise<Project> {
  const response = await client.post('/projects', data);
  return response.data;
}

export async function updateProject(id: number, data: ProjectUpdateInput): Promise<Project> {
  const response = await client.put(`/projects/${id}`, data);
  return response.data;
}

export async function deleteProject(id: number): Promise<void> {
  await client.delete(`/projects/${id}`);
}

export async function restoreProject(id: number): Promise<Project> {
  const response = await client.post(`/projects/${id}/restore`);
  return response.data;
}

// ============================================================
// Import API functions
// ============================================================

export async function uploadProjectFile(
  projectId: number,
  file: File,
  onProgress?: (percent: number) => void,
): Promise<ImportStartResponse> {
  const formData = new FormData();
  formData.append('file', file);
  const response = await client.post(`/projects/${projectId}/import`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: onProgress
      ? (event) => {
          if (event.total) onProgress(Math.round((event.loaded / event.total) * 100));
        }
      : undefined,
  });
  return response.data;
}

export async function getImportStatus(projectId: number, jobId: number): Promise<ImportJob> {
  const response = await client.get(`/projects/${projectId}/imports/${jobId}`);
  return response.data;
}

export async function getImportHistory(projectId: number): Promise<ImportJobListResponse> {
  const response = await client.get(`/projects/${projectId}/imports`);
  return response.data;
}

// ============================================================
// WBS API functions
// ============================================================

export async function getWBSList(projectId: number, skip = 0, limit = 1000): Promise<WBSListResponse> {
  const response = await client.get(`/projects/${projectId}/wbs`, { params: { skip, limit } });
  return response.data;
}

export async function getWBSTree(projectId: number): Promise<WBSTreeResponse> {
  const response = await client.get(`/projects/${projectId}/wbs/tree`);
  return response.data;
}
